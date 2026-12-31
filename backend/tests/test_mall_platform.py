"""阶段 6 平台配置/短信/存储/微信与消息/统计/任务/导出测试。"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.api import mall as user_api
from app.api.admin import mall as admin_api
from app.bootstrap.models import Account, Product, SystemConfig
from app.modules.mall import files, messaging, ops, sms, statistics, storage, wechat
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import (
    MallCronJob,
    MallMessageTemplate,
    MallNotifyLog,
    MallSmsLog,
    MallUserAuth,
)
from app.platform.audit.models import AuditLog
from app.platform.audit.service import audit
from app.shared import scheduler
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.outbox import OutboxEvent
from app.shared.redis_client import redis_client
from app.shared.uploads import UPLOAD_DIR
from tests.mall_phase3_helpers import cleanup, make_account


@pytest.fixture(autouse=True)
async def _drop_phase_test_audit_outbox():
    """清理本组测试产生的待消费审计转发事件，避免污染共享库 outbox 批处理断言。"""
    yield
    async with SessionLocal() as db:
        rows = (await db.execute(select(OutboxEvent).where(OutboxEvent.event_type == "audit.forward", OutboxEvent.status == "pending"))).scalars().all()
        for row in rows:
            if (row.payload or {}).get("actor_id") in {"test", "admin1", "test-restore", "p6-audit-tester"}:
                await db.delete(row)
        await db.commit()


def tag() -> str:
    return uuid.uuid4().hex[:10].upper()


@pytest.fixture(autouse=True)
async def _restore_groups():
    groups = ["features", "sms", "storage", "wechat", "message", "site"]
    snapshots = {}
    for group in groups:
        data = await mall_settings.get_group_settings(group)
        snapshots[group] = {item["key"]: data["values"].get(item["key"]) for item in data["items"]}
        snapshots[group]["__sensitive__"] = {item["key"] for item in data["items"] if item["sensitive"]}
    yield
    for group, values in snapshots.items():
        sensitive = values.pop("__sensitive__", set())
        restore = {}
        for key, value in values.items():
            if key in sensitive:
                restore[key] = value if value not in ("", None) else "__CLEAR__"
            else:
                restore[key] = value
        await mall_settings.save_group_settings(group, restore, actor_id="test-restore")


async def test_grouped_settings_validation_masking_encryption_and_feature_toggle() -> None:
    saved = await mall_settings.save_group_settings("site", {"site.name": f"阶段6站点-{tag()} ", "site.logo": "https://cdn.example.com/logo.png"}, actor_id="admin1")
    assert "site.name" in saved["changed"]
    site = await mall_settings.get_group_settings("site")
    assert site["values"]["site.name"].startswith("阶段6站点-")
    # 类型/范围/url/未知键校验
    with pytest.raises(DomainError) as exc:
        await mall_settings.save_group_settings("trading", {"mall.trading.auto_complete_days": 999}, actor_id="admin1")
    assert exc.value.code == "MALL_CONFIG_INVALID"
    with pytest.raises(DomainError) as exc2:
        await mall_settings.save_group_settings("site", {"site.logo": "javascript:alert(1)"}, actor_id="admin1")
    assert exc2.value.code == "MALL_CONFIG_INVALID"
    with pytest.raises(DomainError) as exc3:
        await mall_settings.save_group_settings("site", {"site.unknown": "x"}, actor_id="admin1")
    assert exc3.value.code == "MALL_CONFIG_INVALID"
    with pytest.raises(DomainError) as exc4:
        await mall_settings.get_group_settings("no_such_group")
    assert exc4.value.code == "MALL_CONFIG_UNKNOWN"
    # 敏感值加密存储、接口打码、KEEP_EXISTING 保留、__CLEAR__ 清空
    await mall_settings.save_group_settings("sms", {"sms.access_key_secret": "top-secret-value", "sms.enabled": True}, actor_id="admin1")
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, "sms.access_key_secret")
        assert row is not None and row.is_sensitive is True
        assert row.config_value.startswith("enc:v1:") and "top-secret-value" not in row.config_value
    masked = await mall_settings.get_group_settings("sms")
    secret_item = next(item for item in masked["items"] if item["key"] == "sms.access_key_secret")
    assert secret_item["value"] == "******" and secret_item["has_value"] is True
    assert await mall_settings.get_setting("sms.access_key_secret") == "top-secret-value"
    await mall_settings.save_group_settings("sms", {"sms.access_key_secret": "******"}, actor_id="admin1")
    assert await mall_settings.get_setting("sms.access_key_secret") == "top-secret-value"
    await mall_settings.save_group_settings("sms", {"sms.access_key_secret": "__CLEAR__"}, actor_id="admin1")
    assert await mall_settings.get_setting("sms.access_key_secret") == ""
    # 功能开关
    await mall_settings.save_group_settings("features", {"mall.features.selffetch": True}, actor_id="admin1")
    assert await mall_settings.feature_enabled("selffetch") is True
    public = await mall_settings.get_public_settings()
    assert "sms.access_key_secret" not in json.dumps(public) and "site" in public
    # 审计记录（打码/无密文）
    async with SessionLocal() as db:
        logs = (await db.execute(select(AuditLog).where(AuditLog.action == "mall.settings.update", AuditLog.actor_id == "admin1"))).scalars().all()
        assert logs
        assert all("top-secret-value" not in json.dumps(log.after_data or {}, ensure_ascii=False) for log in logs)
        for log in logs:
            await db.delete(log)
        await db.commit()


async def test_sms_mock_send_verify_rate_limit_one_time_and_logs() -> None:
    mobile = f"139{int(uuid.uuid4().hex[:8], 16) % 100000000:08d}"
    account = await make_account("p6", "sms")
    try:
        await mall_settings.save_group_settings("sms", {
            "sms.enabled": True, "sms.provider": "mock", "sms.rate_limit_seconds": 60,
            "sms.daily_limit": 3, "sms.code_ttl_seconds": 120, "sms.template_code": "TPL-CODE",
        }, actor_id="admin1")
        sent = await sms.send_code(account.id, "bind", mobile, ip="127.0.0.1")
        assert sent["sent"] is True and sent["provider"] == "mock" and len(sent["debug_code"]) == 6
        code = sent["debug_code"]
        with pytest.raises(DomainError) as exc:
            await sms.send_code(account.id, "bind", mobile)
        assert exc.value.code == "MALL_SMS_RATE_LIMITED"
        # 错码只消耗尝试次数，不删除验证码；正确码一次性消费
        with pytest.raises(DomainError) as wrong:
            await sms.verify_code("bind", mobile, "000000" if code != "000000" else "111111")
        assert wrong.value.code == "MALL_SMS_CODE_INVALID"
        assert (await sms.verify_code("bind", mobile, code))["verified"] is True
        with pytest.raises(DomainError) as reused:
            await sms.verify_code("bind", mobile, code)
        assert reused.value.code == "MALL_SMS_CODE_EXPIRED"
        # 发送记录不保存明文验证码，列表手机号脱敏
        logs = await sms.list_logs(mobile=mobile)
        assert logs["total"] >= 1
        assert all("code" != item.get("debug_code") for item in logs["items"])
        assert logs["items"][0]["mobile"].startswith("139") and "****" in logs["items"][0]["mobile"]
        async with SessionLocal() as db:
            row = await db.scalar(select(MallSmsLog).where(MallSmsLog.mobile == mobile).order_by(MallSmsLog.created_at.desc()))
            assert row is not None and row.code_hash and row.code_hash != code and code not in row.code_hash
        # 清除冷却后可再发；达到每日上限后拒绝
        fake = f"138{int(uuid.uuid4().hex[:8], 16) % 100000000:08d}"
        for _ in range(3):
            await redis_client.delete(f"mall:sms:cooldown:{fake}")
            await redis_client.delete(f"mall:sms:daily:{fake}:{__import__('app.shared.db', fromlist=['utcnow']).utcnow().strftime('%Y%m%d')}")
        for _ in range(3):
            await redis_client.delete(f"mall:sms:cooldown:{fake}")
            await sms.send_code(account.id, "bind", fake)
        await redis_client.delete(f"mall:sms:cooldown:{fake}")
        with pytest.raises(DomainError) as daily:
            await sms.send_code(account.id, "bind", fake)
        assert daily.value.code == "MALL_SMS_DAILY_LIMITED"
        await redis_client.delete(f"mall:sms:cooldown:{fake}")
        # 未配置真实凭据时明确报错并记录失败
        await mall_settings.save_group_settings("sms", {"sms.provider": "aliyun", "sms.access_key_id": "", "sms.access_key_secret": "__CLEAR__"}, actor_id="admin1")
        other = f"137{int(uuid.uuid4().hex[:8], 16) % 100000000:08d}"
        with pytest.raises(DomainError) as not_configured:
            await sms.send_code(account.id, "bind", other)
        assert not_configured.value.code == "MALL_SMS_NOT_CONFIGURED"
        failed = await sms.list_logs(mobile=other, status="failed")
        assert failed["total"] == 1
        # 清理 Redis 与日志
        for m in (mobile, fake, other):
            await redis_client.delete(f"mall:sms:cooldown:{m}")
            await redis_client.delete(f"mall:sms:daily:{m}:{__import__('app.shared.db', fromlist=['utcnow']).utcnow().strftime('%Y%m%d')}")
        async with SessionLocal() as db:
            await db.execute(delete(MallSmsLog).where(MallSmsLog.mobile.in_([mobile, fake, other])))
            await db.commit()
        await redis_client.delete(f"mall:sms:cooldown:{mobile}")
    finally:
        await cleanup(account.id)


async def test_messaging_multi_channel_template_idempotency_and_degradation() -> None:
    account = await make_account("p6", "msg")
    phone = f"136{int(uuid.uuid4().hex[:8], 16) % 100000000:08d}"
    scene = f"p6_scene_{tag()}"
    try:
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(Account, account.id)
                row.phone = phone
        await mall_settings.save_group_settings("sms", {"sms.enabled": True, "sms.provider": "mock"}, actor_id="admin1")
        await mall_settings.save_group_settings("message", {"mall.message.site_enabled": True, "mall.message.sms_enabled": True, "mall.message.wechat_enabled": True}, actor_id="admin1")
        await mall_settings.save_group_settings("wechat", {"mnp.mock": True, "mnp.subscribe_template_id": "TPL-WX"}, actor_id="admin1")
        await wechat.bind_mini(account.id, f"code-{tag()}")
        template = await messaging.save_template({"scene": scene, "name": "测试模板", "channels": ["site", "sms", "wechat"], "title": "通知 {title}", "content": "订单 {order_no} 已完成", "status": "on"})
        key = f"p6-notify-{tag()}"
        results = await messaging.send_scene_message(scene, account.id, {"title": "测试", "order_no": "SO-P6-1"}, idempotency_key=key)
        assert len(results) == 3
        assert {item["channel"] for item in results} == {"site", "sms", "wechat"}
        assert all(item["status"] == "sent" for item in results), results
        assert results[0]["content"] == "订单 SO-P6-1 已完成"
        again = await messaging.send_scene_message(scene, account.id, {"title": "测试", "order_no": "SO-P6-1"}, idempotency_key=key)
        assert all(item.get("skipped") for item in again)
        logs = await messaging.list_logs(scene=scene)
        assert logs["total"] == 3
        # 关闭短信/微信渠道后跳过并记录原因，不抛错
        await mall_settings.save_group_settings("message", {"mall.message.sms_enabled": False, "mall.message.wechat_enabled": False}, actor_id="admin1")
        degraded = await messaging.send_scene_message(scene, account.id, {"title": "降级", "order_no": "SO-P6-2"}, idempotency_key=f"{key}-2")
        by_channel = {item["channel"]: item for item in degraded}
        assert by_channel["sms"]["status"] == "skipped" and by_channel["sms"]["error"]
        assert by_channel["wechat"]["status"] == "skipped" and by_channel["wechat"]["error"]
        assert by_channel["site"]["status"] == "sent"
        # 公众号回调：验签 + 关键词回复
        await mall_settings.save_group_settings("wechat", {"wechat.mock": False, "wechat.token": "p6-token", "oa.auto_reply": [{"keyword": "人工", "reply": "请在此留言"}]}, actor_id="admin1")
        signature = wechat.oa_signature("p6-token", "1700000000", "nonce1")
        xml = "<xml><ToUserName><![CDATA[gh_1]]></ToUserName><FromUserName><![CDATA[u1]]></FromUserName><CreateTime>1</CreateTime><MsgType><![CDATA[text]]></MsgType><Content><![CDATA[我要人工]]></Content></xml>"
        reply = await wechat.oa_handle(xml, signature=signature, timestamp="1700000000", nonce="nonce1")
        assert reply["reply"] == "请在此留言" and "请在此留言" in reply["xml"]
        with pytest.raises(DomainError) as bad_sig:
            await wechat.oa_handle(xml, signature="bad", timestamp="1700000000", nonce="nonce1")
        assert bad_sig.value.code == "WECHAT_OA_SIGNATURE_INVALID"
        # 清理
        async with SessionLocal() as db:
            await db.execute(delete(MallNotifyLog).where(MallNotifyLog.account_id == account.id))
            await db.execute(delete(MallMessageTemplate).where(MallMessageTemplate.id == template["id"]))
            await db.execute(delete(MallUserAuth).where(MallUserAuth.account_id == account.id))
            await db.commit()
    finally:
        await cleanup(account.id)


async def test_storage_local_upload_reference_guard_and_unconfigured_object_storage() -> None:
    uploaded = await files.save_upload(b"p6 storage content", filename="p6.txt", content_type="text/plain", uploader_id="admin1")
    product_id = ""
    try:
        assert uploaded["provider"] == "local"
        assert (UPLOAD_DIR / uploaded["file_path"]).is_file()
        product = None
        async with SessionLocal() as db:
            async with db.begin():
                product = Product(sku=f"SKU-{tag()}", title="阶段6引用保护", price=10, min_price=10, stock=1, status="on", image_url=uploaded["url"])
                db.add(product)
                await db.flush()
                product_id = product.id
        with pytest.raises(DomainError) as exc:
            await files.delete_file(uploaded["id"], remove_physical=True)
        assert exc.value.code == "MALL_FILE_IN_USE"
        assert any(ref["id"] == product_id for ref in (exc.value.data or {}).get("references", []))
        async with SessionLocal() as db:
            async with db.begin():
                p = await db.get(Product, product_id)
                p.image_url = ""
        removed = await files.delete_file(uploaded["id"], remove_physical=True)
        assert removed["physical_removed"] is True
        assert not (UPLOAD_DIR / uploaded["file_path"]).exists()
        async with SessionLocal() as db:
            assert await db.scalar(select(Product).where(Product.id == product_id)) is not None
        # 显式选择云存储但缺少凭据时明确报错（不伪成功）
        await mall_settings.save_group_settings("storage", {"storage.provider": "aliyun_oss"}, actor_id="admin1")
        with pytest.raises(DomainError) as unconfigured:
            await storage.save(b"x", filename="x.txt", mime="text/plain")
        assert unconfigured.value.code == "MALL_STORAGE_NOT_CONFIGURED"
        cfg = await mall_settings.get_group_settings("storage")
        assert next(item for item in cfg["items"] if item["key"] == "storage.access_key_secret")["value"] in {"", "******"}
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                if product_id:
                    await db.execute(delete(Product).where(Product.id == product_id))
        await cleanup()


async def test_statistics_cron_jobs_cache_clear_and_exports() -> None:
    overview = await statistics.overview(30)
    assert set(overview) >= {"members", "products", "trade", "visits"}
    assert overview["range_days"] == 30 and "order_no" not in json.dumps(overview)
    saved = scheduler.snapshot_jobs()
    scheduler.clear_jobs()
    ran = {"count": 0}

    async def p6_job() -> dict[str, int]:
        ran["count"] += 1
        return {"ok": 1}

    scheduler.register_job("p6_test_job", p6_job)
    try:
        await ops.save_job("p6_test_job", {"name": "阶段6测试任务", "cron": "*/5 * * * *", "enabled": True})
        jobs = await ops.list_jobs()
        keys = [item["key"] for item in jobs["items"]]
        assert "p6_test_job" in keys and jobs["whitelist"] == ["p6_test_job"]
        with pytest.raises(DomainError) as bad_key:
            await ops.save_job("sh -c rm -rf /", {"enabled": True})
        assert bad_key.value.code == "MALL_CRON_NOT_REGISTERED"
        with pytest.raises(DomainError) as bad_cron:
            await ops.save_job("p6_test_job", {"cron": "99 * * * *"})
        assert bad_cron.value.code == "VALIDATION_ERROR"
        # 任务锁：已存在锁时拒绝重复执行
        await redis_client.set(f"{ops.CRON_LOCK_PREFIX}p6_test_job", "other", ex=30)
        with pytest.raises(DomainError) as locked:
            await ops.run_job("p6_test_job", "admin1")
        assert locked.value.code == "MALL_CRON_LOCKED"
        await redis_client.delete(f"{ops.CRON_LOCK_PREFIX}p6_test_job")
        result = await ops.run_job("p6_test_job", "admin1")
        assert result["ok"] is True and ran["count"] == 1
        listed = await ops.list_jobs()
        item = next(x for x in listed["items"] if x["key"] == "p6_test_job")
        assert item["run_count"] >= 1 and item["last_result"]
        # cron 匹配
        from datetime import datetime

        assert ops.cron_matches("*/5 * * * *", datetime(2026, 1, 1, 0, 10)) is True
        assert ops.cron_matches("*/5 * * * *", datetime(2026, 1, 1, 0, 11)) is False
        # 缓存白名单清理：只删命名空间内，不触碰验证码/锁
        await redis_client.set("mall:search_history:test-a", "1", ex=60)
        keep_key = "mall:sms:cooldown:p6-keep"
        await redis_client.set(keep_key, "1", ex=60)
        cleared = await ops.clear_cache("search_history")
        assert cleared["deleted"] >= 1
        assert await redis_client.get("mall:search_history:test-a") is None
        assert await redis_client.get(keep_key) == "1"
        with pytest.raises(DomainError) as bad_ns:
            await ops.clear_cache("mall:")
        assert bad_ns.value.code == "VALIDATION_ERROR"
        await redis_client.delete(keep_key)
        # 审计日志 + 日志导出 + 业务导出
        await audit("p6-audit-tester", "admin", "mall.p6.test", "system_config", "k1", after={"secret": "no"})
        logs = await ops.list_mall_logs(action="mall.p6.test", actor_id="p6-audit-tester")
        assert logs["total"] == 1
        csv_text = await ops.export_mall_logs(action="mall.p6.test")
        assert csv_text.startswith("\ufeff") and "mall.p6.test" in csv_text
        members_csv = await ops.export_members()
        products_csv = await ops.export_products()
        orders_csv = await ops.export_orders({})
        assert members_csv.startswith("\ufeff") and "账号ID" in members_csv
        assert products_csv.startswith("\ufeff") and "商品ID" in products_csv
        assert orders_csv.startswith("\ufeff") and "订单号" in orders_csv
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(MallCronJob).where(MallCronJob.key == "p6_test_job"))
            await db.execute(delete(AuditLog).where(AuditLog.actor_id == "p6-audit-tester", AuditLog.action == "mall.p6.test"))
            await db.commit()
        scheduler.clear_jobs()
        for name, func in saved:
            scheduler.register_job(name, func)


def test_phase6_routes_registered() -> None:
    user_paths = {getattr(route, "path", "") for route in user_api.router.routes}
    admin_paths = {getattr(route, "path", "") for route in admin_api.router.routes}
    for path in ("/api/v1/mall/sms/send", "/api/v1/mall/wechat/mini/bind", "/api/v1/mall/wechat/oa/callback"):
        assert path in user_paths, path
    for path in (
        "/api/v1/admin/mall/settings/groups", "/api/v1/admin/mall/settings/{group}",
        "/api/v1/admin/mall/sms/config", "/api/v1/admin/mall/sms/test-send", "/api/v1/admin/mall/sms/logs",
        "/api/v1/admin/mall/storage/config", "/api/v1/admin/mall/wechat/status", "/api/v1/admin/mall/wechat/config",
        "/api/v1/admin/mall/message-templates", "/api/v1/admin/mall/notify-logs", "/api/v1/admin/mall/notify-logs/test",
        "/api/v1/admin/mall/stats/overview", "/api/v1/admin/mall/logs", "/api/v1/admin/mall/logs/export",
        "/api/v1/admin/mall/cron/jobs", "/api/v1/admin/mall/cron/jobs/{key}", "/api/v1/admin/mall/cron/jobs/{key}/run",
        "/api/v1/admin/mall/cache/clear", "/api/v1/admin/mall/exports/orders", "/api/v1/admin/mall/exports/members",
        "/api/v1/admin/mall/exports/products",
    ):
        assert path in admin_paths, path
