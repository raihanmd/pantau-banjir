# Pantau Genangan Pulau Jawa

Situs statis peta pantau genangan se-Pulau Jawa: poligon provinsi, kecamatan,
klaster genangan satelit, batas desa/kelurahan, kartu berita kejadian, pin
laporan, dan panel stasiun tinggi muka air. Ini versi full aplikasi
(satu berkas `index.html` plus data di `assets/`), dikemas siap Docker.

## Isi repo

- `index.html` : aplikasi lengkap (peta, sidebar, aksesibilitas papan ketik).
- `assets/` : 138 berkas data JSON, terdiri dari:
  - `provinsi.json` : poligon 6 provinsi di Jawa.
  - `kec-<provinsi>.json` : poligon kecamatan per provinsi (6 berkas).
  - `gen-<provinsi>.json` : klaster genangan satelit per provinsi (6 berkas).
  - `desa-<provinsi>-<kabupaten/kota>.json` : batas desa/kelurahan per
    kabupaten/kota, dimuat saat wilayahnya dibuka (122 berkas).
  - `index-kec.json` : indeks dan ringkasan per kecamatan.
  - `berita.json` : kartu berita kejadian per kecamatan.
  - `laporan.json` : titik laporan terpetakan.
  - Data stasiun tinggi muka air tertanam di `index.html`.
- `Dockerfile` : image nginx (Alpine) yang menyajikan situs di port 80.
- `nginx.conf` : konfigurasi server statis (gzip, cache aset, fallback).
- `docker-compose.yml` : jalankan image hasil CI di port 4928 (container port 80).
- `.github/workflows/docker.yml` : CI/CD GitHub Actions ke GHCR.

## Jalankan lokal tanpa Docker

```bash
python3 -m http.server 8080
# buka http://localhost:8080
```

## Build dan run dengan Docker

```bash
docker build -t pantau-genangan-jawa .
docker run -d --name pantau-genangan -p 8080:80 pantau-genangan-jawa
# buka http://localhost:8080
```

Atau dengan Compose (menarik image hasil CI, tanpa perlu source):

```bash
docker compose pull
docker compose up -d
# buka http://localhost:4928
```

Port container selalu **80** (nginx). Port host diatur di `docker-compose.yml`
(`"4928:80"`), ubah angka kirinya sesuai kebutuhan. Healthcheck memakai `wget`
karena image tidak punya node/python.

## CI/CD (GitHub Actions ke GHCR)

Workflow `.github/workflows/docker.yml` berjalan otomatis pada:

- push ke branch `main`,
- push tag versi (pola `v*`, contoh `v1.0.0`),
- pemicu manual lewat tombol Run workflow (`workflow_dispatch`).

Image dibangun dari `Dockerfile` lalu di-push ke GitHub Container Registry
sebagai `ghcr.io/<owner>/<repo>` dengan tag branch, tag versi, `sha-<commit>`,
dan `latest` (khusus branch default). Login memakai `GITHUB_TOKEN` bawaan
GitHub Actions dengan izin `packages: write`; tidak ada secret tambahan dan
tidak ada kredensial yang ditulis di repo.

Menjalankan image hasil CI:

```bash
docker pull ghcr.io/<owner>/<repo>:latest
docker run -d -p 8080:80 ghcr.io/<owner>/<repo>:latest
```

Catatan: paket GHCR baru biasanya berstatus private. Ubah visibilitas paket
menjadi public di halaman Packages repo bila image ingin bisa ditarik tanpa
login.

## Catatan data

Kandidat genangan berasal dari produk satelit GFM Copernicus dan berlabel
bukti bertingkat (kandidat/sinyal lemah), bukan status banjir resmi. Berita
dan laporan adalah lapisan bukti terpisah dari data satelit.
