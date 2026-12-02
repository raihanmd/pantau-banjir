# DESIGN.md: Pantau Genangan Pulau Jawa

Arah visual untuk satu halaman statis: peta kandidat genangan satelit se-Pulau Jawa
(6 provinsi, 2.153 kecamatan), dibaca warga, jurnalis, dan relawan di HP maupun laptop.

Dial: **ENERGY 1 / RHYTHM 2 / MOTION 1**

| Dial | Nilai | Alasan |
|---|---|---|
| ENERGY | 1 | Alat baca data, bukan kampanye. Peta yang harus bicara, bukan chrome-nya. |
| RHYTHM | 2 | Peta dan panel kanan punya komposisi berbeda; sisanya satu kolom dokumen. |
| MOTION | 1 | Hanya transisi hover/fokus 100-150ms. Tidak ada animasi dekoratif. |

## Identitas

- **Satu tema: terang.** Alasan: dibaca siang hari di layar HP, sering di luar ruang.
  Satu palet juga mencegah warna status yang sama punya dua arti. Tidak ada toggle tema.
- **Kertas dan tinta.** Permukaan `#f6f4ef` (kertas hangat), panel `#fffefb`, tinta `#1b2422`.
  Alasan: peta adalah konten, panel kanan harus terasa seperti dokumen, bukan dashboard.
- **Satu aksen interaktif: teal `#0f5f6e`.** Dipakai hanya untuk fokus, tautan, tab aktif,
  dan cincin seleksi di peta. Alasan: pengguna harus bisa membedakan "ini bisa diklik"
  dari "ini data".
- **Warna data, bukan dekorasi.** Tiga hue hanya untuk status:
  kandidat genangan `#1f7fa8`, sinyal lemah `#8a6f3f`, laporan lapangan `#a14a21`.
  Status "tidak terdeteksi" dan "belum teramati" pakai netral. Alasan: di peta,
  warna adalah informasi; hue keempat untuk hiasan akan mengaburkannya.
- **Tipografi:** IBM Plex Sans untuk teks, IBM Plex Mono untuk angka dan satuan.
  Alasan: Plex dirancang untuk antarmuka teknis-publik dan angkanya tabular, sehingga
  kolom luas, piksel, dan likelihood rata rapi tanpa font dekoratif.
- **Motif: garis ukur.** Judul bagian berupa label sentence case diikuti garis rambut
  selebar sisa kolom. Alasan: memisahkan bagian tanpa kartu bertumpuk dan tanpa badge.

## Permukaan dan elevasi

- Garis rambut `#ded8cc` memisahkan bagian. Bayangan hanya untuk elemen yang benar-benar
  mengambang di atas peta (kontrol, legenda, tooltip), satu tingkat saja.
- Radius: 4px untuk kontrol dan input, 8px untuk panel dan kartu, 999px hanya untuk chip
  status yang memang berbentuk pil. Alasan: variasi radius menandai jenis elemen.

## Peta

- Laut dan kanvas: `#eae7df` datar, tanpa gradient.
- Batas provinsi: garis tinta tipis. Label provinsi: tinta dengan halo kertas.
- Genangan: poligon biru air mengikuti piksel GFM. Sinyal lemah: ochre pudar.
- Pin laporan: rust dengan cincin kertas. Seleksi: cincin teal.

## Yang tidak dipakai

Gradient latar, glassmorphism, glow, dot grid, badge kapsul dekoratif, ikon dekoratif,
angka tanpa sumber, dan klaim realtime. Data ini snapshot, bukan feed langsung.

## Mobile (lebar 900px ke bawah)

- Peta penuh 100dvh. Panel jadi bottom sheet tiga snap point: 140px (peek), 46dvh (half),
  70dvh (full). Alasan: peta adalah konten utama, panel tidak boleh menutupi peta selamanya.
- Peek menampilkan judul dan pemilih layer. Half menampilkan filter dan legenda milik sheet.
  Full menyisakan 30dvh peta supaya wilayah yang sedang dibaca tetap terlihat.
- Header tipis 53px memuat nama produk dan tanggal snapshot. Legenda dan filter tidak lagi
  mengambang di atas peta, karena overlay itulah yang dulu menutup 63% peta.
- Kamera overview: potret memakai zoom 2,2x lebar pulau (peta terbaca, geser untuk wilayah
  lain), lanskap memuat lebar penuh. Kamera fit provinsi dan kecamatan dipusatkan ke area
  peta yang tidak tertutup sheet.
- Sheet bisa ditarik, diketuk, dan dioperasikan papan ketik (Enter, panah naik/turun) dengan
  `aria-expanded` yang mengikuti state.

### Detail perilaku mobile

- Pegangan sheet menempel di atas sheet, jadi tetap bisa ditarik walau daftar desa sedang digulir.
- Daftar panjang (desa, klaster, kecamatan) ikut scroll sheet, bukan kotak scroll bersarang.
- Saat halaman digulir ke dokumen di bawah peta, sheet fixed disembunyikan dengan `visibility:hidden`
  agar tidak menutupi daftar dan panel metode, dan tidak ikut masuk urutan fokus.
- Label provinsi kehilangan baris luas/klaster saat kamera zoom jauh (`view.w > 0.62 x lebar peta`)
  agar nama provinsi tidak bertumpuk di layar sempit.
- Pesan muat/gagal berada di atas sheet (`z-index 30`) supaya umpan balik selalu terlihat.
