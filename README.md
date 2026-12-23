# Economic Outlook Bot

Bot yang otomatis memantau BI, BPS, dan The Fed tiap 3 jam lewat GitHub Actions,
menyimpan data terbaru ke `data/`, dan kirim notifikasi Telegram kalau ada rilis baru.

## Setup (sekali aja, ±15 menit)
1. Bikin repo baru di GitHub (boleh private), upload semua file ini.
2. Ambil API key gratis:
   - FRED: https://fred.stlouisfed.org/docs/api/api_key.html
   - BPS: https://webapi.bps.go.id/developer/ (daftar, lalu buat aplikasi, pakai App ID-nya)
3. Di repo: Settings → Secrets and variables → Actions → New repository secret:
   `FRED_API_KEY`, `BPS_API_KEY`, (opsional) `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`.
4. Tab Actions → "Economic Outlook Bot" → Run workflow untuk tes pertama.
5. Lihat hasilnya di `data/OUTLOOK.md`.

## Telegram (opsional)
Chat @BotFather → /newbot → dapat token. Kirim pesan ke bot lu, lalu buka
`https://api.telegram.org/bot<TOKEN>/getUpdates` untuk lihat `chat.id`.

## Jalanin di laptop
pip install -r requirements.txt
FRED_API_KEY=xxx BPS_API_KEY=yyy python bot.py

## Nambah indikator
- FRED: tambah baris di `FRED_SERIES` (cari kode seri di fred.stlouisfed.org).
- BI: tambah URL halaman tabel di `BI_PAGES`.

---

# Calendar Bot (TradingView → Discord)

Pantau kalender ekonomi TradingView (ID, US, CN, EU, JP) dan kirim ke Discord setiap ada data rilis
berdampak SEDANG/TINGGI, plus jadwal rilis harian 07:00 WIB.

## Isi pesan rilis: PDF Economic Update
Hasil rilis dikirim sebagai PDF (`laporan_pdf.py`) di atas template Victoria Sekuritas (`aset/latar.pdf`).
Header, logo, footer dan halaman disclaimer diambil apa adanya dari PDF template; bot hanya mengisi konten,
tanggal dan nomor halaman. Membuat ulang latar dari template baru: `python tools/bikin_latar.py template.pdf aset/latar.pdf`.

- **PDF harian pukul 20:00 WIB** (`Economic Update Daily ...pdf`): semua rilis sejak 20:00 kemarin sampai
  sebelum 20:00 hari ini; rilis pukul 20:00 ke atas masuk PDF hari berikutnya. Hari tanpa rilis tidak dikirim. Bila hanya
  1 indikator, tidak dibuat PDF: dikirim pesan highlight (grafik + narasi) saja. Weekly/Monthly tetap PDF.
- **PDF per jam rilis (realtime) sedang ditahan** (`RILIS_REALTIME=0`); rilis tetap langsung tercatat ke Sheets.
  Bila dihidupkan: satu PDF per jam rilis, nama dari indikator (`Economic Update_NFP & Unemployment Rate US.pdf`).
- **Per indikator:** judul (Inggris), negara · periode · hari, tanggal, jam rilis + bendera; grafik 2 tahun
  (garis merah Victoria = Actual, putus-putus abu-abu = Forecast bila ada, tanpa gridline); kotak Actual /
  Forecast / Previous dengan panah selisih; sumber. Narasi di kanan (`narasi.py`, tanpa AI): inti rilis,
  dampak ke kebijakan dan pasar, potensi pergerakan aset, implikasi bagi Indonesia, yang perlu dicermati.
- **Tata letak otomatis:** dipilih versi narasi terlengkap yang muat sejajar grafik (4 tingkat ringkas),
  tinggi grafik menyesuaikan supaya rata bawah. Maks 2 indikator per halaman; indikator kedua mulai di
  tengah halaman. Sebelum dikirim, PDF diperiksa: tidak boleh ada teks/grafik yang menimpa atau keluar area.
  Bila gagal, dikirim embed lama sebagai cadangan (`PDF_MODE=0` untuk kembali ke embed sepenuhnya).
- **Rekap mingguan** (`Economic Update Weekly ...pdf`): Senin mulai 07:00 WIB, semua rilis minggu lalu, format sama.
- **Rekap bulanan** (`Economic Update Monthly ...pdf`): tanggal 1 mulai 07:00 WIB, bulan lalu, tiga PDF:
  Indonesia, US, dan Global (negara lain digabung). Satu seri cukup rilis terakhirnya di bulan itu.
- **Daftar indikator yang dikirim** (`config/pertahankan.json`, daftar putih): hanya seri berstatus Pertahankan
  di Sheet "Daftar Indikator Calendar Bot" yang masuk PDF. Semua rilis lain tetap dicatat ke Google Sheets.
- **Jadwal harian/mingguan** dikirim ke `DISCORD_WEBHOOK_JADWAL` (kalau kosong, ke webhook utama).

Menambah atau mengubah narasi suatu indikator: tambah/ubah entri di daftar `PROFIL` di `narasi.py`.
Indikator tanpa profil khusus memakai profil umum per jenis data.

## Kapan bot jalan
Hanya di "jendela pantau" (30 menit sebelum s/d 2 jam setelah jadwal rilis), disusun `jendela.py`
ke `data/windows.json`. Pemicu utama: Apps Script `apps_script/pemicu_econ_bot.gs` (tiap 5 menit).
Cadangan: cron GitHub tiap jam. Detail di komentar `.github/workflows/calendar.yml`.

## Setup
1. Discord: Server Settings → Integrations → Webhooks → New Webhook → pilih channel → Copy Webhook URL.
2. GitHub: Settings → Secrets and variables → Actions → secret `DISCORD_WEBHOOK_URL` (tempel URL tadi),
   dan `DISCORD_WEBHOOK_JADWAL` untuk channel jadwal harian/mingguan.
   JANGAN taruh URL webhook di kode/chat publik; siapa pun yang punya URL itu bisa posting ke channel lu.
3. Pasang Apps Script pemicu (lihat komentar di `apps_script/pemicu_econ_bot.gs`).

## Tes dari tab Actions → Calendar Bot → Run workflow
- `test_send`: kirim PDF satu jam rilis ke Discord (opsional `test_match`, `test_country`, `test_back_days`).
- `tes_rekap`: kirim rekap mingguan (minggu lalu) ke Discord sekarang.
- `tes_harian` (+ `test_tanggal`): kirim PDF harian; `tes_bulanan`: kirim rekap bulanan bulan lalu.
- `pratinjau`: susun narasi semua indikator ke data asli setahun terakhir, tanpa mengirim apa pun.

## Atur sendiri (di calendar.yml)
- `COUNTRIES`: negara yang dipantau (ID,US,CN,EU,JP,GB,KR,...)
- `MIN_ALERT`: TINGGI = hanya yang paling penting, SEDANG = default, RENDAH = semua
- Aturan kategori dampak: dict `RULES` di calendar_bot.py

## Tes lokal tanpa kirim ke Discord
DRY_RUN=1 python calendar_bot.py
