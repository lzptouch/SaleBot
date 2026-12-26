"""图像域两端对账与日志清理（替代源系统 `scripts/maintain_two_ends.py`）。

对账口径：MySQL `image_analysis` 为唯一事实源；Redis `sb:image:analysis:*` 中
在 MySQL 已不存在对应行的缓存键为孤儿缓存，予以清理（不反向删除 MySQL）。

用法：
  cd backend && .venv/bin/python -m scripts.image_maintenance --days 30
  cd backend && .venv/bin/python -m scripts.image_maintenance --days 30 --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import timedelta

from sqlalchemy import select

from app.modules.vision.models import ImageAnalysis
from app.modules.vision.pipeline import repository
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.redis_client import redis_client


async def reconcile(apply: bool) -> dict[str, int]:
    async with SessionLocal() as db:
        valid_ids = set((await db.execute(select(ImageAnalysis.image_id))).scalars().all())
    prefix = settings.image.cache_key_prefix
    orphan: list[str] = []
    checked = 0
    async for key in redis_client.scan_iter(match=f"{prefix}*", count=200):
        checked += 1
        image_id = key.removeprefix(prefix)
        if image_id not in valid_ids:
            orphan.append(image_id)
    if apply:
        # 精确删除孤儿键，保留有效缓存
        for key in orphan:
            await redis_client.delete(f"{prefix}{key}")
    return {"checked": checked, "orphan_cache": len(orphan), "mysql_rows": len(valid_ids)}


async def main() -> int:
    parser = argparse.ArgumentParser(description="图像域两端对账与日志保留清理")
    parser.add_argument("--days", type=int, default=settings.image.log_retention_days)
    parser.add_argument("--apply", action="store_true", help="实际执行删除（默认仅预览）")
    args = parser.parse_args()
    report = await reconcile(args.apply)
    before = utcnow() - timedelta(days=max(1, args.days))
    if args.apply:
        report.update(await repository.purge_old_logs(before))
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "retention_days": args.days, **report}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
