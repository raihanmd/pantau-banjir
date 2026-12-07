#!/bin/sh
# nginx, bot data, dan proxy asisten AI hidup di container yang sama.
# Bot menulis ke DATA_DIR (default /srv/pantau/assets) di filesystem container.
set -e

mkdir -p "$DATA_DIR"

# Data bawaan dianggap ada hanya kalau berkas-berkas kunci lengkap.
# Salinan yang terputus (mis. container mati saat menyalin) akan dilengkapi.
lengkap=1
for f in provinsi.json index-kec.json meta.json laporan.json berita.json kec-jawa-tengah.json; do
  [ -f "$DATA_DIR/$f" ] || lengkap=0
done

if [ "$lengkap" = "0" ]; then
  echo "[entrypoint] data bawaan belum lengkap di $DATA_DIR, menyalin ulang dari image"
  tmp="$DATA_DIR/.seed-tmp.$$"
  rm -rf "$tmp"
  mkdir -p "$tmp"
  cp -a /app/seed/assets/. "$tmp"/
  for f in "$tmp"/*; do
    [ -e "$f" ] || continue
    mv -f "$f" "$DATA_DIR"/ 2>/dev/null || cp -a "$f" "$DATA_DIR"/
  done
  rm -rf "$tmp"
fi

if [ "${REFRESH_ENABLED:-1}" = "1" ]; then
  echo "[entrypoint] bot data aktif: interval ${REFRESH_INTERVAL_HOURS:-6} jam, jendela ${WINDOW_DAYS:-14} hari"
  python /app/bot/refresh.py &
else
  echo "[entrypoint] bot data dimatikan (REFRESH_ENABLED=0)"
fi

# Proxy asisten AI. Hanya mendengar di 127.0.0.1; nginx yang meneruskan /api.
# API key tetap di process ini dan tidak pernah dikirim ke browser.
if [ "${AI_ENABLED:-1}" = "1" ]; then
  if [ -n "${AI_BASE_URL:-}" ] && [ -n "${AI_API_KEY:-}" ] && [ -n "${AI_MODEL:-}" ]; then
    echo "[entrypoint] asisten AI aktif: model ${AI_MODEL}"
  else
    echo "[entrypoint] asisten AI tanpa model (mode lokal): isi AI_BASE_URL, AI_API_KEY, AI_MODEL untuk mengaktifkan"
  fi
  python /app/ai/proxy.py &
else
  echo "[entrypoint] proxy asisten dimatikan (AI_ENABLED=0)"
fi

exec nginx -g "daemon off;"