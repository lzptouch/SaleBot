"""阶段 6 对象存储与 CDN：local/aliyun_oss/tencent_cos/qiniu 适配。

未配置对象存储或必备凭据时使用本地存储（仅当 provider=local/未配置），
显式选择云存储但缺少凭据时返回 MALL_STORAGE_NOT_CONFIGURED，不静默回退也不伪成功。
本地文件继续走签名 URL；开启 CDN 后对象存储返回 CDN 前缀地址。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.modules.mall import settings as mall_settings
from app.shared.db import utcnow
from app.shared.errors import DomainError
from app.shared.uploads import UPLOAD_DIR, sign_upload_url


async def _cfg() -> dict[str, Any]:
    return (await mall_settings.get_group_settings("storage"))["values"]


def _require(cfg: dict[str, Any], keys: tuple[str, ...]) -> None:
    missing = [k for k in keys if not str(cfg.get(k) or "").strip()]
    if missing:
        raise DomainError("MALL_STORAGE_NOT_CONFIGURED", f"对象存储配置不完整：缺少 {', '.join(missing)}", 503)


def _public_url(cfg: dict[str, Any], key: str, default_base: str) -> str:
    domain = str(cfg.get("storage.cdn_domain") or "").strip().rstrip("/")
    if domain:
        if not domain.startswith("http://") and not domain.startswith("https://"):
            domain = "https://" + domain
        return f"{domain}/{key}"
    return f"{default_base.rstrip('/')}/{key}"


def _object_key(cfg: dict[str, Any], filename: str, prefix: str = "") -> str:
    suffix = Path(filename or "file.bin").suffix.lower()[:16]
    top = (prefix or str(cfg.get("storage.path_prefix") or "mall")).strip("/") or "mall"
    return f"{top}/{utcnow().strftime('%Y%m')}/{uuid.uuid4().hex}{suffix}"


async def _put_aliyun(cfg: dict[str, Any], key: str, data: bytes, mime: str) -> dict[str, Any]:
    import httpx

    _require(cfg, ("storage.bucket", "storage.region", "storage.access_key_id", "storage.access_key_secret"))
    bucket, region = cfg["storage.bucket"], cfg["storage.region"]
    endpoint = str(cfg.get("storage.endpoint") or "").rstrip("/") or f"https://{bucket}.{region}.aliyuncs.com"
    host = urlparse(endpoint).hostname or f"{bucket}.{region}.aliyuncs.com"
    date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    content_md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
    string_to_sign = f"PUT\n\n{mime}\n{date}\n/{bucket}/{key}"
    signature = base64.b64encode(hmac.new(str(cfg["storage.access_key_secret"]).encode(), string_to_sign.encode(), hashlib.sha1).digest()).decode()
    headers = {"Date": date, "Content-Type": mime, "Content-MD5": content_md5, "Authorization": f"OSS {cfg['storage.access_key_id']}:{signature}", "Host": host}
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.put(f"{endpoint}/{key}", content=data, headers=headers)
    if resp.status_code // 100 != 2:
        raise DomainError("MALL_STORAGE_UPLOAD_FAILED", f"OSS 上传失败 HTTP {resp.status_code}: {resp.text[:120]}", 502)
    return {"url": _public_url(cfg, key, endpoint), "provider": "aliyun_oss"}


async def _put_cos(cfg: dict[str, Any], key: str, data: bytes, mime: str) -> dict[str, Any]:
    import httpx

    _require(cfg, ("storage.bucket", "storage.region", "storage.access_key_id", "storage.access_key_secret"))
    bucket, region = cfg["storage.bucket"], cfg["storage.region"]
    endpoint = str(cfg.get("storage.endpoint") or "").rstrip("/")
    if not endpoint:
        host = f"{bucket}.cos.{region}.myqcloud.com"
        endpoint = f"https://{host}"
    else:
        host = urlparse(endpoint).hostname or f"{bucket}.cos.{region}.myqcloud.com"
    start = int(time.time()) - 60
    end = start + 3600
    key_time = f"{start};{end}"
    sign_key = hmac.new(str(cfg["storage.access_key_secret"]).encode(), key_time.encode(), hashlib.sha1).hexdigest()
    http_string = f"put\n/{key}\n\nhost={host}\n"
    string_to_sign = f"sha1\n{key_time}\n{hashlib.sha1(http_string.encode()).hexdigest()}\n"
    signature = hmac.new(sign_key.encode(), string_to_sign.encode(), hashlib.sha1).hexdigest()
    authorization = (
        f"q-sign-algorithm=sha1&q-ak={cfg['storage.access_key_id']}&q-sign-time={key_time}&q-key-time={key_time}"
        f"&q-header-list=host&q-url-param-list=&q-signature={signature}"
    )
    headers = {"Host": host, "Content-Type": mime, "Authorization": authorization}
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.put(f"{endpoint}/{key}", content=data, headers=headers)
    if resp.status_code // 100 != 2:
        raise DomainError("MALL_STORAGE_UPLOAD_FAILED", f"COS 上传失败 HTTP {resp.status_code}: {resp.text[:120]}", 502)
    return {"url": _public_url(cfg, key, endpoint), "provider": "tencent_cos"}


async def _put_qiniu(cfg: dict[str, Any], key: str, data: bytes, mime: str) -> dict[str, Any]:
    import httpx

    _require(cfg, ("storage.bucket", "storage.access_key_id", "storage.access_key_secret", "storage.cdn_domain"))
    policy = json.dumps({"scope": f"{cfg['storage.bucket']}:{key}", "deadline": int(time.time()) + 3600}).encode()
    encoded_policy = base64.urlsafe_b64encode(policy).decode()
    encoded_sign = base64.urlsafe_b64encode(hmac.new(str(cfg["storage.access_key_secret"]).encode(), encoded_policy.encode(), hashlib.sha1).digest()).decode()
    token = f"{cfg['storage.access_key_id']}:{encoded_sign}:{encoded_policy}"
    endpoint = str(cfg.get("storage.endpoint") or "https://upload.qiniup.com")
    files = {"file": (Path(key).name, data, mime)}
    form = {"key": key, "token": token}
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(endpoint, data=form, files=files)
    if resp.status_code // 100 != 2 or not resp.json().get("key"):
        raise DomainError("MALL_STORAGE_UPLOAD_FAILED", f"七牛上传失败 HTTP {resp.status_code}: {resp.text[:120]}", 502)
    return {"url": _public_url(cfg, key, str(cfg.get("storage.endpoint") or "")), "provider": "qiniu"}


async def save(data: bytes, *, filename: str, mime: str, prefix: str = "") -> dict[str, Any]:
    """按配置保存对象并返回 file_path/url/provider；本地路径仍是 UPLOAD_DIR 下相对路径。"""
    cfg = await _cfg()
    provider = str(cfg.get("storage.provider") or "local")
    limit_mb = int(cfg.get("storage.max_upload_mb") or 20)
    if len(data) > limit_mb * 1024 * 1024:
        raise DomainError("VALIDATION_ERROR", f"文件不能超过 {limit_mb}MB", 413)
    key = _object_key(cfg, filename, prefix)
    if provider == "local":
        target = (UPLOAD_DIR / key).resolve()
        if not target.is_relative_to(UPLOAD_DIR.resolve()):
            raise DomainError("VALIDATION_ERROR", "非法文件路径", 422)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        base = str(cfg.get("storage.public_base_url") or "").strip() or None
        return {"provider": "local", "file_path": key, "url": sign_upload_url(key, base_url=base)}
    if provider == "aliyun_oss":
        result = await _put_aliyun(cfg, key, data, mime)
    elif provider == "tencent_cos":
        result = await _put_cos(cfg, key, data, mime)
    elif provider == "qiniu":
        result = await _put_qiniu(cfg, key, data, mime)
    else:
        raise DomainError("MALL_STORAGE_NOT_CONFIGURED", f"不支持的存储服务商 {provider}", 503)
    return {"provider": provider, "file_path": key, "url": result["url"]}


async def delete(file_path: str, *, provider: str = "local") -> bool:
    """删除物理文件：本地删除磁盘；对象存储按服务商调用删除接口（失败返回 False）。"""
    if not file_path:
        return False
    if provider in {"", "local"}:
        target = (UPLOAD_DIR / file_path).resolve()
        if target.is_relative_to(UPLOAD_DIR.resolve()) and target.is_file():
            target.unlink()
            return True
        return False
    cfg = await _cfg()
    try:
        import httpx

        if provider == "aliyun_oss":
            _require(cfg, ("storage.bucket", "storage.region", "storage.access_key_id", "storage.access_key_secret"))
            bucket, region = cfg["storage.bucket"], cfg["storage.region"]
            endpoint = str(cfg.get("storage.endpoint") or "").rstrip("/") or f"https://{bucket}.{region}.aliyuncs.com"
            date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
            string_to_sign = f"DELETE\n\n\n{date}\n/{bucket}/{file_path}"
            signature = base64.b64encode(hmac.new(str(cfg["storage.access_key_secret"]).encode(), string_to_sign.encode(), hashlib.sha1).digest()).decode()
            headers = {"Date": date, "Authorization": f"OSS {cfg['storage.access_key_id']}:{signature}"}
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.delete(f"{endpoint}/{file_path}", headers=headers)
            return resp.status_code // 100 == 2 or resp.status_code == 404
        if provider == "tencent_cos":
            _require(cfg, ("storage.bucket", "storage.region", "storage.access_key_id", "storage.access_key_secret"))
            bucket, region = cfg["storage.bucket"], cfg["storage.region"]
            endpoint = str(cfg.get("storage.endpoint") or "").rstrip("/")
            host = urlparse(endpoint).hostname if endpoint else f"{bucket}.cos.{region}.myqcloud.com"
            endpoint = endpoint or f"https://{host}"
            start, end = int(time.time()) - 60, int(time.time()) + 3600
            key_time = f"{start};{end}"
            sign_key = hmac.new(str(cfg["storage.access_key_secret"]).encode(), key_time.encode(), hashlib.sha1).hexdigest()
            http_string = f"delete\n/{file_path}\n\nhost={host}\n"
            string_to_sign = f"sha1\n{key_time}\n{hashlib.sha1(http_string.encode()).hexdigest()}\n"
            signature = hmac.new(sign_key.encode(), string_to_sign.encode(), hashlib.sha1).hexdigest()
            authorization = (
                f"q-sign-algorithm=sha1&q-ak={cfg['storage.access_key_id']}&q-sign-time={key_time}&q-key-time={key_time}"
                f"&q-header-list=host&q-url-param-list=&q-signature={signature}"
            )
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.delete(f"{endpoint}/{file_path}", headers={"Host": host, "Authorization": authorization})
            return resp.status_code // 100 == 2 or resp.status_code == 404
    except Exception:  # noqa: BLE001
        return False
    return False


async def config_public() -> dict[str, Any]:
    """管理端展示用配置（敏感值已打码）。"""
    return await mall_settings.get_group_settings("storage")


__all__ = ["config_public", "delete", "save"]
