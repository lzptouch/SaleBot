"""校验灾备产物完整性与 sha256（借鉴 SaleHelper dr_verify_backup.py）。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="校验备份产物")
    parser.add_argument("--dir", required=True)
    args = parser.parse_args()
    folder = Path(args.dir)
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        print("missing manifest.json")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    for item in manifest.get("artifacts", []):
        p = folder / item["file"]
        if item.get("status") == "ok":
            if not p.is_file() or p.stat().st_size == 0:
                errors.append(f"产物缺失或为空: {item['file']}")
            elif item.get("sha256"):
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                if digest != item["sha256"]:
                    errors.append(f"sha256 不一致: {item['file']}")
    for err in errors:
        print("ERROR:", err)
    if errors:
        return 1
    print(f"verify OK: {len(manifest.get('artifacts', []))} artifacts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
