#!/bin/sh
# nginx dan bot data hidup di container yang sama.
# Bot menulis ke DATA_DIR (default /srv/pantau/assets) di filesystem container.
set -e

mkdir -p "$DATA_DIR"

if [ "${REFRESH_ENABLED:-1}" = "1" ]; then
  echo "[entrypoint] bot data aktif: interval ${REFRESH_INTERVAL_HOURS:-6} jam, jendela ${WINDOW_DAYS:-14} hari"
  python /app/bot/refresh.py &
else
  echo "[entrypoint] bot data dimatikan (REFRESH_ENABLED=0)"
fi

exec nginx -g "daemon off;"