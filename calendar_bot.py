#!/usr/bin/env python3
"""
Calendar Bot: TradingView Economic Calendar -> analisis dampak ke Indonesia -> Discord
-------------------------------------------------------------------------------------
Yang dilakukan setiap kali jalan (tiap 5 menit via GitHub Actions pada jam rilis):
  1. Ambil kalender ekonomi TradingView (3 hari ke belakang s/d 100 hari ke depan).
  2. Kategorikan dampak ke market & ekonomi Indonesia: TINGGI / SEDANG / RENDAH.
  3. Jadwal harian dikirim pukul 07:00 WIB (SEND_PREVIEW). Pengingat pra-rilis tetap mati.
  4. Begitu angka actual keluar: kirim satu embed per rilis berisi baris perbandingan
     (vs proyeksi dan vs previous), narasi per indikator (narasi.py, 5W+1H, tanpa AI),
     garis warna hijau/merah sesuai baik/buruknya bagi ekonomi, grafik 12 bulan,
     dan jadwal rilis berikutnya.

Env vars:
  DISCORD_WEBHOOK_URL  (wajib)  Server Settings -> Integrations -> Webhooks
  COUNTRIES            (opsional) default ID,US,CN,EU,JP,GB,CA,DE
  MIN_ALERT            (opsional) TINGGI / SEDANG / RENDAH, default SEDANG
  PREVIEW_HOUR_WIB     (opsional) default 7
  DRY_RUN=1            (opsional) print ke layar, tidak kirim ke Discord
  SHEETS_WEBHOOK_URL   (opsional) URL Web app Google Apps Script -> data masuk Google Sheets
  SHEETS_TOKEN         (opsional) kata sandi yang sama dengan TOKEN di Apps Script
"""
import datetime as dt
import json
import logging
import os
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

import narasi

# Warna tema (merah ala sekuritas). Ganti hex di sini kalau punya kode warna resmi brand.
BRAND_RED = "#C8102E"     # garis Actual, aksen utama
BRAND_DARK = "#3A3A3A"    # garis Forecast, teks
BRAND_SOFT = "#F7E1E4"    # area lembut di bawah garis Actual
BRAND_GRID = "#E6E6E6"

# ---------------------------------------------------------------- konfigurasi
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
STATE_FILE = DATA / "calendar_state.json"

WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL", "")
# Jadwal harian/mingguan ke channel sendiri; kalau belum diisi, tetap ke webhook utama.
WEBHOOK_JADWAL = os.getenv("DISCORD_WEBHOOK_JADWAL", "") or WEBHOOK
# Hasil rilis dikirim sebagai PDF Economic Update (embed lama jadi cadangan bila PDF gagal dibuat).
PDF_MODE = os.getenv("PDF_MODE", "1") == "1"
TUNGGU_GABUNG = dt.timedelta(minutes=int(os.getenv("TUNGGU_GABUNG_MENIT", "3")))
REKAP_HOUR = int(os.getenv("REKAP_HOUR_WIB", "7"))
# PDF per jam rilis ditahan; rilis tetap tercatat ke Sheets. Ringkasan dikirim sebagai PDF harian 20:00 WIB.
RILIS_REALTIME = os.getenv("RILIS_REALTIME", "0") == "1"
HARIAN_HOUR = int(os.getenv("HARIAN_HOUR_WIB", "20"))
TEST_REKAP = os.getenv("TEST_REKAP", "0") == "1"
TEST_HARIAN = os.getenv("TEST_HARIAN", "0") == "1"
TEST_BULANAN = os.getenv("TEST_BULANAN", "0") == "1"
COUNTRIES = os.getenv("COUNTRIES", "ID,US,CN,EU,JP,GB,CA,DE")
MIN_ALERT = os.getenv("MIN_ALERT", "SEDANG").upper()
PREVIEW_HOUR = int(os.getenv("PREVIEW_HOUR_WIB", "7"))
DRY_RUN = os.getenv("DRY_RUN") == "1"
# Default: kalender hanya dipantau, yang dikirim ke Discord cuma hasil rilis.
SEND_PREVIEW = os.getenv("SEND_PREVIEW", "0") == "1"    # jadwal harian 07:00 WIB
SEND_REMINDER = os.getenv("SEND_REMINDER", "0") == "1"  # pengingat sebelum rilis
PREVIEW_NOW = os.getenv("PREVIEW_NOW", "0") == "1"  # kirim jadwal hari ini sekali, lalu berhenti
TEST_SEND = os.getenv("TEST_SEND", "0") == "1"  # kirim 1 rilis terakhir sebagai tes, lalu berhenti
TEST_MATCH = os.getenv("TEST_MATCH", "").strip()  # kalau diisi, tes hanya rilis yang judulnya cocok
TEST_COUNTRY = os.getenv("TEST_COUNTRY", "").strip().upper()
TEST_BACK_DAYS = int(os.getenv("TEST_BACK_DAYS", "7") or "7")
CATCHUP_SEND = os.getenv("CATCHUP_SEND", "0") == "1"
CATCHUP_IDS = [x.strip() for x in os.getenv("CATCHUP_IDS", "").split(",") if x.strip()]
SHEETS_URL = os.getenv("SHEETS_WEBHOOK_URL", "")
SHEETS_TOKEN = os.getenv("SHEETS_TOKEN", "")
BACKFILL_DAYS = int(os.getenv("BACKFILL_DAYS", "1830"))  # ±5 tahun riwayat untuk Google Sheets
BACKFILL_VERSION = "v3-cadangan"  # ganti nilai ini = paksa isi ulang riwayat Sheets
SHEETS_BUDGET = int(os.getenv("SHEETS_BUDGET_SECONDS", "150"))  # waktu maksimal cicil riwayat per run  # riwayat awal saat Sheets pertama tersambung

WIB = ZoneInfo("Asia/Jakarta")
TV_URL = "https://economic-calendar.tradingview.com/events"
TV_HEADERS = {
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
}
LEVEL_RANK = {"RENDAH": 0, "SEDANG": 1, "TINGGI": 2}
LEVEL_STYLE = {  # emoji, warna embed Discord
    "TINGGI": ("🔴", 0xE74C3C),
    "SEDANG": ("🟠", 0xF39C12),
    "RENDAH": ("⚪", 0x95A5A6),
}
FLAGS = {"ID": "🇮🇩", "US": "🇺🇸", "CN": "🇨🇳", "EU": "🇪🇺", "JP": "🇯🇵",
         "GB": "🇬🇧", "CA": "🇨🇦", "DE": "🇩🇪", "FR": "🇫🇷", "IT": "🇮🇹", "KR": "🇰🇷", "SG": "🇸🇬", "AU": "🇦🇺", "IN": "🇮🇳"}
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("calbot")


# ---------------------------------------------------------------- kategori dampak
# Kata kunci dicocokkan ke judul event (huruf kecil). Urutan: yang pertama cocok menang.
# Judul persis per negara (huruf kecil). Dipakai untuk bank sentral dan data acuan G7 yang judulnya
# terlalu umum untuk dicocokkan dengan kata kunci (mis. "Interest Rate").
RULES_PERSIS = {
    "US": {"interest rate": "TINGGI", "fed interest rate decision": "TINGGI"},
    "JP": {"interest rate": "TINGGI",                      # keputusan Bank of Japan
           "inflation rate yoy": "SEDANG", "core inflation rate yoy": "SEDANG", "tokyo core cpi yoy": "SEDANG",
           "gdp growth rate qoq prel": "SEDANG", "tankan large manufacturers index": "SEDANG",
           "balance of trade": "SEDANG"},
    "EU": {"ecb interest rate decision": "TINGGI", "inflation rate yoy flash": "SEDANG",
           "core inflation rate yoy flash": "SEDANG", "gdp growth rate qoq flash": "SEDANG"},
    "GB": {"interest rate": "SEDANG", "inflation rate yoy": "SEDANG", "gdp growth rate qoq prel": "SEDANG"},
    "CA": {"interest rate": "SEDANG", "inflation rate yoy": "SEDANG"},
    "DE": {"inflation rate yoy prel": "SEDANG", "gdp growth rate qoq flash": "SEDANG", "ifo business climate": "SEDANG"},
}
# Negara tambahan (G7) hanya mengirim judul di RULES_PERSIS, bukan fallback importance TradingView.
HANYA_PERSIS = {"JP", "GB", "CA", "DE", "FR", "IT"}

RULES = {
    "ID": [
        (["interest rate", "rate decision", "bi rate", "7-day reverse repo"], "TINGGI"),
        (["inflation", "cpi"], "TINGGI"),
        (["gdp"], "TINGGI"),
        (["trade balance", "exports", "imports"], "TINGGI"),
        (["foreign exchange reserves", "fx reserves"], "SEDANG"),
        (["retail sales", "consumer confidence", "pmi", "loan growth", "m2"], "SEDANG"),
    ],
    "US": [
        (["fed interest rate", "fomc", "fed funds"], "TINGGI"),
        (["non farm", "nonfarm", "non-farm"], "TINGGI"),
        (["cpi", "inflation rate", "pce price"], "TINGGI"),
        (["gdp growth"], "TINGGI"),
        (["unemployment rate", "fed chair"], "TINGGI"),
        (["ism", "retail sales", "ppi", "jobless claims", "jolts", "michigan",
          "fomc minutes", "adp", "average hourly earnings"], "SEDANG"),
    ],
    "CN": [
        (["gdp", "trade balance", "loan prime rate"], "SEDANG"),
        (["pmi", "cpi", "inflation", "industrial production", "retail sales"], "SEDANG"),
    ],
    "*": [  # negara lain
        (["interest rate decision", "rate decision"], "SEDANG"),
    ],
}


def classify(ev):
    """Return (level, alasan) dampak ke Indonesia."""
    title = (ev.get("title") or "").lower()
    c = ev.get("country", "")
    tv_imp = ev.get("importance", -1)
    persis = RULES_PERSIS.get(c, {}).get(title.strip())
    if persis:
        return persis, "indikator kunci"
    if c in HANYA_PERSIS:
        return "RENDAH", "di luar daftar acuan"
    for keys, level in RULES.get(c, []) + (RULES["*"] if c not in RULES else []):
        if any(k in title for k in keys):
            return level, "indikator kunci"
    # fallback: pakai importance TradingView, diturunkan untuk negara yang dampaknya ke RI lebih kecil
    if c == "ID":
        return {1: "TINGGI", 0: "SEDANG"}.get(tv_imp, "RENDAH"), "importance TradingView"
    if c == "US":
        return {1: "SEDANG"}.get(tv_imp, "RENDAH"), "importance TradingView"
    if c == "CN" and tv_imp == 1:
        return "SEDANG", "importance TradingView"
    return "RENDAH", "importance TradingView"


# ---------------------------------------------------------------- seri dibekukan
_TAHAP = re.compile(r"\s+(prel|adv|advance|2nd est|3rd est|final|revised|flash)$", re.I)


def judul_dasar(title):
    """'Core PCE Prices QoQ 2nd Est' -> 'core pce prices qoq' (tanpa akhiran tahap rilis)."""
    t = (title or "").strip()
    while True:
        t2 = _TAHAP.sub("", t)
        if t2 == t:
            return t.lower()
        t = t2


def _muat(nama, kunci):
    try:
        raw = json.loads((ROOT / "config" / nama).read_text(encoding="utf-8")).get(kunci, {})
    except (OSError, ValueError):
        return None
    return {(c, judul_dasar(t)) for c, titles in raw.items() for t in titles}


BEKU = None
PERTAHANKAN = None


def beku(ev):
    """True = seri ini tidak dikirim ke Discord (tetap dicatat ke Sheets).
    Bila config/pertahankan.json ada, hanya seri di daftar itu yang dikirim (daftar putih).
    Tanpa file itu, dipakai config/beku.json (daftar hitam)."""
    global BEKU, PERTAHANKAN
    if PERTAHANKAN is None:
        PERTAHANKAN = _muat("pertahankan.json", "pertahankan") or set()
        BEKU = _muat("beku.json", "beku") or set()
    kunci = (ev.get("country"), judul_dasar(ev.get("title")))
    if PERTAHANKAN:
        return kunci not in PERTAHANKAN
    return kunci in BEKU


# ---------------------------------------------------------------- analisis
def indicator_type(title):
    t = title.lower()
    if any(k in t for k in ["rate decision", "interest rate", "loan prime", "fed funds", "reverse repo"]):
        return "rate"
    if any(k in t for k in ["unemployment", "jobless"]):
        return "unemployment"  # naik = ekonomi melemah
    if any(k in t for k in ["cpi", "inflation", "pce", "ppi", "price index", "hourly earnings"]):
        return "inflation"
    if any(k in t for k in ["payroll", "employment change", "adp", "jolts"]):
        return "jobs"
    if "gdp" in t:
        return "growth"
    if any(k in t for k in ["trade balance", "balance of trade", "exports", "imports"]):
        return "trade"
    if "reserves" in t:
        return "reserves"
    if any(k in t for k in ("minutes", "fed chair", "press conference", "speech")):
        return "guidance"
    return "activity"


def surprise(ev):
    a, f, p = ev.get("actual"), ev.get("forecast"), ev.get("previous")
    base, label = (f, "forecast") if f is not None else (p, "previous")
    if a is None or base is None:
        return 0, None, label
    diff = a - base
    if abs(diff) < 1e-9:
        return 0, 0.0, label
    return (1 if diff > 0 else -1), diff, label


# Warna garis embed dan grafik: hijau = kabar baik bagi ekonomi indikator itu, merah = buruk.
MOVE_GOOD = "#14804A"
MOVE_BAD = "#C8102E"
MOVE_NEUTRAL = "#5C6770"
EMBED_COLOR = {"good": 0x2E9E4F, "bad": 0xD0352B, "neutral": 0x95A5A6}


# ---------------------------------------------------------------- utilitas
def parse_dt(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def fmt_wib(d):
    w = d.astimezone(WIB)
    return f"{HARI[w.weekday()]}, {w.day:02d} {BULAN[w.month - 1]} {w.year} {w:%H:%M} WIB"


def _short_wib(d):
    """Tanggal singkat supaya kolom embed Discord tetap sejajar."""
    w = d.astimezone(WIB)
    return f"{w.day:02d} {BULAN[w.month - 1]} · {w:%H:%M}"


def fmt_val(ev, key):
    v = ev.get(key)
    if v is None:
        return "–"
    s = f"{v:,.2f}".rstrip("0").rstrip(".") + (ev.get("scale") or "")
    unit = ev.get("unit") or ""
    return s + "%" if unit == "%" else (f"{s} {unit}".strip())


def series_key(ev):
    return ev.get("ticker") or f"{ev.get('country')}|{ev.get('indicator') or ev.get('title')}"


_FUTURE = None


def future_events(now):
    """Kalender 100 hari ke depan, diambil SEKALI per run dan hanya kalau ada rilis yang dikirim."""
    global _FUTURE
    if _FUTURE is None:
        try:
            _FUTURE = fetch_events(now, back_days=0, fwd_days=100)
        except Exception as e:
            log.warning("Gagal ambil kalender jangka panjang: %s", e)
            _FUTURE = []
    return _FUTURE


def next_release(ev, events, now):
    k = series_key(ev)
    events = events + future_events(now)
    future = sorted((parse_dt(e["date"]) for e in events
                     if series_key(e) == k and e["id"] != ev["id"] and parse_dt(e["date"]) > now))
    return fmt_wib(future[0]) if future else "belum ada di kalender TradingView (cek berkala)"


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(st):
    DATA.mkdir(exist_ok=True)
    for k in ("posted", "reminded"):  # batasi ukuran
        st[k] = st.get(k, [])[-3000:]
    STATE_FILE.write_text(json.dumps(st, indent=1), encoding="utf-8")


def discord_file(content, nama, data, mime="application/pdf", webhook=None):
    """Kirim satu file (mis. PDF) dengan teks pengantar."""
    url = webhook or WEBHOOK
    body = {"content": content, "username": "Macro Calendar Bot"}
    if DRY_RUN or not url:
        print(content)
        Path("/tmp", nama).write_bytes(data)
        log.info("DRY RUN: file disimpan ke /tmp/%s", nama)
        return
    for _ in range(3):
        r = requests.post(url, timeout=90, data={"payload_json": json.dumps(body)},
                          files={"files[0]": (nama, data, mime)})
        if r.status_code == 429:
            time.sleep(float(r.json().get("retry_after", 2)))
            continue
        if r.status_code >= 400:
            log.warning("Discord menolak file: HTTP %s", r.status_code)
        r.raise_for_status()
        log.info("Discord menerima file %s (HTTP %s)", nama, r.status_code)
        return


def discord(embeds, content=None, png=None, webhook=None):
    url = webhook or WEBHOOK
    for i in range(0, len(embeds), 10):  # max 10 embed per pesan
        body = {"embeds": embeds[i:i + 10], "username": "Macro Calendar Bot"}
        if content and i == 0:
            body["content"] = content
        if DRY_RUN or not url:
            print(json.dumps(body, indent=2, ensure_ascii=False))
            if png:
                Path("/tmp/chart_preview.png").write_bytes(png)
            continue
        for _ in range(3):
            if png and i == 0:  # kirim gambar grafik sebagai lampiran
                r = requests.post(url, timeout=60,
                                  data={"payload_json": json.dumps(body)},
                                  files={"files[0]": ("chart.png", png, "image/png")})
            else:
                r = requests.post(url, json=body, timeout=30)
            if r.status_code == 429:
                time.sleep(float(r.json().get("retry_after", 2)))
                continue
            if r.status_code >= 400:
                log.warning("Discord menolak pesan: HTTP %s", r.status_code)
            r.raise_for_status()
            log.info("Discord menerima pesan (HTTP %s)", r.status_code)
            break
        time.sleep(1)


# ---------------------------------------------------------------- ambil data
def fetch_events(now, back_days=2, fwd_days=2, countries=None):
    """Default rentang pendek (±2 hari) supaya tiap run ringan."""
    params = {
        "from": (now - dt.timedelta(days=back_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "to": (now + dt.timedelta(days=fwd_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "countries": countries or COUNTRIES,
    }
    r = requests.get(TV_URL, params=params, headers=TV_HEADERS, timeout=30)
    r.raise_for_status()
    j = r.json()
    events = j.get("result", j) if isinstance(j, dict) else j
    for e in events:
        e["id"] = str(e.get("id"))
    return events


# ---------------------------------------------------------------- pesan
_HISTORY = None


def history_events(now):
    """Riwayat 400 hari semua negara, diambil sekali per run (hanya kalau ada rilis)."""
    global _HISTORY
    if _HISTORY is None:
        try:
            _HISTORY = fetch_events(now, back_days=400, fwd_days=0)
        except Exception as e:
            log.warning("Riwayat untuk grafik gagal diambil: %s", e)
            _HISTORY = []
    return _HISTORY


def _smooth_curve(xs, ys, n=200):
    """Kurva mulus yang tetap lewat tiap actual. PCHIP, jadi tidak menyimpang di puncak/dasar."""
    import numpy as np
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]
    keep = np.concatenate([[True], np.diff(xs) > 0])
    xs, ys = xs[keep], ys[keep]
    if len(xs) < 3:
        return xs, ys
    h = np.diff(xs)
    delta = np.diff(ys) / h
    m = np.zeros(len(ys))
    m[0] = delta[0]
    m[-1] = delta[-1]
    for i in range(1, len(ys) - 1):
        if delta[i - 1] == 0 or delta[i] == 0 or delta[i - 1] * delta[i] < 0:
            m[i] = 0.0
        else:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
    for i in range(len(delta)):
        if delta[i] == 0:
            m[i] = 0.0
            m[i + 1] = 0.0
            continue
        a = m[i] / delta[i]
        b = m[i + 1] / delta[i]
        hyp = a * a + b * b
        if hyp > 9:
            scale = 3 / np.sqrt(hyp)
            m[i] = scale * a * delta[i]
            m[i + 1] = scale * b * delta[i]
    grid = np.linspace(xs[0], xs[-1], n)
    seg = np.clip(np.searchsorted(xs, grid, side="right") - 1, 0, len(ys) - 2)
    out = np.empty_like(grid)
    for i in range(len(ys) - 1):
        mask = seg == i
        if not np.any(mask):
            continue
        t = (grid[mask] - xs[i]) / h[i]
        t2, t3 = t * t, t * t * t
        out[mask] = ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * m[i]
                     + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h[i] * m[i + 1])
    return grid, out


def _extreme_index(vals, when, want_max):
    best = 0
    for i in range(1, len(vals)):
        higher = vals[i] > vals[best] if want_max else vals[i] < vals[best]
        later_tie = vals[i] == vals[best] and when[i] > when[best]
        if higher or later_tie:
            best = i
    return best


def _overlap(a, b, pad=3):
    return not (a.x1 + pad < b.x0 or b.x1 + pad < a.x0 or a.y1 + pad < b.y0 or b.y1 + pad < a.y0)


def _place_note(ax, fig, xy, text, offsets, occupied, **style):
    """Coba beberapa posisi sampai label tidak menimpa label lain. Kalau sempit, tetap tempel."""
    renderer = fig.canvas.get_renderer()
    fallback = None
    for dx, dy in offsets:
        note = ax.annotate(text, xy, xytext=(dx, dy), textcoords="offset points", **style)
        fig.canvas.draw()
        box = note.get_window_extent(renderer).expanded(1.04, 1.12)
        if fallback is None:
            fallback = (note, box)
        if any(_overlap(box, old) for old in occupied):
            if fallback[0] is not note:
                note.remove()
            continue
        if fallback[0] is not note:
            fallback[0].remove()
        occupied.append(box)
        return note
    if fallback:
        occupied.append(fallback[1])
        return fallback[0]
    return None


_SERIES = {}


_RIWAYAT_NEGARA = {}   # negara -> (hari yang sudah diambil, {id: event})


def _riwayat_negara(country, now, days):
    """Semua rilis satu negara `days` hari ke belakang. Kalender TradingView dipotong 2000 event per
    panggilan, jadi diambil per potongan 45 hari. Disimpan supaya tiap seri tidak mengambil ulang."""
    punya, isi = _RIWAYAT_NEGARA.get(country, (0, {}))
    if punya >= days:
        return isi.values()
    end = now
    for _ in range(days // 45 + 2):
        try:
            batch = fetch_events(end, back_days=45, fwd_days=0, countries=country or None)
        except Exception as e:
            log.warning("Riwayat %s gagal diambil: %s", country, e)
            break
        if not batch:
            break
        for e in batch:
            if e.get("actual") is not None:
                isi[e["id"]] = e
        oldest = min(parse_dt(e["date"]) for e in batch)
        nxt = oldest - dt.timedelta(hours=1)
        if nxt >= end or (now - nxt).days > days:
            break
        end = nxt
    _RIWAYAT_NEGARA[country] = (days, isi)
    return isi.values()


def series_history(ev, now, days=760):
    """Semua rilis seri ini (punya actual) ±2 tahun terakhir, urut waktu, berakhir di ev."""
    k = series_key(ev)
    when = parse_dt(ev["date"])
    hist = sorted((e for e in _riwayat_negara(ev.get("country"), now, days)
                   if series_key(e) == k and e["id"] != ev["id"] and parse_dt(e["date"]) < when),
                  key=lambda e: e["date"])
    return hist + [ev]


def chart_points(ev, now, months=12):
    """Satu angka per bulan (rilis terakhir di bulan itu) untuk grafik."""
    by_month = {}
    for e in series_history(ev, now):
        when = parse_dt(e["date"]).astimezone(WIB)
        key = (when.year, when.month)
        if key not in by_month or e["date"] >= by_month[key]["date"]:
            by_month[key] = e
    return sorted(by_month.values(), key=lambda e: e["date"])[-months:]


def _data_month(e):
    """(tahun, bulan) periode data rilis ini; kalau periodenya bukan bulan, pakai bulan rilis."""
    per = narasi.periode(e)
    for i, name in enumerate(narasi.BULAN, 1):
        if per.startswith(name + " "):
            return int(per.split()[-1]), i
    w = parse_dt(e["date"]).astimezone(WIB)
    return w.year, w.month


def make_chart(ev, now):
    """Garis actual yang halus, satu titik berlabel per bulan, plus puncak dan dasar."""
    try:
        import io as _io
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
    except ImportError:
        log.warning("matplotlib belum terpasang, grafik dilewati")
        return None

    pts = chart_points(ev, now, months=12)
    if len(pts) < 3:
        return None
    x = [parse_dt(e["date"]).astimezone(WIB) for e in pts]
    act = [float(e["actual"]) for e in pts]
    fc = [e.get("forecast") for e in pts]
    suffix = (ev.get("scale") or "") + ("%" if ev.get("unit") == "%" else "")
    dec = narasi._desimal(ev)
    months = [_data_month(e) for e in pts]   # label = bulan data, sama dengan narasi
    news = narasi.kabar(ev)
    if news == "good":
        line_color, fill_color = MOVE_GOOD, "#E3F5EA"
    elif news == "bad":
        line_color, fill_color = MOVE_BAD, BRAND_SOFT
    else:
        line_color, fill_color = MOVE_NEUTRAL, "#EEF0F2"

    fig, ax = plt.subplots(figsize=(11.4, 5.6), dpi=140)
    fig.patch.set_facecolor("white")
    xs = mdates.date2num(x)
    smooth_x, smooth_y = _smooth_curve(xs, act, n=480)
    smooth_when = mdates.num2date(smooth_x, tz=WIB)
    floor = min(act + [v for v in fc if v is not None])
    ax.fill_between(smooth_when, smooth_y, floor, color=fill_color, alpha=0.55, zorder=1)
    ax.plot(smooth_when, smooth_y, color=line_color, lw=2.8, zorder=3, label="Actual",
            solid_capstyle="round", solid_joinstyle="round")
    ax.plot(x, act, linestyle="none", marker="o", ms=7, color=line_color,
            markeredgecolor="white", markeredgewidth=1.4, zorder=5)
    fx = [(a, b) for a, b in zip(x, fc) if b is not None]
    if len(fx) >= 2:
        fxs = mdates.date2num([a for a, _ in fx])
        fys = [b for _, b in fx]
        sg, sy = _smooth_curve(fxs, fys, n=360)
        ax.plot(mdates.num2date(sg, tz=WIB), sy, color="#4A4A4A", lw=1.5,
                ls=(0, (5, 3)), zorder=2, label="Forecast")
    span = max(act) - min(act) or 1.0
    ax.set_ylim(min(act) - span * 0.42, max(act) + span * 0.55)
    ax.set_xlim(xs[0] - 12, xs[-1] + 12)

    peak_i = _extreme_index(act, x, True)
    trough_i = _extreme_index(act, x, False)
    show_marks = act[peak_i] != act[trough_i]
    occupied = []
    fig.canvas.draw()
    value_style = dict(
        ha="center", fontsize=8, color=BRAND_DARK, fontweight="bold", zorder=7, clip_on=False,
        bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.92},
    )
    for i, (when, val) in enumerate(zip(x, act)):
        above = True
        if 0 < i < len(act) - 1:
            above = val >= act[i - 1]
        offsets = []
        for dy in ((14, 28, 42, -16, -30, -44) if above else (-16, -30, -44, 14, 28, 42)):
            for dx in (0, 16, -16, 32, -32):
                offsets.append((dx, dy))
        _place_note(ax, fig, (when, val), f"{val:,.{dec}f}{suffix}", offsets, occupied, **value_style)
    if show_marks:
        for idx, kind, prefer in ((peak_i, "Puncak", 1), (trough_i, "Dasar", -1)):
            when = x[idx]
            yy, mm = months[idx]
            label = f"{kind} {BULAN[mm - 1]} {yy}"
            dx0 = 36 if idx < len(act) - 2 else -46
            offsets = [(dx0, 18 * prefer), (-dx0, 18 * prefer), (dx0, 34 * prefer),
                       (0, 36 * prefer), (dx0, -22 * prefer)]
            _place_note(
                ax, fig, (when, act[idx]), label, offsets, occupied,
                ha="left" if dx0 > 0 else "right", fontsize=8.5, color=BRAND_DARK,
                fontweight="bold", zorder=8, clip_on=False,
                bbox={"boxstyle": "round,pad=0.25", "fc": "#FFF8F8" if kind == "Puncak" else "#F4F7FB",
                      "ec": "#E4C6CB" if kind == "Puncak" else "#D5DEE8", "lw": 0.6},
            )

    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#BDBDBD")
    ax.grid(axis="y", color=BRAND_GRID, lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{BULAN[m - 1]}\n{y}" for y, m in months], fontsize=8, color="#555555")
    ax.tick_params(axis="x", length=0, pad=4)
    ax.tick_params(axis="y", colors="#666666", labelsize=9, length=0)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.{dec}f}{suffix}"))
    fig.text(0.06, 0.955, ev["title"], fontsize=15, fontweight="bold", color=BRAND_DARK)
    fig.text(0.06, 0.915, f"{ev.get('country')} · {len(pts)} rilis terakhir, label = periode data · sumber: TradingView",
             fontsize=9, color="#777777")
    ax.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=BRAND_DARK)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.84, bottom=0.16)
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def release_embed(ev, events, now):
    """Satu embed per rilis: baris perbandingan, narasi per indikator, angka, dan jadwal berikutnya.
    Garis kiri hijau/merah = baik/buruk bagi ekonomi indikator itu; level dampak tampil sebagai teks."""
    level, _ = classify(ev)
    nxt = next_release(ev, events, now)
    n = narasi.susun(ev, series_history(ev, now))
    desc = f"**{n['banding']}**"
    if n["teks"]:
        desc += f"\n{n['teks']}"
    title = f"{FLAGS.get(ev['country'], ev['country'])} {ev['title']}"
    per = narasi.periode(ev)
    if per:
        title += f" ({per})"
    embed = {
        "title": title[:250],
        "color": EMBED_COLOR.get(n["kabar"], EMBED_COLOR["neutral"]),
        "description": desc[:4000],
        "fields": [
            {"name": "Actual", "value": f"**{narasi.nilai(ev, ev.get('actual'))}**", "inline": True},
            {"name": "Proyeksi", "value": narasi.nilai(ev, ev.get("forecast")), "inline": True},
            {"name": "Previous", "value": narasi.nilai(ev, ev.get("previous")), "inline": True},
            {"name": "Dampak", "value": level, "inline": True},
            {"name": "Next update", "value": nxt, "inline": True},
        ],
        "footer": {"text": " · ".join(x for x in [
            f"Rilis {_short_wib(parse_dt(ev['date']))}",
            f"Sumber: {narasi.sumber_singkat(ev)} via TradingView" if narasi.sumber_singkat(ev)
            else "Sumber: TradingView",
            "bukan rekomendasi investasi"] if x)},
    }
    log.info("Narasi %s %s [%s, %s]: %s | %s", ev.get("country"), ev.get("title"), n["profil"],
             n["kabar"], n["banding"], n["teks"])
    return embed


def preview_embed(evs, title, color, today=None):
    lines = []
    for ev in evs:
        level, _ = classify(ev)
        t = parse_dt(ev["date"]).astimezone(WIB)
        stamp = f"{t:%H:%M}"
        if today is not None and t.date() != today:
            stamp = f"{t.day:02d} {BULAN[t.month - 1]} {t:%H:%M}"
        lines.append(f"`{stamp}` {LEVEL_STYLE[level][0]} {FLAGS.get(ev['country'], ev['country'])} "
                     f"**{ev['title']}** — F: {fmt_val(ev, 'forecast')} | P: {fmt_val(ev, 'previous')}")
    return {"title": title, "color": color,
            "description": "\n".join(lines)[:4000] or "Tidak ada rilis penting.",
            "footer": {"text": "🔴 Tinggi · 🟠 Sedang · F = Forecast/Konsensus · P = Previous"}}


def _on_daily_slate(ev, today):
    """Rilis hari ini, plus besok pagi sebelum jam kirim jadwal (07:00 WIB)."""
    when = parse_dt(ev["date"]).astimezone(WIB)
    if when.date() == today:
        return True
    tomorrow = today + dt.timedelta(days=1)
    return when.date() == tomorrow and when.hour < PREVIEW_HOUR


def daily_preview_embeds(events, now):
    events = [e for e in events if not beku(e)]
    """Satu pesan: jadwal hari ini. Senin menambah ringkasan TINGGI seminggu di pesan yang sama."""
    today = now.astimezone(WIB).date()
    todays = sorted(
        (e for e in events if _on_daily_slate(e, today) and LEVEL_RANK[classify(e)[0]] >= 1),
        key=lambda e: e["date"],
    )
    embeds = [preview_embed(
        todays,
        f"📅 Jadwal rilis hari ini · {fmt_wib(now).split(' ', 1)[1][:11]}",
        0x3498DB,
        today=today,
    )]
    embeds[0]["footer"]["text"] += " · besok pagi sebelum 07:00 WIB masuk jadwal hari sebelumnya"
    if today.weekday() == 0:
        week = sorted((e for e in events
                       if 0 <= (parse_dt(e["date"]).astimezone(WIB).date() - today).days < 7
                       and classify(e)[0] == "TINGGI"), key=lambda e: e["date"])
        emb = preview_embed(week, "🗓️ Event berdampak TINGGI minggu ini", 0x9B59B6)
        dated = []
        for e, line in zip(week, emb["description"].split("\n")):
            w = parse_dt(e["date"]).astimezone(WIB)
            dated.append(f"{HARI[w.weekday()]}, {w.day:02d} {BULAN[w.month - 1]} · {line}")
        emb["description"] = "\n".join(dated) if dated else emb["description"]
        embeds.append(emb)
    return embeds


def kirim_jadwal(embeds):
    """Jadwal ke webhook jadwal. Bila secret kosong atau webhook-nya ditolak Discord, kirim ke webhook utama
    supaya jadwal tidak hilang."""
    if not os.getenv("DISCORD_WEBHOOK_JADWAL"):
        log.warning("Secret DISCORD_WEBHOOK_JADWAL kosong: jadwal dikirim ke webhook utama")
        discord(embeds)
        return
    try:
        discord(embeds, webhook=WEBHOOK_JADWAL)
    except requests.HTTPError as e:
        log.warning("Webhook jadwal ditolak Discord (%s): jadwal dikirim ke webhook utama",
                    e.response.status_code if e.response is not None else e)
        discord(embeds)


def send_daily_preview(now):
    events = fetch_events(now, back_days=1, fwd_days=7)
    kirim_jadwal(daily_preview_embeds(events, now))
    if not DRY_RUN:
        st = load_state()
        st["preview_date"] = str(now.astimezone(WIB).date())
        save_state(st)
    log.info("Jadwal harian terkirim (%d bagian)", len(embeds))


# ---------------------------------------------------------------- PDF Economic Update
def layak_kirim(ev):
    """Masuk PDF Discord: tepat daftar Pertahankan (bila ada), selain itu level >= MIN_ALERT dan tidak dibekukan."""
    if not beku(ev) and (PERTAHANKAN or LEVEL_RANK[classify(ev)[0]] >= LEVEL_RANK.get(MIN_ALERT, 1)):
        return True
    return False


def _hari_tgl(t):
    w = t.astimezone(WIB)
    return f"{HARI[w.weekday()]}, {w.day} {BULAN[w.month - 1]} {w.year} · {w:%H:%M} WIB"


def _paket(evs, events, now):
    return [{"event": e, "riwayat": series_history(e, now), "berikut": next_release(e, events, now)}
            for e in sorted(evs, key=lambda e: (-LEVEL_RANK[classify(e)[0]], e.get("country") != "ID",
                                                 e.get("title") or ""))]


def _tgl(d):
    return f"{d.day} {narasi.BULAN[d.month - 1]} {d.year}"


def kirim_pdf(evs, events, now, tes=False, nama=None, judul=None, teks=None, urut_jam=False):
    """Satu PDF Economic Update untuk `evs`. Tanpa `nama`: PDF satu jam rilis (nama dari indikator).
    `judul` = teks tanggal di header; `teks` = pengantar pesan Discord. True bila terkirim."""
    import tempfile
    import laporan_pdf
    try:
        urut = (lambda e: (e["date"], -LEVEL_RANK[classify(e)[0]])) if urut_jam else \
            (lambda e: (-LEVEL_RANK[classify(e)[0]], e.get("country") != "ID", e.get("title") or ""))
        paket = [{"event": e, "riwayat": series_history(e, now), "berikut": next_release(e, events, now)}
                 for e in sorted(evs, key=urut)]
        if not nama:
            nama = laporan_pdf.nama_file(paket)
            teks = (f"📄 **Economic Update** · {_hari_tgl(parse_dt(paket[0]['event']['date']))}\n"
                    + "\n".join(f"{FLAGS.get(it['event'].get('country'), '')} {it['event'].get('title')}"
                                for it in paket))
        if tes:
            teks = "🧪 TES · " + teks
        with tempfile.TemporaryDirectory() as tmp:
            path = laporan_pdf.buat_pdf(paket, Path(tmp) / nama, tanggal=judul)
            discord_file(teks, nama, path.read_bytes())
        return True
    except Exception as e:
        log.exception("PDF gagal dibuat/dikirim (%s): %s", ", ".join(x.get("title", "") for x in evs), e)
        return False


def _daftar_rilis(evs):
    return "\n".join(f"{FLAGS.get(e.get('country'), '')} {e.get('title')}" for e in sorted(evs, key=lambda e: e["date"]))


def kirim_harian(now, tes=False):
    """PDF harian pukul 20:00 WIB: rilis sejak 20:00 kemarin sampai sebelum 20:00 hari ini. Rilis pukul 20:00
    ke atas masuk PDF hari berikutnya."""
    hari = now.astimezone(WIB).date()
    akhir = dt.datetime(hari.year, hari.month, hari.day, HARIAN_HOUR, tzinfo=WIB)
    mulai = akhir - dt.timedelta(days=1)
    events = fetch_events(now, back_days=2, fwd_days=40)
    evs = [e for e in events if e.get("actual") is not None and layak_kirim(e) and mulai <= parse_dt(e["date"]) < akhir]
    if tes and os.getenv("TEST_SATU") == "1":
        evs = evs[:1]                       # uji jalur satu indikator
    if not evs:
        log.info("PDF harian %s: tidak ada rilis", hari)
        return True
    if len(evs) == 1:
        # hanya satu indikator: tidak dibuat PDF, cukup pesan highlight (grafik + narasi) di Discord
        log.info("Harian %s: hanya 1 indikator (%s), dikirim sebagai pesan highlight", hari, evs[0].get("title"))
        kirim_embed(evs[0], events, now, tes=tes)
        return True
    log.info("PDF harian %s: %d rilis", hari, len(evs))
    nama = f"Economic Update Daily {hari.day} {BULAN[hari.month - 1]} {hari.year}.pdf"
    teks = f"📄 **Economic Update Daily** · {_tgl(hari)}\n{_daftar_rilis(evs)}"
    return kirim_pdf(evs, events, now, tes=tes, nama=nama, judul=_tgl(hari), teks=teks, urut_jam=True)


def _bulan_lalu(now):
    hari = now.astimezone(WIB).date()
    akhir = hari.replace(day=1) - dt.timedelta(days=1)
    return akhir.replace(day=1), akhir


def _ambil_rentang(now, mulai, akhir):
    """Semua event antara dua tanggal WIB, diambil per potongan supaya tidak terpotong batas 2000 event."""
    hasil, ujung = {}, dt.datetime(akhir.year, akhir.month, akhir.day, 23, 59, tzinfo=WIB).astimezone(dt.timezone.utc)
    awal = dt.datetime(mulai.year, mulai.month, mulai.day, tzinfo=WIB).astimezone(dt.timezone.utc)
    while ujung > awal:
        for e in fetch_events(ujung, back_days=10, fwd_days=0):
            hasil[e["id"]] = e
        ujung -= dt.timedelta(days=10)
    return [e for e in hasil.values() if mulai <= parse_dt(e["date"]).astimezone(WIB).date() <= akhir]


def kirim_bulanan(now, tes=False):
    """Rekap bulanan tanggal 1: bulan lalu, tiga PDF (Indonesia, Amerika Serikat, negara lain digabung).
    Satu seri cukup rilis terakhirnya di bulan itu."""
    mulai, akhir = _bulan_lalu(now)
    semua = [e for e in _ambil_rentang(now, mulai, akhir) if e.get("actual") is not None and layak_kirim(e)]
    terakhir = {}
    for e in sorted(semua, key=lambda e: e["date"]):
        terakhir[(e.get("country"), narasi_judul(e))] = e
    evs = list(terakhir.values())
    events = evs + fetch_events(now, back_days=1, fwd_days=40)
    bln = f"{narasi.BULAN[mulai.month - 1]} {mulai.year}"
    ok = True
    for label, nama_f, cocok in (("Indonesia", "Indonesia", lambda c: c == "ID"),
                                  ("Amerika Serikat", "US", lambda c: c == "US"),
                                  ("Global", "Global", lambda c: c not in ("ID", "US"))):
        grup = [e for e in evs if cocok(e.get("country"))]
        if not grup:
            continue
        log.info("Rekap bulanan %s %s: %d indikator", label, bln, len(grup))
        nama = f"Economic Update Monthly {nama_f} {BULAN[mulai.month - 1]} {mulai.year}.pdf"
        teks = f"📄 **Economic Update Monthly · {label}** · {bln}\n{len(grup)} indikator"
        ok = kirim_pdf(grup, events, now, tes=tes, nama=nama, judul=bln, teks=teks, urut_jam=label == "Global") and ok
    return ok


def narasi_judul(e):
    return judul_dasar(e.get("title"))


def _minggu_lalu(now):
    """(Senin, Minggu) minggu kalender sebelumnya, tanggal WIB."""
    hari_ini = now.astimezone(WIB).date()
    senin = hari_ini - dt.timedelta(days=hari_ini.weekday() + 7)
    return senin, senin + dt.timedelta(days=6)


def kirim_rekap(now, tes=False):
    senin, minggu = _minggu_lalu(now)
    events = fetch_events(now, back_days=(now.astimezone(WIB).date() - senin).days + 1, fwd_days=40)
    evs = [e for e in events if e.get("actual") is not None and layak_kirim(e)
           and senin <= parse_dt(e["date"]).astimezone(WIB).date() <= minggu]
    if not evs:
        log.info("Rekap mingguan: tidak ada rilis %s s/d %s", senin, minggu)
        return True
    log.info("Rekap mingguan %s s/d %s: %d rilis", senin, minggu, len(evs))
    m, s_ = senin, minggu
    rentang = (f"{m.day}-{s_.day} {BULAN[s_.month - 1]}" if m.month == s_.month else
               f"{m.day} {BULAN[m.month - 1]}-{s_.day} {BULAN[s_.month - 1]}")
    judul = (f"{m.day} – {s_.day} {narasi.BULAN[s_.month - 1]} {s_.year}" if m.month == s_.month else
             f"{m.day} {narasi.BULAN[m.month - 1]} – {s_.day} {narasi.BULAN[s_.month - 1]} {s_.year}")
    return kirim_pdf(evs, events, now, tes=tes, nama=f"Economic Update Weekly {rentang} {s_.year}.pdf", judul=judul,
                     teks=f"📄 **Economic Update Weekly** · {judul}\n{len(evs)} rilis minggu lalu", urut_jam=True)


# ---------------------------------------------------------------- Google Sheets
def sheet_name(ev):
    name = f"{ev.get('country')} - {ev.get('title')}"
    for ch in '[]:*?/\\':
        name = name.replace(ch, " ")
    return name[:95]


MONTHS_EN = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def data_month(ev):
    """Bulan periode data (bukan tanggal rilis), format YYYY-MM-01."""
    ref = ev.get("referenceDate")
    if ref:
        try:
            d = parse_dt(ref)
            return f"{d.year:04d}-{d.month:02d}-01"
        except ValueError:
            pass
    rel = parse_dt(ev["date"]).astimezone(WIB)
    per = (ev.get("period") or "").strip().lower()
    month = MONTHS_EN.get(per[:3])
    if per.startswith("q") and per[1:2].isdigit():
        month = int(per[1]) * 3                       # Q2 -> Jun
    if month:
        year = rel.year - 1 if month > rel.month else rel.year
        return f"{year:04d}-{month:02d}-01"
    return f"{rel.year:04d}-{rel.month:02d}-01"     # fallback: bulan rilis


def sheet_row(ev):
    _, diff, _ = surprise(ev)
    unit = (ev.get("scale") or "") + (ev.get("unit") or "")
    return {
        "sheet": sheet_name(ev), "id": ev["id"], "month": data_month(ev), "source": "TradingView",
        "date": parse_dt(ev["date"]).astimezone(WIB).isoformat(),
        "period": ev.get("period") or "", "actual": ev.get("actual"),
        "forecast": ev.get("forecast"), "previous": ev.get("previous"),
        "surprise": None if diff is None else round(diff, 4), "unit": unit,
        "impact": classify(ev)[0], "country": ev.get("country"), "title": ev.get("title"),
    }


CHART_SMOOTH = 3  # rata-rata bergerak 3 rilis: garis Sheets yang lebih halus


def _is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _month_key(row):
    month = row.get("month") or ""
    return month[:7] if len(month) >= 7 else ""


def _dedupe_months(rows):
    """Satu actual per bulan. Kalau bentrok, tanggal yang lebih baru menang."""
    best = {}
    for row in rows:
        key = _month_key(row)
        if not key or not _is_num(row.get("actual")):
            continue
        prev = best.get(key)
        if prev is None or (row.get("date") or "") >= (prev.get("date") or ""):
            best[key] = row
    return [best[k] for k in sorted(best)]


def _fmt_marker_num(value):
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def _extreme_label(kind, month, value, series):
    if not month or value is None:
        return ""
    unit = ""
    for row in series:
        if _month_key(row) == month:
            unit = row.get("unit") or ""
            break
    year, mon = int(month[:4]), int(month[5:7])
    return f"{kind} {BULAN[mon - 1]} {year} ({_fmt_marker_num(value)}{unit})"


def _chart_stats(series):
    months, vals = [], []
    for row in series:
        months.append(_month_key(row))
        vals.append(float(row["actual"]))
    smooth = {}
    for i, month in enumerate(months):
        if i + 1 >= CHART_SMOOTH:
            window = vals[i + 1 - CHART_SMOOTH:i + 1]
            smooth[month] = round(sum(window) / CHART_SMOOTH, 4)
    peak_month = trough_month = None
    peak_value = trough_value = None
    if len(vals) >= CHART_SMOOTH and max(vals) != min(vals):
        peak_i = trough_i = 0
        for i in range(1, len(vals)):
            if vals[i] > vals[peak_i] or (vals[i] == vals[peak_i] and months[i] > months[peak_i]):
                peak_i = i
            if vals[i] < vals[trough_i] or (vals[i] == vals[trough_i] and months[i] > months[trough_i]):
                trough_i = i
        peak_month, peak_value = months[peak_i], vals[peak_i]
        trough_month, trough_value = months[trough_i], vals[trough_i]
    return {
        "smooth": smooth,
        "peak_month": peak_month, "peak_value": peak_value,
        "trough_month": trough_month, "trough_value": trough_value,
        "peak_label": _extreme_label("Puncak", peak_month, peak_value, series),
        "trough_label": _extreme_label("Dasar", trough_month, trough_value, series),
    }


def _history_rows_for_sheet(sheet, now):
    out = []
    try:
        events = history_events(now)
    except Exception as e:
        log.warning("Riwayat grafik Sheets gagal: %s", e)
        return out
    for ev in events:
        if ev.get("actual") is None:
            continue
        try:
            if sheet_name(ev) != sheet:
                continue
            out.append(sheet_row(ev))
        except Exception:
            continue
    return out


def _chart_series(sheet, batch, now):
    months = {_month_key(row) for row in batch if _is_num(row.get("actual")) and _month_key(row)}
    # Backfill panjang sudah berisi seri lengkap. Satu rilis baru butuh riwayat.
    if len(months) >= CHART_SMOOTH or now is None:
        return _dedupe_months(batch)
    return _dedupe_months(_history_rows_for_sheet(sheet, now) + batch)


def _stamp_chart(row, stats):
    month = _month_key(row)
    row["actual_smooth"] = stats["smooth"].get(month)
    is_peak = bool(month and month == stats["peak_month"])
    is_trough = bool(month and month == stats["trough_month"])
    if is_peak and is_trough:
        is_peak = is_trough = False
    row["is_peak"] = is_peak
    row["is_trough"] = is_trough
    row["peak_month"] = stats["peak_month"] or ""
    row["peak_value"] = stats["peak_value"]
    row["trough_month"] = stats["trough_month"] or ""
    row["trough_value"] = stats["trough_value"]
    row["peak_label"] = stats["peak_label"]
    row["trough_label"] = stats["trough_label"]
    row["marker_label"] = stats["peak_label"] if is_peak else (stats["trough_label"] if is_trough else "")


def annotate_chart_rows(rows, now=None):
    """Kolom untuk grafik Google Sheets. Chart-nya sendiri digambar Apps Script di luar repo.

    actual_smooth = rata-rata bergerak 3 rilis (kosong sebelum ada 3 titik).
    is_peak / is_trough menandai bulan tertinggi / terendah pada seri yang terlihat
    (minimal 3 bulan, dan nilainya tidak datar). peak_label dan trough_label ikut
    di setiap baris supaya rilis baru bisa menandai bulan lama yang sudah ada di Sheet.
    """
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(row.get("sheet") or "", []).append(i)
    for sheet, idxs in groups.items():
        batch = [rows[i] for i in idxs]
        stats = _chart_stats(_chart_series(sheet, batch, now))
        for i in idxs:
            _stamp_chart(rows[i], stats)
    return rows


def push_sheets(rows, now=None):
    """Kirim baris ke Apps Script (per 150 baris). Return True kalau semua sukses."""
    if not rows:
        return True
    rows = [dict(row) for row in rows]
    try:
        annotate_chart_rows(rows, now)
    except Exception as e:
        log.warning("Anotasi grafik Sheets gagal, data tetap dikirim: %s", e)
    if DRY_RUN:
        print(f"[SHEETS] {len(rows)} baris, contoh:", json.dumps(rows[0], ensure_ascii=False))
        return True
    for i in range(0, len(rows), 150):
        try:
            r = requests.post(SHEETS_URL, json={"token": SHEETS_TOKEN, "rows": rows[i:i + 150]},
                              timeout=150)
            res = r.json()
            if not res.get("ok"):
                log.warning("Google Sheets menolak: %s", res.get("error"))
                return False
            log.info("Google Sheets: +%s baris", res.get("added"))
        except Exception as e:
            log.warning("Google Sheets gagal: %s", e)
            return False
    return True


def fetch_history(now, days):
    """Ambil riwayat panjang dalam potongan 60 hari (lebih aman untuk endpoint)."""
    out, seen = [], set()
    for start in range(days, 0, -60):
        end_ago = max(start - 60, 0)
        chunk_now = now - dt.timedelta(days=end_ago)
        try:
            for e in fetch_events(chunk_now, back_days=start - end_ago, fwd_days=0):
                if e["id"] not in seen:
                    seen.add(e["id"])
                    out.append(e)
        except Exception as e:
            log.warning("Riwayat %d-%d hari lalu gagal: %s", start, end_ago, e)
        time.sleep(0.4)
    return sorted(out, key=lambda e: e["date"])


# ---------------------------------------------------------------- sumber cadangan
# Dipakai HANYA untuk mengisi bulan yang tidak ada di TradingView (tanpa API key).
# (negara, kata wajib di judul, kata terlarang, sumber, kode seri, transformasi, judul sheet bila belum ada)
FALLBACKS = [
    ("US", ["fed interest rate decision"], [], "FRED", "DFEDTARU", "last", "Fed Interest Rate Decision"),
    ("US", ["inflation rate", "yoy"], ["core"], "FRED", "CPIAUCSL", "yoy", "Inflation Rate YoY"),
    ("US", ["inflation rate", "mom"], ["core"], "FRED", "CPIAUCSL", "mom", "Inflation Rate MoM"),
    ("US", ["core inflation rate", "yoy"], [], "FRED", "CPILFESL", "yoy", "Core Inflation Rate YoY"),
    ("US", ["core inflation rate", "mom"], [], "FRED", "CPILFESL", "mom", "Core Inflation Rate MoM"),
    ("US", ["unemployment rate"], [], "FRED", "UNRATE", "last", "Unemployment Rate"),
    ("US", ["non farm payrolls"], [], "FRED", "PAYEMS", "diff", "Non Farm Payrolls"),
    ("US", ["pce price index", "yoy"], ["core"], "FRED", "PCEPI", "yoy", "PCE Price Index YoY"),
    ("US", ["core pce price index", "yoy"], [], "FRED", "PCEPILFE", "yoy", "Core PCE Price Index YoY"),
    ("US", ["retail sales", "mom"], ["ex "], "FRED", "RSAFS", "mom", "Retail Sales MoM"),
    ("US", ["gdp growth rate qoq"], [], "FRED", "A191RL1Q225SBEA", "quarter", "GDP Growth Rate QoQ"),
    ("ID", ["interest rate decision"], [], "BIS", "ID", "last", "Interest Rate Decision"),
    ("JP", ["boj interest rate decision"], [], "BIS", "JP", "last", "BoJ Interest Rate Decision"),
]
FALLBACK_HEADERS = {"User-Agent": "Mozilla/5.0 (EconOutlookBot/1.0; personal research)"}


def _csv_rows(url, params=None):
    import csv
    r = requests.get(url, params=params, headers=FALLBACK_HEADERS, timeout=60)
    r.raise_for_status()
    return list(csv.reader(r.text.splitlines()))


def fetch_fred_monthly(sid):
    """FRED CSV publik -> {YYYY-MM: nilai terakhir bulan itu}."""
    rows = _csv_rows("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": sid})
    out = {}
    for row in rows[1:]:
        try:
            out[row[0][:7]] = float(row[1])   # data harian: nilai terakhir di bulan itu menang
        except (ValueError, IndexError):
            continue
    return out


def fetch_bis_monthly(cc, start):
    """Suku bunga kebijakan BIS (WS_CBPOL) -> {YYYY-MM: nilai}."""
    urls = [f"https://stats.bis.org/api/v1/data/WS_CBPOL/M.{cc}/all",
            f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/M.{cc}"]
    for url in urls:
        try:
            rows = _csv_rows(url, {"format": "csv", "startPeriod": start})
            head = rows[0]
            ti, vi = head.index("TIME_PERIOD"), head.index("OBS_VALUE")
            return {r[ti][:7]: float(r[vi]) for r in rows[1:] if len(r) > vi and r[vi]}
        except Exception as e:
            log.warning("BIS %s gagal di %s: %s", cc, url, e)
    return {}


def _transform(levels, how):
    keys = sorted(levels)
    out = {}
    for i, k in enumerate(keys):
        v = levels[k]
        if how in ("last", "quarter"):
            out[k] = round(v, 2)
        elif how == "diff" and i >= 1:
            out[k] = round(v - levels[keys[i - 1]], 0)
        elif how == "mom" and i >= 1:
            out[k] = round((v / levels[keys[i - 1]] - 1) * 100, 1)
        elif how == "yoy" and i >= 12:
            out[k] = round((v / levels[keys[i - 12]] - 1) * 100, 1)
    if how == "quarter":  # FRED kuartal ditulis bulan awal (Apr) -> samakan dgn TradingView (Jun)
        shifted = {}
        for k, v in out.items():
            y, m = int(k[:4]), int(k[5:7]) + 2
            y, m = (y + 1, m - 12) if m > 12 else (y, m)
            shifted[f"{y:04d}-{m:02d}"] = v
        out = shifted
    return out


def add_fallbacks(groups, now, min_rank):
    """Lengkapi bulan yang kosong di TradingView dari FRED / BIS."""
    start = (now - dt.timedelta(days=BACKFILL_DAYS)).strftime("%Y-%m")
    end = now.astimezone(WIB).strftime("%Y-%m")
    cache = {}
    for country, need, avoid, src, sid, how, label in FALLBACKS:
        level = classify({"title": label, "country": country, "importance": 1})[0]
        if LEVEL_RANK[level] < min_rank:
            continue
        target = None
        for name, rows in groups.items():
            t = (rows[0].get("title") or "").lower()
            if (rows[0].get("country") == country and all(w in t for w in need)
                    and not any(w in t for w in avoid)):
                target = name
                break
        target = target or sheet_name({"country": country, "title": label})
        rows = groups.setdefault(target, [])
        have = {r["month"][:7] for r in rows}
        try:
            key = (src, sid)
            if key not in cache:
                cache[key] = fetch_fred_monthly(sid) if src == "FRED" else fetch_bis_monthly(sid, start)
            series = _transform(cache[key], how)
        except Exception as e:
            log.warning("Cadangan %s %s gagal: %s", src, sid, e)
            continue
        added = 0
        for month, val in series.items():
            if month < start or month > end or month in have:
                continue
            rows.append({
                "sheet": target, "id": f"{src}:{sid}:{month}", "month": f"{month}-01",
                "date": f"{month}-01T00:00:00+07:00", "period": "", "actual": val,
                "forecast": None, "previous": None, "surprise": None,
                "unit": "K" if how == "diff" else "%", "impact": level, "country": country,
                "title": rows[0]["title"] if rows and rows[0].get("title") else label,
                "source": f"{src} ({sid})",
            })
            added += 1
        if added:
            log.info("Cadangan %s %s: +%d bulan untuk %s", src, sid, added, target)


def backfill_sheets(st, now, min_rank, budget_s):
    """Isi riwayat dicicil per sheet sampai batas waktu, lanjut di run berikutnya."""
    t0 = time.time()
    hist = fetch_history(now, BACKFILL_DAYS)
    groups = {}
    for e in hist:
        if (e.get("actual") is not None and parse_dt(e["date"]) <= now
                and LEVEL_RANK[classify(e)[0]] >= min_rank):
            row = sheet_row(e)
            groups.setdefault(row["sheet"], []).append(row)
    add_fallbacks(groups, now, min_rank)
    done = set(st.get("backfill_done", []))
    todo = sorted(g for g in groups if g not in done and groups[g])
    log.info("Riwayat Google Sheets: %d sheet selesai, %d tersisa", len(done), len(todo))
    for name in todo:
        if time.time() - t0 > budget_s:
            break
        if not push_sheets(groups[name]):
            break
        done.add(name)
        st["backfill_done"] = sorted(done)
        save_state(st)  # simpan progres tiap sheet, aman kalau run terhenti
    if all(g in done for g in groups if groups[g]):
        st["sheets_backfilled"] = True
        st.pop("backfill_done", None)
        log.info("Riwayat Google Sheets lengkap")


# ---------------------------------------------------------------- mode tes
def _compact_title(title):
    return "".join((title or "").lower().replace("-", " ").split())


def _pick_test_event(done):
    """Rilis terakhir, atau yang judulnya cocok dengan TEST_MATCH. None kalau tidak ada."""
    if not TEST_MATCH:
        return done[-1]
    needle = _compact_title(TEST_MATCH)
    matched = [e for e in done if needle in _compact_title(e.get("title"))]
    if not matched:
        log.warning("TES: tidak ada rilis yang cocok dengan %s", TEST_MATCH)
        return None
    headline = [e for e in matched if "private" not in _compact_title(e.get("title"))]
    pool = headline or matched
    # Tanggal terbaru menang. Kalau sama, judul yang lebih pendek (headline, bukan "Private").
    pool.sort(key=lambda e: (e.get("date") or "", -len(e.get("title") or "")))
    return pool[-1]


def _catchup_actuals():
    raw = os.getenv("CATCHUP_ACTUALS", "").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    return {str(k): float(v) for k, v in data.items()}


def catchup_send(now):
    """Kirim id yang terlewat, sekali. Lewati yang sudah ada di posted. Tidak ke Sheets."""
    overrides = _catchup_actuals()
    ids = CATCHUP_IDS or list(overrides)
    evs = fetch_events(now, back_days=4, fwd_days=1)
    by_id = {e["id"]: e for e in evs}
    st = load_state()
    posted = set(str(x) for x in st.get("posted") or [])
    min_rank = LEVEL_RANK.get(MIN_ALERT, 1)
    for eid in ids:
        ev = by_id.get(str(eid))
        if ev is None:
            log.warning("CATCHUP: id %s tidak ketemu", eid)
            continue
        if str(eid) in posted:
            log.info("CATCHUP: %s %s sudah terkirim, dilewati", ev.get("country"), ev.get("title"))
            continue
        if ev.get("actual") is None and str(eid) in overrides:
            ev["actual"] = overrides[str(eid)]
        if ev.get("actual") is None:
            log.warning("CATCHUP: %s belum punya actual", ev.get("title"))
            continue
        if LEVEL_RANK[classify(ev)[0]] < min_rank or beku(ev):
            log.info("CATCHUP: %s di bawah ambang atau dibekukan, dilewati", ev.get("title"))
            continue
        log.info("CATCHUP: mengirim %s %s (%s)", ev.get("country"), ev.get("title"), ev.get("date"))
        embed = release_embed(ev, evs, now)
        png = make_chart(ev, now)
        if png:
            embed["image"] = {"url": "attachment://chart.png"}
        discord([embed], png=png)
        posted.add(str(eid))
    if not DRY_RUN:
        st["posted"] = list(posted)
        save_state(st)


def kirim_embed(ev, events, now, tes=False):
    embed = release_embed(ev, events, now)
    if tes:
        embed["title"] = "🧪 TES · " + embed["title"]
    png = make_chart(ev, now)
    if png:
        embed["image"] = {"url": "attachment://chart.png"}
    discord([embed], png=png)


def test_send(now):
    """Kirim satu rilis berdampak SEDANG/TINGGI. State tidak diubah.
    TEST_MATCH membatasi judul, supaya tes tidak mengirim rilis lain."""
    min_rank = LEVEL_RANK.get(MIN_ALERT, 1)
    evs = fetch_events(now, back_days=max(TEST_BACK_DAYS, 1), fwd_days=0)
    done = sorted((e for e in evs if e.get("actual") is not None and parse_dt(e["date"]) <= now
                   and LEVEL_RANK[classify(e)[0]] >= min_rank), key=lambda e: e["date"])
    if TEST_COUNTRY:
        done = [e for e in done if (e.get("country") or "").upper() == TEST_COUNTRY]
    if not done:
        log.warning("TES: tidak ada rilis berdampak sedang/tinggi dalam %s hari terakhir", TEST_BACK_DAYS)
        return
    ev = _pick_test_event(done)
    if ev is None:
        return
    log.info("TES: mengirim %s %s (%s)", ev.get("country"), ev.get("title"), ev.get("date"))
    if PDF_MODE:
        grup = [e for e in evs if e["date"] == ev["date"] and e.get("actual") is not None and layak_kirim(e)]
        if kirim_pdf(grup or [ev], evs, now, tes=True):
            return
    kirim_embed(ev, evs, now, tes=True)
    if SHEETS_URL or DRY_RUN:
        push_sheets([sheet_row(ev)], now)  # aman: baris yang sama tidak akan tercatat dua kali


# ---------------------------------------------------------------- main
def main(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if TEST_REKAP:
        kirim_rekap(now, tes=True)
        return
    if TEST_HARIAN:
        tgl = os.getenv("TEST_TANGGAL", "").strip()     # mis. 2026-12-16: PDF harian tanggal itu
        if tgl:
            now = dt.datetime.fromisoformat(tgl).replace(hour=HARIAN_HOUR, minute=5, tzinfo=WIB)
        kirim_harian(now, tes=True)
        return
    if TEST_BULANAN:
        kirim_bulanan(now, tes=True)
        return
    if TEST_SEND:
        test_send(now)
        return
    if CATCHUP_SEND:
        catchup_send(now)
        return
    if PREVIEW_NOW:
        send_daily_preview(now)
        return
    st = load_state()
    first_run = "posted" not in st
    if st.get("backfill_version") != BACKFILL_VERSION:  # format Sheets baru -> isi ulang riwayat
        st["sheets_backfilled"] = False
        st.pop("backfill_done", None)
        st["backfill_version"] = BACKFILL_VERSION
    st.setdefault("posted", [])
    st.setdefault("reminded", [])

    events = fetch_events(now, back_days=2, fwd_days=7 if SEND_PREVIEW else 2)
    log.info("Dapat %d event dari TradingView", len(events))
    min_rank = LEVEL_RANK.get(MIN_ALERT, 1)
    posted, reminded = set(st["posted"]), set(st["reminded"])

    # 1) jadwal harian, sekali, pada run pertama pukul 07:00 WIB atau sesudahnya
    today = now.astimezone(WIB).date()
    if SEND_PREVIEW and now.astimezone(WIB).hour >= PREVIEW_HOUR and st.get("preview_date") != str(today):
        # Bot kini jalan 24/7: Sabtu/Minggu hanya kirim kalau memang ada rilis penting hari itu.
        ada_rilis = any(_on_daily_slate(e, today) and LEVEL_RANK[classify(e)[0]] >= 1 for e in events)
        if today.weekday() < 5 or ada_rilis:
            kirim_jadwal(daily_preview_embeds(events, now))
        st["preview_date"] = str(today)

    # 2) pengingat ±30 menit sebelum event TINGGI
    for ev in events:
        t = parse_dt(ev["date"])
        if (SEND_REMINDER and ev["id"] not in reminded and ev.get("actual") is None and not beku(ev)
                and classify(ev)[0] == "TINGGI"
                and dt.timedelta(0) < t - now <= dt.timedelta(minutes=40)):
            mins = int((t - now).total_seconds() // 60)
            discord([{"title": f"⏰ {mins} menit lagi: {FLAGS.get(ev['country'], '')} {ev['title']}",
                      "color": 0xE74C3C,
                      "description": f"Forecast/Konsensus: **{fmt_val(ev, 'forecast')}** · "
                                     f"Previous: {fmt_val(ev, 'previous')}\nRilis: {fmt_wib(t)}"}])
            reminded.add(ev["id"])

    # 3) data yang baru rilis
    released = sorted((e for e in events if e.get("actual") is not None
                       and e["id"] not in posted and parse_dt(e["date"]) <= now),
                      key=lambda e: e["date"])
    if first_run:  # jangan spam data lama saat pertama kali dinyalakan
        posted.update(e["id"] for e in released)
        released = []
    sheet_rows = []
    antre = {}                                    # jam rilis -> rilis yang akan masuk satu PDF
    for ev in released:
        if LEVEL_RANK[classify(ev)[0]] >= min_rank and beku(ev):
            sheet_rows.append(sheet_row(ev))      # dibekukan: tidak ke Discord, tetap ke database
            log.info("Dibekukan, hanya dicatat ke Sheets: %s %s", ev.get("country"), ev.get("title"))
        elif LEVEL_RANK[classify(ev)[0]] >= min_rank:
            if not RILIS_REALTIME:
                sheet_rows.append(sheet_row(ev))  # realtime ditahan: masuk Sheets, PDF menyusul pukul 20:00
            elif PDF_MODE:
                antre.setdefault(ev["date"], []).append(ev)
                continue                          # ditandai terkirim setelah PDF-nya keluar
            else:
                kirim_embed(ev, events, now)
                sheet_rows.append(sheet_row(ev))
        posted.add(ev["id"])
    for jam, grup in sorted(antre.items()):
        # rilis lain di jam yang sama belum keluar angkanya: tunggu sebentar supaya masuk satu PDF
        belum = [e for e in events if e["date"] == jam and e.get("actual") is None and layak_kirim(e)]
        if belum and now - parse_dt(jam) < TUNGGU_GABUNG:
            log.info("Menunggu %d rilis lain di jam yang sama (%s) sebelum membuat PDF", len(belum), jam)
            continue
        if not kirim_pdf(grup, events, now):
            for ev in grup:                       # cadangan: jangan sampai rilis tidak terkirim
                kirim_embed(ev, events, now)
        for ev in grup:
            sheet_rows.append(sheet_row(ev))
            posted.add(ev["id"])

    # rekap mingguan: Senin pagi, isinya semua rilis minggu lalu
    w = now.astimezone(WIB)
    pekan = str(_minggu_lalu(now)[0])
    if PDF_MODE and w.weekday() == 0 and w.hour >= REKAP_HOUR and st.get("rekap_minggu") != pekan:
        if kirim_rekap(now):
            st["rekap_minggu"] = pekan
    # rekap bulanan: tanggal 1 pagi, bulan lalu per negara
    bulan = str(_bulan_lalu(now)[0])[:7]
    if PDF_MODE and w.day == 1 and w.hour >= REKAP_HOUR and st.get("rekap_bulan") != bulan:
        if kirim_bulanan(now):
            st["rekap_bulan"] = bulan
    # PDF harian 20:00 WIB
    if PDF_MODE and w.hour >= HARIAN_HOUR and st.get("harian") != str(w.date()):
        if kirim_harian(now):
            st["harian"] = str(w.date())

    # simpan dulu catatan Discord, supaya aman walau langkah Sheets lama
    st["posted"], st["reminded"] = list(posted), list(reminded)
    save_state(st)

    # 4) Google Sheets: rilis baru dulu (cepat), lalu cicil riwayat awal
    if SHEETS_URL or DRY_RUN:
        pending = st.get("sheet_pending", []) + sheet_rows  # antrean kalau sebelumnya gagal
        st["sheet_pending"] = [] if push_sheets(pending, now) else pending[-500:]
        save_state(st)
        if not st.get("sheets_backfilled"):
            backfill_sheets(st, now, min_rank, SHEETS_BUDGET)
        save_state(st)
    log.info("Selesai: %d rilis baru diproses", len(released))


if __name__ == "__main__":
    main()
