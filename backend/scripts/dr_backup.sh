#!/usr/bin/env bash
# SaleBot 三库备份（MySQL + MongoDB + Redis），优先 docker exec，失败即退出非零。
set -euo pipefail

BACKUP_DIR="${1:-./backups/$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$BACKUP_DIR"

MYSQL_CONTAINER="${MYSQL_CONTAINER:-salebot-mysql}"
REDIS_CONTAINER="${REDIS_CONTAINER:-salebot-redis}"
MONGO_CONTAINER="${MONGO_CONTAINER:-salebot-mongo}"
MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-salebot_root}"

echo "[dr_backup] -> $BACKUP_DIR"

docker exec "$MYSQL_CONTAINER" mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --skip-lock-tables salebot | gzip > "$BACKUP_DIR/mysql_salebot.sql.gz"
docker exec "$MONGO_CONTAINER" mongodump --db salebot --archive --gzip > "$BACKUP_DIR/mongo_salebot.archive.gz"
docker exec "$REDIS_CONTAINER" redis-cli --rdb /tmp/dump.rdb >/dev/null
docker cp "$REDIS_CONTAINER:/tmp/dump.rdb" "$BACKUP_DIR/redis_dump.rdb" >/dev/null

for f in mysql_salebot.sql.gz mongo_salebot.archive.gz redis_dump.rdb; do
  if [ ! -s "$BACKUP_DIR/$f" ]; then
    echo "empty artifact: $f" >&2
    exit 1
  fi
done

python3 - "$BACKUP_DIR" <<'PY'
import hashlib, json, sys
from pathlib import Path
folder = Path(sys.argv[1])
artifacts = []
for name in ("mysql_salebot.sql.gz", "mongo_salebot.archive.gz", "redis_dump.rdb"):
    p = folder / name
    artifacts.append({"file": name, "status": "ok", "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
(folder / "manifest.json").write_text(json.dumps({"db": "salebot", "artifacts": artifacts}, indent=2), encoding="utf-8")
PY

echo "[dr_backup] done"
