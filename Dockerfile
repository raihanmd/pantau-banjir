# syntax=docker/dockerfile:1

# ---- dependensi bot (rasterio + GDAL wheel) ----
FROM python:3.12-slim AS botdeps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
 && rm -rf /var/lib/apt/lists/*
COPY bot/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# ---- image akhir: nginx + bot dalam satu container ----
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/srv/pantau/assets \
    REFRESH_ENABLED=1 \
    REFRESH_INTERVAL_HOURS=6 \
    WINDOW_DAYS=14 \
    AI_ENABLED=1 \
    AI_LISTEN_PORT=8081

RUN apt-get update && apt-get install -y --no-install-recommends nginx libexpat1 curl \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default

COPY --from=botdeps /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /srv/pantau/index.html
COPY assets /srv/pantau/assets
# Salinan bawaan untuk menambal DATA_DIR jika diarahkan ke folder kosong.
COPY assets /app/seed/assets
COPY bot /app/bot
COPY ai /app/ai

RUN chmod +x /app/bot/entrypoint.sh && chmod -R a+rX /srv/pantau /app/seed

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD curl -fsS -o /dev/null http://127.0.0.1/ || exit 1

CMD ["/app/bot/entrypoint.sh"]