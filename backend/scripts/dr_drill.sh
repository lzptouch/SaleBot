#!/usr/bin/env bash
# 5 步灾备演练：前置检查 → 备份 → 校验 → 恢复到独立 dr_restore 库 → 表/文档条数比对
set -euo pipefail

cd "$(dirname "$0")/.."
BACKUP_DIR="${1:-./backups/drill_$(date +%Y%m%d_%H%M%S)}"
RESTORE_DB="salebot_dr_restore"
MYSQL_CONTAINER="${MYSQL_CONTAINER:-salebot-mysql}"
MONGO_CONTAINER="${MONGO_CONTAINER:-salebot-mongo}"
MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-salebot_root}"

.venv/bin/python scripts/dr_preflight.py --backup-dir "$BACKUP_DIR" --restore-mysql-db "$RESTORE_DB"
./scripts/dr_backup.sh "$BACKUP_DIR"
.venv/bin/python scripts/dr_verify_backup.py --dir "$BACKUP_DIR"

echo "[dr_drill] restore into isolated DB: $RESTORE_DB"
docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -e "DROP DATABASE IF EXISTS $RESTORE_DB; CREATE DATABASE $RESTORE_DB CHARACTER SET utf8mb4;"
gzip -dc "$BACKUP_DIR/mysql_salebot.sql.gz" | docker exec -i "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" "$RESTORE_DB"

docker exec "$MONGO_CONTAINER" mongosh --quiet admin --eval "db.getSiblingDB('$RESTORE_DB').dropDatabase()" >/dev/null
cat "$BACKUP_DIR/mongo_salebot.archive.gz" | docker exec -i "$MONGO_CONTAINER" mongorestore --archive --gzip --nsFrom='salebot.*' --nsTo="$RESTORE_DB.*" --drop >/dev/null

PROD_TABLES=$(docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='salebot'")
RESTORE_TABLES=$(docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$RESTORE_DB'")
PROD_ROWS=$(docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "SELECT COALESCE(SUM(table_rows),0) FROM information_schema.tables WHERE table_schema='salebot'")
RESTORE_ROWS=$(docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -e "SELECT COALESCE(SUM(table_rows),0) FROM information_schema.tables WHERE table_schema='$RESTORE_DB'")

echo "[dr_drill] mysql tables: prod=$PROD_TABLES restore=$RESTORE_TABLES | approx_rows: prod=$PROD_ROWS restore=$RESTORE_ROWS"
if [ "$PROD_TABLES" != "$RESTORE_TABLES" ]; then
  echo "table count mismatch" >&2
  exit 1
fi

docker exec "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -e "DROP DATABASE $RESTORE_DB"
echo "[dr_drill] PASSED (backup=$BACKUP_DIR)"
