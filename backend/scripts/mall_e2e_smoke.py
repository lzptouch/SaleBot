"""商城端到端冒烟脚本：真实 HTTP 走完整闭环（登录 → 浏览 → 加购 → 下单 → 支付 → 订单）。

用法：.venv/bin/python -m scripts.mall_e2e_smoke
前置：后端已启动在 127.0.0.1:8100，MySQL/Redis/Mongo 可用，scripts.seed 已跑过。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid

BASE = os.getenv("SMOKE_BASE", "http://127.0.0.1:8100")
FAILURES: list[str] = []
STEPS = 0


def call(
    method: str,
    path: str,
    body: dict | None = None,
    token: str = "",
    client: str = "user",
    cookie: str = "",
    csrf: str = "",
) -> tuple[int, dict]:
    """发起一次 API 调用。会话走 Cookie + CSRF 头（与前端 api-client 契约一致）。"""
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Client-App", client)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if cookie:
        req.add_header("Cookie", cookie)
    if csrf and method not in ("GET", "HEAD", "OPTIONS"):
        req.add_header("X-CSRF-Token", csrf)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def check(label: str, condition: bool, detail: str = "") -> None:
    global STEPS
    STEPS += 1
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}  {detail}")
        FAILURES.append(f"{label} {detail}")


def raw_call(
    method: str,
    path: str,
    body: dict | None = None,
    client: str = "user",
) -> tuple[int, dict, list[str]]:
    """发起调用并回传全部 Set-Cookie 头（用于抓取会话 cookie）。"""
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Client-App", client)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            cookies = resp.headers.get_all("set-cookie") or []
            return resp.status, json.loads(resp.read().decode()), cookies
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        cookies = exc.headers.get_all("set-cookie") or []
        try:
            return exc.code, json.loads(raw), cookies
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}, cookies


class Session:
    """一次登录会话：携带 Cookie 与 CSRF token（与前端 api-client 契约一致）。"""

    def __init__(self, username: str, password: str, client: str = "user"):
        self.client = client
        self.cookie = ""
        self.csrf = ""
        self._login(username, password)

    def _login(self, username: str, password: str) -> None:
        status, body, cookies = raw_call(
            "POST",
            "/api/v1/auth/login",
            {"identifier": username, "password": password},
            client=self.client,
        )
        if status != 200:
            print(f"  LOGIN FAIL {username}: {status} {body}")
            return
        data = body.get("data") or {}
        pairs = []
        for header in cookies:
            piece = header.split(";")[0].strip()
            if "=" in piece:
                pairs.append(piece)
                name, value = piece.split("=", 1)
                if "csrf" in name:
                    self.csrf = value
        self.cookie = "; ".join(pairs)
        if not self.csrf:
            self.csrf = str(data.get("csrf") or data.get("csrf_token") or "")

    def get(self, path: str) -> tuple[int, dict]:
        return call("GET", path, client=self.client, cookie=self.cookie, csrf=self.csrf)

    def post(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        return call("POST", path, body or {}, client=self.client, cookie=self.cookie, csrf=self.csrf)

    def patch(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        return call("PATCH", path, body or {}, client=self.client, cookie=self.cookie, csrf=self.csrf)

    def delete(self, path: str) -> tuple[int, dict]:
        return call("DELETE", path, client=self.client, cookie=self.cookie, csrf=self.csrf)

    def put(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        return call("PUT", path, body or {}, client=self.client, cookie=self.cookie, csrf=self.csrf)


def main() -> int:
    print("== 1. 登录 ==")
    user = Session("user01", "User@123456", "user")
    check("user01 登录成功", bool(user.csrf))
    admin = Session("admin", "Admin@123456", "admin")
    check("admin 登录成功", bool(admin.csrf))
    if not user.csrf or not admin.csrf:
        return 1

    print("== 2. 商品目录 ==")
    status, body = user.get("/api/v1/mall/products?page=1&page_size=50")
    check("商品列表 200", status == 200, str(body)[:200])
    products = (body.get("data") or {}).get("items") or []
    # 演示库商品数会超过单页上限（50），种子商品排在末页，必须翻页合并
    total = int((body.get("data") or {}).get("total") or len(products))
    for page in range(2, max(3, total // 50 + 2)):
        status, extra = user.get(f"/api/v1/mall/products?page={page}&page_size=50")
        rows = (extra.get("data") or {}).get("items") or []
        if not rows:
            break
        products.extend(rows)
    check("商品列表非空", len(products) > 0, f"count={len(products)}")
    check("价格是数字", all(isinstance(p.get("price"), (int, float)) for p in products))
    check("字段含 delivery_type", all("delivery_type" in p for p in products))

    # 下单目标固定选虚拟商品 —— 实物商品必须填收货信息，另行单独验证
    virtual_products = [p for p in products if p.get("delivery_type") == "virtual"]
    check("存在虚拟商品", len(virtual_products) > 0, f"count={len(products)}")
    # 必须选**在售且规格有库存**的虚拟商品：演示库被历次运行弄脏后，
    # SPU 汇总库存与规格库存可能脱节（汇总高不代表每个规格有货），
    # 因此逐个候选取详情验证规格库存，选错商品会让下单连锁失败。
    target = None
    skus: list = []
    stocked_skus: list = []
    candidates = [p for p in virtual_products if p.get("status") == "on" and int(p.get("stock") or 0) >= 10]
    for cand in candidates:
        status, body = user.get(f"/api/v1/mall/products/{cand['id']}")
        if status != 200:
            continue
        detail = body.get("data") or {}
        cand_skus = detail.get("skus") or []
        good = [s for s in cand_skus if int(s.get("stock") or 0) >= 3 and "price" in s and "stock" in s]
        if good:
            target, skus, stocked_skus = cand, cand_skus, good
            break
    check("存在可下单的虚拟商品与规格", target is not None, f"候选={len(candidates)}")

    status, body = user.get("/api/v1/mall/categories")
    check("类目 200", status == 200)

    print("== 3. 购物车 ==")
    # 先清空购物车：上次运行残留的行会让「数量累加」断言读到旧数量
    status, body = user.get("/api/v1/mall/cart")
    for row in (body.get("data") or {}).get("items") or []:
        user.delete(f"/api/v1/mall/cart/{row['id']}")
    sku_id = stocked_skus[0]["id"] if stocked_skus else (skus[0]["id"] if skus else target["id"])
    status, body = user.post("/api/v1/mall/cart", {"sku_id": sku_id, "quantity": 2})
    check("加购 200", status == 200, str(body)[:300])
    status, body = user.post("/api/v1/mall/cart", {"sku_id": sku_id, "quantity": 1})
    check("重复加购数量累加", (body.get("data") or {}).get("quantity") == 3, str(body)[:200])
    status, body = user.get("/api/v1/mall/cart")
    cart = body.get("data") or {}
    check("购物车小计为 Decimal 两位", isinstance(cart.get("selected_amount"), (int, float)))
    items = cart.get("items") or []
    same_sku_rows = [i for i in items if i.get("sku_id") == sku_id]
    check("同 SKU 只有一行（数量累加）", len(same_sku_rows) == 1, f"sku_rows={len(same_sku_rows)}")
    check("累加后数量为 3", same_sku_rows and same_sku_rows[0].get("quantity") == 3, str(same_sku_rows))

    print("== 4. 下单 ==")
    request_id = f"req_smoke_{uuid.uuid4().hex[:12]}"
    status, body = user.post(
        "/api/v1/mall/orders",
        {
            "items": [{"sku_id": sku_id, "quantity": 2}],
            "request_id": request_id,
            "remark": "冒烟测试订单",
        },
    )
    check("下单 200", status == 200, str(body)[:300])
    order = (body.get("data") or {}).get("order") or {}
    order_id = order.get("id")
    check("订单状态为 created", order.get("status") == "created", str(order.get("status")))
    check("订单金额为数字", isinstance(order.get("total_amount"), (int, float)))

    status, body = user.post(
        "/api/v1/mall/orders",
        {"items": [{"sku_id": sku_id, "quantity": 2}], "request_id": request_id},
    )
    check("重复下单幂等返回同一订单", (body.get("data") or {}).get("order", {}).get("id") == order_id)
    check("幂等命中标记", (body.get("data") or {}).get("idempotent") is True)

    print("== 5. 支付 ==")
    status, body = user.post(f"/api/v1/mall/orders/{order_id}/pay", {"method": "mock"})
    check("支付 200", status == 200, str(body)[:300])
    paid_order = (body.get("data") or {}).get("order") or {}
    check("订单变为 paid 或 completed", paid_order.get("status") in ("paid", "completed"), str(paid_order.get("status")))

    status, body = user.post(f"/api/v1/mall/orders/{order_id}/pay", {"method": "mock"})
    check("重复支付幂等不报错", status == 200, str(body)[:200])

    print("== 6. 订单查询 ==")
    status, body = user.get("/api/v1/mall/orders")
    check("订单列表 200", status == 200)
    check("订单列表含新订单", any(o.get("id") == order_id for o in (body.get("data") or {}).get("items") or []))
    status, body = user.get(f"/api/v1/mall/orders/{order_id}")
    check("订单详情 200", status == 200)
    check("订单详情含明细", len((body.get("data") or {}).get("items") or []) > 0)

    print("== 7. 状态机守卫 ==")
    status, body = user.post(f"/api/v1/mall/orders/{order_id}/confirm", {})
    check("已完成订单确认收货被拒(409)", status == 409, f"status={status} {str(body)[:150]}")

    # 实物商品缺收货信息必须被拒
    physical = next((p for p in products if p.get("delivery_type") == "physical"), None)
    if physical:
        status, body = user.post(
            "/api/v1/mall/orders",
            {
                "items": [{"product_id": physical["id"], "quantity": 1}],
                "request_id": f"req_smoke_phys_{uuid.uuid4().hex[:12]}",
            },
        )
        check("实物商品缺收货信息被拒(422)", status == 422, f"status={status} {str(body)[:150]}")

    print("== 8. 余额支付 ==")
    status, body = user.get("/api/v1/mall/balance")
    check("余额查询 200", status == 200)
    # 充值额需覆盖订单金额（商品单价 699 起）
    status, body = user.post("/api/v1/mall/balance/recharge", {"amount": 100000})
    check("充值 200", status == 200, str(body)[:200])
    balance_after = (body.get("data") or {}).get("balance") or {}
    check("充值后余额已增加", float(balance_after.get("balance") or 0) >= 100000, str(balance_after))
    status, body = user.post(
        "/api/v1/mall/orders",
        {"items": [{"sku_id": sku_id, "quantity": 1}], "request_id": f"req_smoke_balance_{uuid.uuid4().hex[:12]}"},
    )
    bal_order_id = ((body.get("data") or {}).get("order") or {}).get("id")
    status, body = user.post(f"/api/v1/mall/orders/{bal_order_id}/pay", {"method": "balance"})
    check("余额支付 200", status == 200, str(body)[:300])
    check("余额支付后订单已支付", (body.get("data") or {}).get("order", {}).get("status") in ("paid", "completed"))
    status, body = user.post(f"/api/v1/mall/orders/{bal_order_id}/pay", {"method": "balance"})
    check("余额支付重复提交幂等", status == 200 and (body.get("data") or {}).get("idempotent") is True, str(body)[:200])

    print("== 9. 权限隔离 ==")
    status, body = user.get("/api/v1/admin/mall/stats")
    check("用户访问管理端 403", status == 403, f"status={status}")
    status, body = admin.get("/api/v1/admin/mall/stats")
    check("管理员访问看板 200", status == 200, str(body)[:200])
    stats = body.get("data") or {}
    check("看板含成交额", "revenue" in stats, str(stats)[:200])

    print("== 10. 管理端商品与库存 ==")
    status, body = admin.post(
        "/api/v1/admin/mall/products",
        {
            "title": "冒烟测试商品",
            "sku": f"SMOKE-{uuid.uuid4().hex[:8].upper()}",
            "category": "测试",
            "price": 88.88,
            "delivery_type": "physical",
            "status": "draft",
            "skus": [{"code": f"SMOKE-SKU-{uuid.uuid4().hex[:8].upper()}", "spec_text": "红色", "price": 88.88, "stock": 5}],
        },
    )
    check("新增商品 200", status == 200, str(body)[:300])
    new_product = body.get("data") or {}
    status, body = admin.post(f"/api/v1/admin/mall/products/{new_product.get('id')}/publish", {"action": "on"})
    check("上架商品 200", status == 200, str(body)[:200])
    status, body = admin.get("/api/v1/admin/mall/skus?product_id=" + str(new_product.get("id")))
    sku_rows = (body.get("data") or {}).get("items") or []
    check("SKU 列表非空", len(sku_rows) > 0)
    if sku_rows:
        status, body = admin.post(f"/api/v1/admin/mall/skus/{sku_rows[0]['id']}/stock", {"delta": 10})
        check("库存调整 200", status == 200, str(body)[:200])
        check("库存已增加", (body.get("data") or {}).get("stock") == 15, str(body.get("data")))

    print("== 11. 管理端订单列表 ==")
    status, body = admin.get("/api/v1/admin/mall/orders")
    check("管理端订单列表 200", status == 200)
    check("管理端可见订单", len((body.get("data") or {}).get("items") or []) > 0)

    print("== 12. 浏览量与购买量 ==")
    status, body = user.get(f"/api/v1/mall/products/{target['id']}")
    views_first = int(((body.get("data") or {}).get("views")) or 0)
    check("详情含浏览量字段", "views" in (body.get("data") or {}), str(body)[:200])
    status, body = user.get(f"/api/v1/mall/products/{target['id']}")
    views_second = int(((body.get("data") or {}).get("views")) or 0)
    check("用户端浏览量递增", views_second == views_first + 1, f"{views_first} -> {views_second}")
    check("详情含购买量", "sales" in (body.get("data") or {}))
    status, body = admin.get(f"/api/v1/admin/mall/products/{target['id']}")
    admin_views = int(((body.get("data") or {}).get("views")) or 0)
    check("管理端查看不计数浏览量", admin_views == views_second, f"admin={admin_views} user={views_second}")

    print("== 13. 管理端商品编辑与删除 ==")
    tag = uuid.uuid4().hex[:8].upper()
    status, body = admin.post(
        "/api/v1/admin/mall/products",
        {
            "title": "冒烟测试可删除商品",
            "sku": f"SMOKE-DEL-{tag}",
            "category": "测试",
            "price": 19.90,
            "delivery_type": "virtual",
            "status": "draft",
            "skus": [
                {
                    "code": f"SMOKE-DEL-SKU-{tag}",
                    "spec_text": "标准",
                    "price": 19.90,
                    "stock": 3,
                }
            ],
        },
    )
    check("新建待删商品 200", status == 200, str(body)[:300])
    del_product = body.get("data") or {}
    del_product_id = del_product.get("id")

    status, body = admin.patch(f"/api/v1/admin/mall/products/{del_product_id}", {"title": "冒烟测试可删除商品（改）"})
    check("编辑商品 200", status == 200, str(body)[:200])
    check("编辑后标题已更新", (body.get("data") or {}).get("title") == "冒烟测试可删除商品（改）", str(body)[:200])

    status, body = admin.get(f"/api/v1/admin/mall/products/{del_product_id}")
    check("管理端商品详情 200", status == 200, str(body)[:200])
    detail_skus = (body.get("data") or {}).get("skus") or []
    check("管理端详情含规格", len(detail_skus) > 0)

    status, body = admin.post(
        f"/api/v1/admin/mall/products/{del_product_id}/skus",
        {"code": f"SMOKE-DEL-SKU2-{tag}", "spec_text": "升级", "price": 29.90, "stock": 2},
    )
    check("新增规格 200", status == 200, str(body)[:300])
    new_sku = body.get("data") or {}
    check("新增规格价格正确", float(new_sku.get("price") or 0) == 29.90, str(new_sku)[:200])

    status, body = admin.patch(f"/api/v1/admin/mall/skus/{new_sku.get('id')}", {"price": 39.90, "stock": 5})
    check("编辑规格 200", status == 200, str(body)[:200])
    check("编辑规格价格已更新", float((body.get("data") or {}).get("price") or 0) == 39.90, str(body)[:200])

    status, body = admin.delete(f"/api/v1/admin/mall/skus/{new_sku.get('id')}")
    check("删除规格 200", status == 200, str(body)[:200])

    status, body = admin.delete(f"/api/v1/admin/mall/products/{del_product_id}")
    check("删除商品 200", status == 200, str(body)[:200])
    status, body = admin.get(f"/api/v1/admin/mall/products/{del_product_id}")
    check("删除后商品不可查", status == 404, f"status={status}")

    # 有成交记录的商品不能删，只能下架
    status, body = admin.delete(f"/api/v1/admin/mall/products/{target['id']}")
    check("有成交记录商品删除被拒(409)", status == 409, f"status={status} {str(body)[:200]}")

    print("== 14. 消息中心与热销推送 ==")
    status, body = user.get("/api/v1/user/messages")
    check("我的消息列表 200", status == 200, str(body)[:200])
    check("消息列表含字段", all(k in (body.get("data") or [{}])[0] for k in ("id", "kind", "title", "read")) if body.get("data") else True)

    status, body = user.get("/api/v1/user/messages/hot-products")
    check("热销榜 200", status == 200, str(body)[:200])
    board = body.get("data") or {}
    check("热销榜含口径字段", board.get("metric") == "quantity", str(board)[:200])
    check("热销榜含商品条目", isinstance(board.get("items"), list), str(board)[:200])

    status, body = admin.post("/api/v1/admin/mall/messages/hot-products/run", {"force": True})
    check("管理端手动触发热销榜 200", status == 200, str(body)[:200])
    check("手动触发已推送", (body.get("data") or {}).get("skipped") is False, str(body.get("data"))[:200])

    status, body = admin.post("/api/v1/admin/mall/messages/hot-products/run", {})
    check("同日重复触发被幂等跳过", (body.get("data") or {}).get("skipped") is True, str(body.get("data"))[:200])

    status, body = user.get("/api/v1/user/messages")
    messages = body.get("data") or []
    check("推送后用户收到消息", len(messages) > 0, f"count={len(messages)}")
    if messages:
        status, body = user.post(f"/api/v1/user/messages/{messages[0]['id']}/read", {})
        check("标记已读 200", status == 200, str(body)[:200])
        check("已读标记生效", (body.get("data") or {}).get("read") is True, str(body.get("data"))[:200])
        status, body = user.post("/api/v1/user/messages/umsg_not_exist/read", {})
        check("标记他人消息 404", status == 404, f"status={status}")

    status, body = user.get("/api/v1/admin/mall/messages/hot-products")
    check("用户访问管理端热销榜 403", status == 403, f"status={status}")

    print("== 15. 营销丰富化与三类消息中心 ==")
    status, body = user.get("/api/v1/mall/categories/tree")
    check("用户端类目树 200", status == 200 and isinstance((body.get("data") or {}).get("items"), list), str(body)[:200])

    status, body = admin.post("/api/v1/admin/mall/categories", {"name": f"冒烟一级类目-{tag}"})
    check("管理端新建一级类目 200", status == 200, str(body)[:200])
    root_cat_id = (body.get("data") or {}).get("id")
    status, body = admin.post("/api/v1/admin/mall/categories", {"name": f"冒烟二级类目-{tag}", "parent_id": root_cat_id})
    check("管理端新建二级类目 200", status == 200, str(body)[:200])
    child_cat_id = (body.get("data") or {}).get("id")
    status, body = admin.patch(f"/api/v1/admin/mall/categories/{child_cat_id}", {"name": f"冒烟二级类目-{tag}-改"})
    check("编辑类目 200", status == 200, str(body)[:200])
    status, body = admin.delete(f"/api/v1/admin/mall/categories/{root_cat_id}")
    check("有子类目删除被拒(409)", status == 409, f"status={status}")
    admin.delete(f"/api/v1/admin/mall/categories/{child_cat_id}")
    status, body = admin.delete(f"/api/v1/admin/mall/categories/{root_cat_id}")
    check("删除空类目 200", status == 200, str(body)[:200])

    status, body = user.get("/api/v1/mall/banners")
    check("用户端 Banner 列表 200", status == 200 and len((body.get("data") or {}).get("items") or []) > 0, str(body)[:200])
    status, body = admin.post("/api/v1/admin/mall/banners", {"title": f"冒烟Banner-{tag}", "image_url": "/mall/banner-sale.svg", "link_type": "url", "link_value": "/mall"})
    check("管理端新建 Banner 200", status == 200, str(body)[:200])
    banner_id = (body.get("data") or {}).get("id")
    status, body = admin.patch(f"/api/v1/admin/mall/banners/{banner_id}", {"status": "off"})
    check("Banner 停用 200", status == 200, str(body)[:200])
    status, body = admin.delete(f"/api/v1/admin/mall/banners/{banner_id}")
    check("删除 Banner 200", status == 200, str(body)[:200])

    status, body = user.get("/api/v1/mall/recommends?pool=featured")
    check("推荐池查询 200", status == 200 and len((body.get("data") or {}).get("items") or []) > 0, str(body)[:200])
    status, body = admin.post("/api/v1/admin/mall/recommends", {"pool": "featured", "product_id": target["id"]})
    check("管理端配置推荐 200", status == 200, str(body)[:200])
    rec_id = (body.get("data") or {}).get("id")
    status, body = admin.delete(f"/api/v1/admin/mall/recommends/{rec_id}")
    check("移除推荐 200", status == 200, str(body)[:200])

    status, body = admin.post("/api/v1/admin/mall/coupons", {"title": f"冒烟满100减15-{tag}", "type": "cash", "threshold_amount": 100, "discount_amount": 15, "total_quantity": 50, "per_user_limit": 1, "valid_type": "relative", "valid_days": 7})
    check("管理端创建优惠券 200", status == 200, str(body)[:200])
    coupon_id = (body.get("data") or {}).get("id")
    status, body = admin.post(f"/api/v1/admin/mall/coupons/{coupon_id}/grant", {})
    check("定向发券 200", status == 200 and (body.get("data") or {}).get("granted", 0) >= 1, str(body)[:200])

    status, body = user.get("/api/v1/mall/coupons")
    check("可领优惠券列表 200", status == 200 and len((body.get("data") or {}).get("items") or []) > 0, str(body)[:200])
    status, body = admin.post("/api/v1/admin/mall/coupons", {"title": f"冒烟自领券-{tag}", "type": "discount", "discount_rate": 0.9, "total_quantity": 10, "valid_type": "relative", "valid_days": 7})
    claimable_id = (body.get("data") or {}).get("id")
    status, body = user.post(f"/api/v1/mall/coupons/{claimable_id}/claim", {})
    check("用户领券 200", status == 200, str(body)[:200])
    user_coupon_id = (body.get("data") or {}).get("id")
    status, body = user.get("/api/v1/mall/coupons/mine?status=unused")
    check("我的优惠券含未使用券", status == 200 and any(c["id"] == user_coupon_id for c in (body.get("data") or {}).get("items") or []), str(body)[:200])

    status, body = user.post("/api/v1/mall/checkout/preview", {"items": [{"sku_id": sku_id, "quantity": 1}], "user_coupon_id": user_coupon_id})
    preview = body.get("data") or {}
    check("结算试算含优惠抵扣", status == 200 and float(preview.get("pay_amount") or 0) < float(preview.get("total_amount") or 0), str(preview)[:200])

    status, body = user.post("/api/v1/mall/addresses", {"receiver_name": "冒烟收货人", "receiver_phone": "13800000000", "region": "深圳市南山区", "detail": "科技园 1 号", "is_default": True})
    check("新增收货地址 200", status == 200, str(body)[:200])
    addr_id = (body.get("data") or {}).get("id")
    status, body = user.get("/api/v1/mall/addresses")
    check("地址簿查询 200", status == 200 and any(a["id"] == addr_id for a in (body.get("data") or {}).get("items") or []), str(body)[:200])
    status, body = user.patch(f"/api/v1/mall/addresses/{addr_id}", {"detail": "科技园 2 号"})
    check("编辑收货地址 200", status == 200, str(body)[:200])
    status, body = user.delete(f"/api/v1/mall/addresses/{addr_id}")
    check("删除收货地址 200", status == 200, str(body)[:200])

    status, body = user.post("/api/v1/mall/cart/select-all", {"selected": True})
    check("购物车全选 200", status == 200, str(body)[:200])
    status, body = user.delete("/api/v1/mall/cart/invalid")
    check("清空失效购物车 200", status == 200, str(body)[:200])

    status, body = admin.post("/api/v1/admin/mall/messages/campaign", {"title": f"冒烟大促-{tag}", "content": "限时优惠已开启", "link": "/mall"})
    check("管理端推送优惠活动 200", status == 200 and (body.get("data") or {}).get("delivered", 0) >= 1, str(body)[:200])

    status, body = user.get("/api/v1/user/messages/summary")
    summary = body.get("data") or {}
    check("消息摘要含三类未读", status == 200 and all(k in summary for k in ("system_unread", "promotion_unread", "sales_unread", "service_unread")), str(summary)[:200])
    status, body = user.get("/api/v1/user/messages?category=promotion&paged=true")
    check("优惠消息游标分页 200", status == 200 and "items" in (body.get("data") or {}), str(body)[:200])
    status, body = user.post("/api/v1/user/messages/read-all", {"category": "promotion"})
    check("优惠活动全部已读 200", status == 200, str(body)[:200])
    status, body = user.get("/api/v1/user/messages/summary")
    check("已读后优惠未读清零", (body.get("data") or {}).get("promotion_unread") == 0, str(body)[:200])

    status, body = user.get("/api/v1/auth/me")
    me = (body.get("data") or {}).get("account") or (body.get("data") or {})
    user_id = me.get("id") or ""
    status, body = user.get("/api/v1/user/service/sessions")
    svc_sessions = body.get("data") or []
    svc_session_id = svc_sessions[0]["id"] if svc_sessions else ""
    if not svc_session_id:
        status, body = user.post("/api/v1/user/service/sessions", {})
        svc_session_id = (body.get("data") or {}).get("id") or ""

    status, body = user.post(f"/api/v1/user/sales/threads/customer:{user_id}/read", {})
    check("销售会话已读游标 200", status == 200 and (body.get("data") or {}).get("unread_count") == 0, str(body)[:200])
    status, body = user.post(f"/api/v1/user/service/sessions/{svc_session_id}/read", {})
    check("客服会话已读游标 200", status == 200 and (body.get("data") or {}).get("unread_count") == 0, str(body)[:200])

    p0_ai_linkage(user, admin, products)
    p1_favorite_seckill(user, admin)
    p2_points_refund_gateway(user, admin)

    print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)}/{STEPS}")
        for item in FAILURES:
            print("  -", item)
        return 1
    print(f"ALL PASSED: {STEPS} checks")
    return 0


def p0_ai_linkage(user: Session, admin: Session, products: list[dict]) -> None:
    """P0 商城×AI 双域联动验收：对话式下单 → 支付 → 订单卡 → 评价 → 审核。"""
    print("== P0. 商城×AI 双域联动 ==")
    status, body = user.get("/api/v1/auth/me")
    me = (body.get("data") or {}).get("account") or (body.get("data") or {})
    user_id = me.get("id") or ""
    thread = f"customer:{user_id}"
    # 历史冒烟残留商品可能处于 off 状态但仍带库存，必须同时校验在售状态
    target = next((p for p in products if p.get("delivery_type") == "virtual" and p.get("status") == "on" and (p.get("stock") or 0) > 0), None)
    check("P0 存在可下单虚拟商品", target is not None)
    if not target:
        return
    pid = target["id"]

    # 对话式下单（销售会话 quick-order）+ 幂等重放
    req_id = f"p0-{uuid.uuid4().hex[:8]}"
    status, body = user.post(f"/api/v1/user/sales/threads/{thread}/quick-order", {"product_id": pid, "quantity": 1, "request_id": req_id})
    check("quick-order 200", status == 200, str(body)[:200])
    data = body.get("data") or {}
    order = data.get("order") or {}
    check("订单来源为 sales_chat", order.get("source") == "sales_chat", str(order)[:160])
    message = data.get("message") or {}
    cards = message.get("cards") or []
    check("订单卡回写销售会话", bool(cards) and cards[0].get("kind") == "order" and cards[0].get("order_no") == order.get("order_no"), str(message)[:200])
    status, body = user.post(f"/api/v1/user/sales/threads/{thread}/quick-order", {"product_id": pid, "quantity": 1, "request_id": req_id})
    check("quick-order 幂等重放", status == 200 and (body.get("data") or {}).get("idempotent") is True, str(body)[:200])
    status, body = user.post("/api/v1/user/sales/threads/other:thread/quick-order", {"product_id": pid, "quantity": 1})
    check("quick-order 越权 403/422", status in (403, 422), str(body)[:160])

    # 支付（虚拟商品 → 直接完成）
    order_id = order.get("id") or ""
    status, body = user.post(f"/api/v1/mall/orders/{order_id}/pay", {"method": "mock", "request_id": f"pay-{req_id}"})
    check("P0 订单支付完成", status == 200 and (body.get("data") or {}).get("order", {}).get("status") == "completed", str(body)[:200])

    # 商品评价：创建 → 详情页列表 → 重复 409
    status, body = user.get(f"/api/v1/mall/orders/{order_id}")
    items = (body.get("data") or {}).get("items") or []
    item_id = items[0]["id"] if items else ""
    status, body = user.post(f"/api/v1/mall/orders/{order_id}/reviews", {"order_item_id": item_id, "rating": 5, "content": "冒烟评价：商品很好"})
    check("创建评价 200", status == 200 and (body.get("data") or {}).get("status") in ("visible", "pending"), str(body)[:200])
    review_id = (body.get("data") or {}).get("id") or ""
    status, body = user.post(f"/api/v1/mall/orders/{order_id}/reviews", {"order_item_id": item_id, "rating": 5, "content": "重复评价"})
    check("重复评价 409", status == 409, str(body)[:160])
    status, body = user.get(f"/api/v1/mall/products/{pid}/reviews")
    listing = body.get("data") or {}
    check("评价列表含新评价", status == 200 and listing.get("total") >= 1 and listing.get("summary", {}).get("review_count") >= 1, str(body)[:200])
    status, body = user.post(f"/api/v1/mall/reviews/{review_id}/helpful", {})
    check("评价有用数 +1", status == 200 and (body.get("data") or {}).get("helpful_count") == 1, str(body)[:160])

    # 管理端审核：hide → show（含商家回复）
    status, body = admin.get("/api/v1/admin/mall/reviews?status=pending")
    check("管理端评价列表 200", status == 200 and "items" in (body.get("data") or {}), str(body)[:160])
    status, body = admin.post(f"/api/v1/admin/mall/reviews/{review_id}/moderate", {"action": "hide"})
    check("评价隐藏 200", status == 200 and (body.get("data") or {}).get("status") == "hidden", str(body)[:160])
    status, body = admin.post(f"/api/v1/admin/mall/reviews/{review_id}/moderate", {"action": "show", "reply": "感谢支持"})
    check("评价恢复+回复 200", status == 200 and (body.get("data") or {}).get("reply") == "感谢支持", str(body)[:160])


def p1_favorite_seckill(user: Session, admin: Session) -> None:
    """P1 收藏与秒杀验收：收藏幂等 → 足迹 → 管理端建场次 → 用户秒杀下单 → 活动库存隔离。"""
    print("== P1. 收藏与秒杀 ==")
    # 选一个在售且有规格的虚拟商品（详情验证规格库存，规避脏演示库）
    target = None
    target_skus = []
    status, body = user.get("/api/v1/mall/products?page=1&page_size=50")
    for cand in (body.get("data") or {}).get("items") or []:
        if cand.get("delivery_type") != "virtual" or cand.get("status") != "on" or int(cand.get("stock") or 0) < 3:
            continue
        s2, detail = user.get(f"/api/v1/mall/products/{cand['id']}")
        skus = (detail.get("data") or {}).get("skus") or []
        good = [s for s in skus if int(s.get("stock") or 0) >= 3]
        if good:
            target, target_skus = cand, good
            break
    check("P1 存在可下单虚拟商品", target is not None)
    if not target:
        return
    pid = target["id"]
    sku = target_skus[0]

    # 收藏：幂等 + SPU 计数
    status, body = user.post(f"/api/v1/mall/products/{pid}/favorite", {})
    check("收藏 200", status == 200 and (body.get("data") or {}).get("favorited") is True, str(body)[:160])
    status, body = user.post(f"/api/v1/mall/products/{pid}/favorite", {})
    check("重复收藏幂等", status == 200 and (body.get("data") or {}).get("favorite_count") == 1, str(body)[:160])
    status, body = user.get(f"/api/v1/mall/products/{pid}")
    check("详情含收藏状态", (body.get("data") or {}).get("favorited") is True, str(body)[:160])
    status, body = user.get("/api/v1/mall/browse-history")
    check("足迹含刚浏览商品", status == 200 and any(i.get("id") == pid for i in (body.get("data") or {}).get("items") or []), str(body)[:200])
    status, body = user.get("/api/v1/mall/favorites")
    check("我的收藏含该商品", status == 200 and any(i.get("id") == pid for i in (body.get("data") or {}).get("items") or []), str(body)[:200])
    status, body = user.delete(f"/api/v1/mall/products/{pid}/favorite")
    check("取消收藏 200", status == 200 and (body.get("data") or {}).get("favorited") is False, str(body)[:160])

    # 秒杀：管理端建场次与商品 → 用户端列表 → 秒杀下单（活动库存与日常库存隔离）
    from datetime import UTC, datetime, timedelta
    moment = datetime.now(UTC)
    starts = (moment - timedelta(minutes=5)).isoformat()
    ends = (moment + timedelta(hours=1)).isoformat()
    status, body = admin.post("/api/v1/admin/mall/seckill/sessions", {"title": f"冒烟秒杀 {uuid.uuid4().hex[:6]}", "starts_at": starts, "ends_at": ends})
    check("创建秒杀场次 200", status == 200 and (body.get("data") or {}).get("id"), str(body)[:200])
    session_id = (body.get("data") or {}).get("id") or ""
    status, body = admin.post(f"/api/v1/admin/mall/seckill/sessions/{session_id}/items", {"sku_id": sku["id"], "seckill_price": 0.99, "activity_stock": 2})
    check("加入秒杀商品 200", status == 200 and (body.get("data") or {}).get("id"), str(body)[:200])
    seckill_item_id = (body.get("data") or {}).get("id") or ""
    status, body = admin.post(f"/api/v1/admin/mall/seckill/sessions/{session_id}/items", {"sku_id": sku["id"], "seckill_price": 0.99, "activity_stock": 2})
    check("重复加入同规格 409", status == 409, str(body)[:160])

    status, body = user.get("/api/v1/mall/seckill/sessions")
    sessions = (body.get("data") or {}).get("items") or []
    live = next((s for s in sessions if s.get("id") == session_id and s.get("live")), None)
    check("用户端秒杀列表含进行中场次", live is not None, str(body)[:200])

    sku_stock_before = int(sku.get("stock") or 0)
    req = f"seck-{uuid.uuid4().hex[:8]}"
    status, body = user.post("/api/v1/mall/seckill/orders", {"item_id": seckill_item_id, "quantity": 1, "request_id": req})
    check("秒杀下单 200", status == 200, str(body)[:200])
    order = (body.get("data") or {}).get("order") or {}
    check("秒杀订单来源与场次", order.get("source") == "seckill" and order.get("activity_id") == session_id, str(order)[:160])
    check("秒杀价生效", abs(float(order.get("pay_amount") or 0) - 0.99) < 0.001, str(order)[:160])
    status, body = user.post("/api/v1/mall/seckill/orders", {"item_id": seckill_item_id, "quantity": 1, "request_id": req})
    check("秒杀下单幂等重放", status == 200 and (body.get("data") or {}).get("idempotent") is True, str(body)[:160])
    status, body = user.post("/api/v1/mall/seckill/orders", {"item_id": seckill_item_id, "quantity": 1, "user_coupon_id": "cpn_x"})
    check("秒杀叠加券 422", status == 422, str(body)[:160])
    # 日常 SKU 库存不受秒杀影响
    status, after = user.get(f"/api/v1/mall/products/{pid}")
    after_sku = next((s for s in ((after.get("data") or {}).get("skus") or []) if s.get("id") == sku["id"]), None)
    check("秒杀不动日常库存", after_sku is not None and int(after_sku.get("stock") or 0) == sku_stock_before, str(after.get("data") or {})[:200])
    # 取消回补活动库存
    status, body = user.post(f"/api/v1/mall/orders/{order.get('id')}/cancel", {"reason": "冒烟取消"})
    check("秒杀订单取消 200", status == 200, str(body)[:160])


def p2_points_refund_gateway(user: Session, admin: Session) -> None:
    """P2/P3 验收：积分返/抵/回补、部分退款、微信沙箱回调、物流轨迹、看板增强。"""
    print("== P2/P3. 积分 / 售后 / 网关 / 物流 / 看板 ==")
    import hashlib
    import hmac

    def _sign(payload: dict) -> str:
        raw = "|".join([str(payload.get("method") or ""), str(payload.get("order_no") or ""), str(payload.get("txn_id") or ""), str(payload.get("amount") or "")])
        return hmac.new(b"salebot-gateway-dev-secret", raw.encode(), hashlib.sha256).hexdigest()

    # 管理端配置
    status, body = admin.get("/api/v1/admin/mall/points-config")
    check("积分配置 200", status == 200 and "points_per_yuan" in (body.get("data") or {}), str(body)[:160])
    status, body = admin.put("/api/v1/admin/mall/points-config", {"earn_per_yuan": 1, "points_per_yuan": 100, "max_redeem_percent": 0.2, "enabled": True})
    check("保存积分配置 200", status == 200, str(body)[:160])
    status, body = admin.get("/api/v1/admin/mall/remind-config")
    check("营销自动化开关 200", status == 200, str(body)[:160])

    # 找一个可下单虚拟商品
    target = None
    sku = None
    status, body = user.get("/api/v1/mall/products?q=%E6%A0%87%E5%87%86%E7%89%88&page_size=10")
    for cand in (body.get("data") or {}).get("items") or []:
        if cand.get("delivery_type") == "virtual" and cand.get("status") == "on" and int(cand.get("stock") or 0) >= 5:
            s2, detail = user.get(f"/api/v1/mall/products/{cand['id']}")
            skus = (detail.get("data") or {}).get("skus") or []
            good = [s for s in skus if int(s.get("stock") or 0) >= 5]
            if good:
                target, sku = cand, good[0]
                break
    check("P2 存在可下单虚拟商品", target is not None)
    if not target:
        return
    sku_id = sku["id"]

    # 积分：支付返积分 → 抵现下单 → 取消回补
    req1 = f"p2-{uuid.uuid4().hex[:8]}"
    status, body = user.post("/api/v1/mall/orders", {"items": [{"sku_id": sku_id, "quantity": 1}], "request_id": req1})
    order1 = (body.get("data") or {}).get("order") or {}
    status, body = user.post(f"/api/v1/mall/orders/{order1.get('id')}/pay", {"method": "mock", "request_id": f"pay-{req1}"})
    check("P2 支付完成", status == 200 and (body.get("data") or {}).get("order", {}).get("status") == "completed", str(body)[:160])
    status, body = user.get("/api/v1/mall/points")
    balance = int((body.get("data") or {}).get("balance") or 0)
    check("支付返积分", status == 200 and balance > 0, str(body)[:160])
    use = min(balance, 100)
    expected_discount = round(use / 100, 2)
    status, body = user.post("/api/v1/mall/checkout/preview", {"items": [{"sku_id": sku_id, "quantity": 1}], "points_to_use": use})
    preview = body.get("data") or {}
    check("积分抵现实付减少", status == 200 and abs(preview.get("points_discount", 0) - expected_discount) < 0.011, str(body)[:200])
    expected_pay = float(preview.get("pay_amount") or 0)
    req2 = f"p2-{uuid.uuid4().hex[:8]}"
    status, body = user.post("/api/v1/mall/orders", {"items": [{"sku_id": sku_id, "quantity": 1}], "request_id": req2, "points_to_use": use})
    order2 = (body.get("data") or {}).get("order") or {}
    check("积分下单实付与预览一致", status == 200 and abs(float(order2.get("pay_amount") or 0) - expected_pay) < 0.011, str(body)[:200])
    status, body = user.post(f"/api/v1/mall/orders/{order2.get('id')}/cancel", {})
    check("取消回补积分", status == 200)
    status, body = user.get("/api/v1/mall/points")
    check("积分回补到账", int((body.get("data") or {}).get("balance") or 0) == balance, str(body)[:160])

    # 部分退款：申请 → 超金额拒绝 → 审核通过 → 订单主状态不回退
    status, body = user.get(f"/api/v1/mall/orders/{order1.get('id')}")
    items = (body.get("data") or {}).get("items") or []
    item_id = items[0]["id"] if items else ""
    subtotal = float(items[0].get("subtotal") or 0) if items else 0.0
    status, body = user.post(f"/api/v1/mall/orders/{order1.get('id')}/refund-requests", {"order_item_id": item_id, "type": "refund_only", "amount": subtotal + 100, "reason": "超额"})
    check("超额退款 409", status == 409, str(body)[:160])
    status, body = user.post(f"/api/v1/mall/orders/{order1.get('id')}/refund-requests", {"order_item_id": item_id, "type": "refund_only", "amount": round(subtotal / 2, 2), "reason": "少件"})
    check("售后申请 200", status == 200 and (body.get("data") or {}).get("status") == "applied", str(body)[:160])
    rid = (body.get("data") or {}).get("id") or ""
    status, body = admin.post(f"/api/v1/admin/mall/refund-requests/{rid}/review", {"action": "approve"})
    check("售后审核直接退款", status == 200 and (body.get("data") or {}).get("status") == "refunded", str(body)[:160])
    status, body = user.get(f"/api/v1/mall/orders/{order1.get('id')}")
    order1_after = body.get("data") or {}
    check("订单主状态不回退", order1_after.get("status") == "completed", str(order1_after)[:160])
    check("订单累计退款金额", abs(float(order1_after.get("refunded_amount") or 0) - round(subtotal / 2, 2)) < 0.011, str(order1_after)[:160])

    # 微信沙箱：下单 → pending → 验签回调 → completed；坏签名 403
    req3 = f"p2-{uuid.uuid4().hex[:8]}"
    status, body = user.post("/api/v1/mall/orders", {"items": [{"sku_id": sku_id, "quantity": 1}], "request_id": req3})
    order3 = (body.get("data") or {}).get("order") or {}
    status, body = user.post(f"/api/v1/mall/orders/{order3.get('id')}/pay", {"method": "wechat", "request_id": f"pay-{req3}"})
    check("微信下单 pending", status == 200 and (body.get("data") or {}).get("pending") is True, str(body)[:160])
    bad = {"method": "wechat", "order_no": order3.get("order_no"), "txn_id": "wx_bad", "amount": str(order3.get("pay_amount")), "sign": "bad"}
    status, body, _cookies = raw_call("POST", "/api/v1/mall/payments/callback", bad)
    check("坏签名回调 403", status == 403, str(body)[:160])
    good = {"method": "wechat", "order_no": order3.get("order_no"), "txn_id": "wx_ok", "amount": str(order3.get("pay_amount"))}
    good["sign"] = _sign(good)
    status, body, _cookies = raw_call("POST", "/api/v1/mall/payments/callback", good)
    check("验签回调结算", status == 200 and (body.get("data") or {}).get("order", {}).get("status") == "completed", str(body)[:200])

    # 物流：实物商品发货后轨迹可查
    status, body = user.post(
        "/api/v1/mall/addresses",
        {
            "receiver_name": "冒烟物流收货人",
            "receiver_phone": "13800000000",
            "region": "广东省深圳市南山区",
            "detail": "科技园 3 号",
            "is_default": False,
        },
    )
    address_id = (body.get("data") or {}).get("id") or ""
    check("P2 存在收货地址", status == 200 and bool(address_id), str(body)[:200])
    if address_id:
        status, body = user.get("/api/v1/mall/products?q=%E9%94%AE%E7%9B%98&page_size=5")
        phys = next((p for p in (body.get("data") or {}).get("items") or [] if p.get("delivery_type") == "physical" and p.get("status") == "on" and int(p.get("stock") or 0) > 0), None)
        if phys:
            s2, pdetail = user.get(f"/api/v1/mall/products/{phys['id']}")
            pskus = (pdetail.get("data") or {}).get("skus") or []
            psku = next((s for s in pskus if int(s.get("stock") or 0) > 0), None)
            if psku:
                req4 = f"p2-{uuid.uuid4().hex[:8]}"
                status, body = user.post("/api/v1/mall/orders", {"items": [{"sku_id": psku["id"], "quantity": 1}], "request_id": req4, "address_id": address_id})
                porder = (body.get("data") or {}).get("order") or {}
                user.post(f"/api/v1/mall/orders/{porder.get('id')}/pay", {"method": "mock", "request_id": f"pay-{req4}"})
                admin.post(f"/api/v1/admin/mall/orders/{porder.get('id')}/ship", {"logistics_no": "SF9988776655"})
                status, body = user.get(f"/api/v1/mall/orders/{porder.get('id')}/logistics")
                logi = body.get("data") or {}
                check("物流轨迹 200", status == 200 and len(logi.get("trail") or []) > 0, str(body)[:200])
                check("物流公司识别", logi.get("company") == "SF", str(logi.get("company")))
        user.delete(f"/api/v1/mall/addresses/{address_id}")

    # 看板增强
    status, body = admin.get("/api/v1/admin/mall/stats")
    stats = body.get("data") or {}
    check("看板含漏斗", status == 200 and "funnel" in stats and "paid" in (stats.get("funnel") or {}), str(body)[:160])
    check("看板含复购率与退款原因", "repeat_rate" in stats and "refund_reasons" in stats, str(body)[:160])


if __name__ == "__main__":
    sys.exit(main())
