"""数据归属分类门禁：核对文档清单与 ORM/Mongo/本地存储约定是否一致。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
MANIFEST = ROOT / "docs" / "data" / "data-classification.yaml"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
ALLOWED_CLASSES = {"user_private", "ops_restricted", "system_public", "system_secret"}
REQUIRED_LOCAL_KEYS = {
    "cookie:salebot_sid_user",
    "cookie:salebot_csrf_user",
    "indexeddb:salebot-draft/drafts",
    "sessionstorage:mall:buy-now",
    "securestore:salebot.mobile.session",
    "securestore:salebot.mobile.device_id",
    "securestore:salebot.mobile.privacy_consent",
}


def _load_manifest() -> dict[str, Any]:
    if not MANIFEST.exists():
        raise FileNotFoundError(f"缺少数据分类清单: {MANIFEST}")
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("数据分类清单根节点必须是对象")
    return data


def _all_table_names() -> set[str]:
    # 导入应用注册口径，避免漏掉只在某个路由/模型模块注册的表。
    import app.main  # noqa: F401
    from app.shared.db import Base

    return set(Base.metadata.tables)


def validate() -> list[str]:
    errors: list[str] = []
    data = _load_manifest()
    classes = data.get("classes") or {}
    if not isinstance(classes, dict):
        return ["classes 必须是映射"]
    unknown = set(classes) - ALLOWED_CLASSES
    if unknown:
        errors.append(f"未知分类: {sorted(unknown)}")
    seen_mysql: dict[str, str] = {}
    seen_mongo: dict[str, str] = {}
    for name in ALLOWED_CLASSES:
        group = classes.get(name) or {}
        for table in group.get("mysql") or []:
            if table in seen_mysql:
                errors.append(f"MySQL 表归属重复: {table} ({seen_mysql[table]}, {name})")
            seen_mysql[table] = name
        for collection in group.get("mongo") or []:
            if collection in seen_mongo:
                errors.append(f"Mongo 集归属重复: {collection} ({seen_mongo[collection]}, {name})")
            seen_mongo[collection] = name

    actual_tables = _all_table_names()
    missing = sorted(actual_tables - set(seen_mysql))
    extra = sorted(set(seen_mysql) - actual_tables)
    if missing:
        errors.append(f"未登记的 MySQL 表: {missing}")
    if extra:
        errors.append(f"清单中不存在的 MySQL 表: {extra}")

    from app.platform.privacy.registry import MONGO_COLLECTIONS

    missing_mongo = sorted(MONGO_COLLECTIONS - set(seen_mongo))
    extra_mongo = sorted(set(seen_mongo) - MONGO_COLLECTIONS)
    if missing_mongo:
        errors.append(f"未登记的 Mongo 集合: {missing_mongo}")
    if extra_mongo:
        errors.append(f"清单中不存在的 Mongo 集合: {extra_mongo}")

    local = data.get("local_storage") or {}
    local_keys = {
        item.get("key")
        for client in local.values()
        if isinstance(client, list)
        for item in client
        if isinstance(item, dict) and item.get("key")
    }
    missing_local = sorted(REQUIRED_LOCAL_KEYS - local_keys)
    if missing_local:
        errors.append(f"未登记的本地存储键: {missing_local}")
    return errors


def main() -> int:
    try:
        errors = validate()
    except Exception as exc:  # noqa: BLE001 - 门禁需要输出可读错误
        print(f"check_data_classification: ERROR {exc}")
        return 1
    if errors:
        print(f"check_data_classification: {len(errors)} 个错误")
        for error in errors:
            print(f"  - {error}")
        return 1
    data = _load_manifest()
    tables = sum(len((group or {}).get("mysql") or []) for group in data["classes"].values())
    mongo = sum(len((group or {}).get("mongo") or []) for group in data["classes"].values())
    print(f"check_data_classification: OK（MySQL {tables} 表，Mongo {mongo} 集合，本地键 {len(REQUIRED_LOCAL_KEYS)} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
