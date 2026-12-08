# Pantau Genangan Pulau Jawa

Situs statis peta pantau genangan se-Pulau Jawa: poligon provinsi, kecamatan,
klaster genangan satelit, batas desa/kelurahan, kartu berita kejadian, dan pin
laporan. Ini versi full aplikasi (satu berkas `index.html` plus data di
`assets/`), dikemas siap Docker.

## Isi repo

- `index.html` : aplikasi lengkap (peta, sidebar, aksesibilitas papan ketik).
- `assets/` : 139 berkas data JSON, terdiri dari:
  - `provinsi.json` : poligon 6 provinsi di Jawa.
  - `kec-<provinsi>.json` : poligon kecamatan per provinsi (6 berkas).
  - `gen-<provinsi>.json` : klaster genangan satelit per provinsi (6 berkas).
  - `desa-<provinsi>-<kabupaten/kota>.json` : batas desa/kelurahan per
    kabupaten/kota, dimuat saat wilayahnya dibuka (122 berkas).
  - `index-kec.json` : indeks dan ringkasan per kecamatan.
  - `berita.json` : kartu berita kejadian per kecamatan.
  - `laporan.json` : titik laporan terpetakan.
  - `meta.json` : metadata run untuk UI (tanggal, jumlah scene, status parsial,
    sebab kegagalan).
- `DESIGN.md` : arah visual (tema terang, palet, dial ENERGY/RHYTHM/MOTION).
- `Dockerfile` : image `python:3.12-slim` berisi nginx, bot data, dan proxy asisten.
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
(`"4928:80"`), ubah angka kirinya sesuai kebutuhan. Healthcheck memakai `curl`
yang memang dipasang di image.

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

## Bot data di dalam container

Image menjalankan tiga proses: nginx (port 80), bot data (`bot/refresh.py`), dan
proxy asisten (`ai/proxy.py`, hanya `127.0.0.1:8081`) bila fitur chat dipakai.
Bot mengambil scene Copernicus GFM dari STAC EODC, menghitung ulang status tiap
kecamatan dan klaster genangan memakai batas wilayah yang sudah ada di image,
lalu menulis JSON baru ke `/srv/pantau/assets`. Tidak ada volume Docker, tidak
ada fetch dari browser: data tetap di filesystem container dan disajikan nginx
dari folder yang sama.

Setelan lewat environment (lihat `docker-compose.yml`):

| Variabel | Default | Arti |
|---|---|---|
| `REFRESH_ENABLED` | `1` | jalankan bot bersama nginx |
| `REFRESH_INTERVAL_HOURS` | `6` | jeda antar siklus |
| `WINDOW_DAYS` | `14` | jendela scene yang dipertimbangkan |
| `REFRESH_PROVINCES` | semua | batasi provinsi, mis. `DI Yogyakarta` |
| `REFRESH_MAX_SECONDS` | `0` | batas durasi satu siklus; provinsi yang terpotong ditandai `parsial` dan sisanya dilanjutkan siklus berikutnya, bukan dihapus |

Catatan penting:

- Siklus dianggap gagal kalau tidak ada provinsi yang berhasil; `tanggal_run`
  tidak diperbarui dan sebabnya ditulis ke `meta.json`. Kalau hanya sebagian
  provinsi berhasil, `parsial` diisi dan UI menampilkan provinsi mana yang
  belum ikut diperbarui.
- Siklus pertama memakan waktu paling lama (enam provinsi, sekitar 10 sampai 20
  menit tergantung VPS dan jaringan), karena semua kecamatan dihitung dari COG.
  Selama itu nginx tetap menyajikan data bawaan image.
- Angka luas dihitung dari piksel GFM 20 m (0,04 ha per piksel) sesuai resolusi
  raster yang dilaporkan produk. Snapshot manual lama memakai sekitar 0,049 ha per
  piksel, jadi luasnya bisa berbeda sampai sekitar 18% walau pikselnya sama; itu
  perbedaan alat, bukan genangan yang berubah.
- Data hilang kembali ke bawaan image saat container dibuat ulang, kecuali kamu
  memakai folder lokal `./data:/srv/pantau/assets` (bind mount, bukan named volume).
- Kalau folder mount itu kosong, entrypoint menyalin aset bawaan image ke sana
  sebelum bot mulai, jadi situs tidak pernah menyajikan folder kosong.
- Berita dan laporan masih berasal dari pengumpulan manual; bot saat ini hanya
  memperbarui lapisan satelit.

### Apa yang ditampilkan UI

Halaman tidak menyimpan tanggal run. Label pembaruan, jumlah scene, luas, klaster,
dan jumlah kandidat dibaca dari `assets/meta.json` plus berkas wilayah yang
dimuat. Angka yang tersisa di HTML hanya label awal sebelum data datang (ditulis
sebagai "-") dan teks metode; angka dataset seperti jumlah kecamatan diisi dari
`index-kec.json`. Metadata yang ditulis bot setiap siklus:

| Field | Isi |
|---|---|
| `engine` | `gfm-bot` kalau bot pernah sukses, `manual-snapshot` untuk data bawaan image |
| `tanggal_run` | waktu siklus sukses terakhir (UTC) |
| `run_terakhir_ok` / `run_terakhir_gagal` | waktu sukses dan gagal terakhir |
| `error_pesan` | sebab gagal dalam kalimat biasa, mis. "tidak bisa menghubungi server STAC" |
| `interval_jam` | jadwal yang dipakai UI untuk menilai kesegaran data |
| `scene_total` / `scene_dipakai` | scene yang ditemukan, dan scene yang benar-benar dipakai menilai kecamatan |
| `parsial`, `provinsi_gagal`, `provinsi_parsial` | siklus hanya sebagian berhasil, beserta nama provinsinya |
| `gagal_baca` | kecamatan yang scenenya gagal dibaca dan masih memakai hasil run sebelumnya |
| `pixel_ha` | faktor luas per piksel yang dipakai (`0.04` untuk GFM 20 m) |
| `news` | status pengumpulan berita (`manual`) |

Akibatnya UI menampilkan kondisi sebenarnya, bukan klaim tetap:

- data bawaan image: "snapshot manual …, belum pernah diperbarui bot di container"
- bot baru jalan: "dijadwalkan memperbarui tiap 6 jam; run terakhir 5 menit lalu"
- bot tertinggal: "run terakhir sudah 3 hari lalu, jadi data ini lebih lama dari jadwalnya"
- siklus gagal: "Siklus bot terakhir gagal: <sebab>, lihat log container"
- berita: selalu ditandai pengumpulan manual selama bot berita belum ada

## Asisten data (proxy AI di container yang sama)

Container menjalankan proses ketiga: `ai/proxy.py`, hanya mendengar di
`127.0.0.1:8081`. nginx meneruskan `/api/` ke situ, jadi **API key tidak pernah
sampai ke browser** dan port proxy tidak terbuka ke luar container.

Isi lewat `.env` (contoh di `.env.example`), lalu `docker compose up -d`:

```
AI_BASE_URL=https://api.openai.com/v1
AI_API_KEY=...
AI_MODEL=...
```

`AI_BASE_URL` harus kompatibel OpenAI (`POST /chat/completions`).

Kalau key belum diisi, asisten tetap jalan dalam **mode lokal**: jawaban disusun
langsung dari `meta.json` dan `index-kec.json`, tanpa memanggil model. Jadi fitur
tidak mati total saat kredensial belum siap atau provider sedang gangguan.

### Batas dan pengamanan

| Kontrol | Nilai default | Env |
|---|---|---|
| Rate limit per IP | 10 pertanyaan/menit | `AI_RATE_PER_MIN` |
| Kuota harian per IP | 200 pertanyaan | `AI_DAILY_PER_IP` |
| Ukuran badan permintaan | 16 KB (nginx 32 KB) | tetap |
| Panjang pertanyaan | 1.200 karakter | tetap |
| Token jawaban model | 500 | `AI_MAX_TOKENS` |
| Timeout ke provider | 30 detik | `AI_TIMEOUT` |
| Kuota harian seluruh server | 2.000 pertanyaan | `AI_GLOBAL_DAILY` |

Tambahan:

- Endpoint menolak `Origin` yang berbeda dari `Host` (anti CSRF lintas situs).
  Origin yang cocok persis dengan `AI_ALLOWED_ORIGIN` selalu diterima, termasuk
  saat TLS diterminasi reverse proxy (nginx melihat `http`, browser memakai
  `https`). Isi `AI_ALLOWED_ORIGIN` dengan origin publik lengkap, mis.
  `https://pantau.example.com`.
- Key tidak pernah ditulis ke log, tidak masuk respons, tidak ada di HTML/JS.
- Redirect upstream ditolak dan proxy environment diabaikan, supaya header
  `Authorization` tidak bisa dibawa ke host lain.
- `AI_BASE_URL` wajib `https` (kecuali host loopback; `AI_ALLOW_HTTP=1` untuk
  host tepercaya).
- Jawaban model yang memuat angka di luar data otomatis diganti jawaban lokal.
- `AI_ENABLED=0` mematikan pemanggilan model, bukan endpoint: chat tetap
  menjawab dari data (mode lokal).
- Konteks model dibaca dari `assets/` di server, bukan dari request, jadi tidak
  ada URL arbitrer yang bisa dipanggil (anti SSRF).
- Model tidak menghitung status banjir; status dikutip dari data. Prompt sistem
  melarang mengarang angka, nama kecamatan, atau tanggal.
- Jawaban dirender sebagai teks (`textContent`), jadi tidak ada HTML dari model
  yang dieksekusi.

Verifikasi cepat setelah deploy:

```bash
curl -s localhost:4928/api/health
curl -s -X POST localhost:4928/api/chat -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"Ringkas status terbaru"}]}'
# pastikan key tidak ada di berkas yang disajikan dan tidak di image:
docker compose exec pantau-banjir sh -c 'grep -rl "$AI_API_KEY" /srv/pantau || echo "key tidak ada di folder situs"'
docker history --no-trunc ghcr.io/raihanmd/pantau-banjir:latest | grep -i "$AI_API_KEY" || echo "key tidak ada di image"
```

Catatan: kuota disimpan di memori proses, jadi ter-reset saat container dibuat
ulang. Untuk banyak client, tetap pisahkan kuota per client di sisi Anda.

### Uji mandiri

Setelah container berjalan:

```bash
python3 ai/selftest.py --url http://localhost:4928
```

Skrip ini menguji 51 kasus: pertanyaan faktual, peringkat, kode, topik luar,
ekstraksi prompt, injeksi format, dan giliran "assistant" palsu. Keluar dengan
kode 1 bila ada yang gagal. Tidak butuh API key.

### Perilaku yang disengaja

- Pertanyaan faktual (wilayah, angka, peringkat, definisi) dijawab deterministik
  dari data, bukan oleh model. Model hanya dipakai untuk penjelasan bebas.
- Giliran `assistant` dari klien dibuang; hanya pesan pengguna yang dipercaya.
- Jawaban model yang memuat kode, markup, bocoran prompt, atau angka di luar
  data otomatis diganti jawaban dari data.
