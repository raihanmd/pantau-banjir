# syntax=docker/dockerfile:1
FROM nginx:1.27-alpine

# Konfigurasi server statis (port 80, gzip, cache aset, fallback ke index.html)
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Aplikasi statis: halaman utama + seluruh aset data peta
COPY index.html /usr/share/nginx/html/index.html
COPY assets /usr/share/nginx/html/assets

# Berkas sumber bisa memiliki mode 660 (tidak terbaca user nginx) -> 403 pada aset.
# Pastikan worker nginx dapat membaca seluruh berkas statis.
RUN chmod -R a+rX /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
