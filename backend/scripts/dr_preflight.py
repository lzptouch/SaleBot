"""灾备演练前置防呆（借鉴 SaleHelper dr_preflight.py）：防止演练覆盖生产库。"""

from __future__ import annotations

import argparse
import shutil
import socket
import sys
from pathlib import Path


def tcp_ok(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="灾备演练前置检查")
    parser.add_argument("--backup-dir", required=True)
    parser.add_argument("--restore-mysql-db", default="salebot_dr_restore")
    parser.add_argument("--prod-mysql-db", default="salebot")
    parser.add_argument("--min-free-gb", type=float, default=1.0)
    args = parser.parse_args()

    blockers: list[str] = []
    if args.restore_mysql_db == args.prod_mysql_db or "dr_restore" not in args.restore_mysql_db:
        blockers.append(f"恢复库名 {args.restore_mysql_db} 必须包含 dr_restore 且不同于生产库")
    for name, host, port in (("MySQL", "127.0.0.1", 13307), ("Redis", "127.0.0.1", 16380), ("MongoDB", "127.0.0.1", 17018)):
        if not tcp_ok(host, port):
            blockers.append(f"{name} ({host}:{port}) 不可达")
    path = Path(args.backup_dir)
    path.mkdir(parents=True, exist_ok=True)
    free_gb = shutil.disk_usage(path).free / (1024 ** 3)
    if free_gb < args.min_free_gb:
        blockers.append(f"磁盘剩余 {free_gb:.2f}GB < {args.min_free_gb}GB")

    for b in blockers:
        print("BLOCKER:", b)
    if blockers:
        return 1
    print(f"preflight OK (free={free_gb:.1f}GB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
