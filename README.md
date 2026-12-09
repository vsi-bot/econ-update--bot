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

## Isi pesan rilis
- **Baris perbandingan**: `▲ +1,8 poin vs proyeksi (40,0%) · ▲ +0,2 poin vs previous (41,6%)`
- **Narasi per indikator** (`narasi.py`, berbasis aturan, tanpa AI) dengan kerangka 5W+1H:
  lembaga perilis, waktu rilis, angka vs proyeksi vs previous, kalimat tren dari riwayat
  (tertinggi/terendah sejak …, naik/turun N kali berturut-turut, zona ekspansi PMI),
  mengapa indikator ini penting, dan proyeksi dampaknya ke kebijakan dan pasar
  (saham per sektor, obligasi, mata uang, komoditas). Indonesia disebut hanya bila saluran dampaknya jelas.
  Dampak pasar selalu ditulis sebagai proyeksi (berpotensi, cenderung, berisiko).
- **Garis kiri embed dan grafik**: hijau = kabar baik bagi ekonomi indikator itu, merah = buruk,
  abu-abu = sesuai proyeksi / tidak ada arah. Level dampak (TINGGI/SEDANG) tampil di kolom Dampak.
- Kolom Actual, Proyeksi, Previous, Dampak, Rilis, Next update, dan grafik 12 rilis terakhir.

Menambah atau mengubah narasi suatu indikator: tambah/ubah entri di daftar `PROFIL` di `narasi.py`.
Indikator tanpa profil khusus memakai profil umum per jenis data.

## Kapan bot jalan
Hanya di "jendela pantau" (30 menit sebelum s/d 2 jam setelah jadwal rilis), disusun `jendela.py`
ke `data/windows.json`. Pemicu utama: Apps Script `apps_script/pemicu_econ_bot.gs` (tiap 5 menit).
Cadangan: cron GitHub tiap jam. Detail di komentar `.github/workflows/calendar.yml`.

## Setup
1. Discord: Server Settings → Integrations → Webhooks → New Webhook → pilih channel → Copy Webhook URL.
2. GitHub: Settings → Secrets and variables → Actions → secret `DISCORD_WEBHOOK_URL` (tempel URL tadi).
   JANGAN taruh URL webhook di kode/chat publik; siapa pun yang punya URL itu bisa posting ke channel lu.
3. Pasang Apps Script pemicu (lihat komentar di `apps_script/pemicu_econ_bot.gs`).

## Tes dari tab Actions → Calendar Bot → Run workflow
- `test_send`: kirim satu rilis ke Discord (opsional `test_match`, `test_country`, `test_back_days`).
- `pratinjau`: susun narasi semua indikator ke data asli setahun terakhir, tanpa mengirim apa pun.

## Atur sendiri (di calendar.yml)
- `COUNTRIES`: negara yang dipantau (ID,US,CN,EU,JP,GB,KR,...)
- `MIN_ALERT`: TINGGI = hanya yang paling penting, SEDANG = default, RENDAH = semua
- Aturan kategori dampak: dict `RULES` di calendar_bot.py

## Tes lokal tanpa kirim ke Discord
DRY_RUN=1 python calendar_bot.py
