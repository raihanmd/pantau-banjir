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
# AI_ENABLED=0 mematikan pemanggilan model, bukan endpoint: jawaban tetap
# disusun dari data (mode lokal). Proses dijaga supaya mati tidak senyap.
AI_ON="$(printf '%s' "${AI_ENABLED:-1}" | tr 'A-Z' 'a-z')"
case "$AI_ON" in 0|false|off|no)
  echo "[entrypoint] asisten mode lokal (AI_ENABLED=$AI_ENABLED): model tidak dipanggil"
  ;;
*)
  if [ -n "${AI_BASE_URL:-}" ] && [ -n "${AI_API_KEY:-}" ] && [ -n "${AI_MODEL:-}" ]; then
    echo "[entrypoint] asisten AI aktif: model ${AI_MODEL}"
  else
    echo "[entrypoint] asisten tanpa model (mode lokal): isi AI_BASE_URL, AI_API_KEY, AI_MODEL untuk mengaktifkan"
  fi
  ;;
esac
(
  while true; do
    python /app/ai/proxy.py || true
    echo "[entrypoint] proxy asisten berhenti, mencoba lagi 2 detik"
    sleep 2
  done
) &

exec nginx -g "daemon off;"