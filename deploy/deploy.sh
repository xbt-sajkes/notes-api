#!/usr/bin/env bash
# Оновлення API на сервері: забрати новий код з git і перезапустити службу.
# Запускати на сервері: ~/notes-api/deploy/deploy.sh
set -euo pipefail

cd "$(dirname "$0")/.."
git pull --ff-only
sudo cp frontend/index.html /var/www/html/index.html
sudo systemctl restart notes-api
sleep 1
curl -s http://127.0.0.1:8000/version
echo
