#!/usr/bin/env python3
"""
Calendar Bot: TradingView Economic Calendar -> analisis dampak ke Indonesia -> Discord
-------------------------------------------------------------------------------------
Yang dilakukan setiap kali jalan (tiap 5 menit via GitHub Actions pada jam rilis):
  1. Ambil kalender ekonomi TradingView (3 hari ke belakang s/d 100 hari ke depan).
  2. Kategorikan dampak ke market & ekonomi Indonesia: TINGGI / SEDANG / RENDAH.
  3. Jadwal harian dikirim pukul 07:00 WIB (SEND_PREVIEW). Pengingat pra-rilis tetap mati.
  4. Begitu angka actual keluar: kirim Actual vs Forecast (konsensus) vs Previous,
     bacaan sinyal makro (Indonesia, AS, global; pendek dan panjang),
     dan jadwal rilis berikutnya.

Env vars:
  DISCORD_WEBHOOK_URL  (wajib)  Server Settings -> Integrations -> Webhooks
  ANTHROPIC_API_KEY    (opsional) kalau diisi, analisis ditulis Claude; kalau kosong pakai aturan
  CLAUDE_MODEL         (opsional) default claude-haiku-5-5 (paling murah)
  COUNTRIES            (opsional) default ID,US,CN,EU,JP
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
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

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
ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
COUNTRIES = os.getenv("COUNTRIES", "ID,US,CN,EU,JP")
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
         "GB": "🇬🇧", "KR": "🇰🇷", "SG": "🇸🇬", "AU": "🇦🇺", "IN": "🇮🇳"}
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("calbot")


# ---------------------------------------------------------------- kategori dampak
# Kata kunci dicocokkan ke judul event (huruf kecil). Urutan: yang pertama cocok menang.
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


# Naik pada jenis ini = kabar baik bagi ekonomi indikator itu. None = tidak ada arah baik/buruk.
_HIGHER_IS_GOOD = {
    "jobs": True,
    "growth": True,
    "unemployment": False,
    "inflation": False,
    "rate": False,
}
MOVE_GOOD = "#14804A"
MOVE_BAD = "#C8102E"
MOVE_NEUTRAL = "#5C6770"


def _news(typ, direction):
    """good, bad, atau neutral. Arah panah tidak sama dengan warna."""
    if direction == 0:
        return "neutral"
    higher = _HIGHER_IS_GOOD.get(typ)
    if higher is None:
        return "neutral"
    rose = direction > 0
    return "good" if (rose if higher else not rose) else "bad"


def _format_delta(ev, diff):
    """Selisih dalam satuan seri: K/nominal, persen, atau basis poin untuk suku bunga."""
    scale = ev.get("scale") or ""
    unit = (ev.get("unit") or "").strip()
    typ = indicator_type(ev.get("title") or "")
    low = unit.lower()
    if typ == "rate" and unit == "%":
        return f"{diff * 100:+,.2f} bp"
    if low in ("bp", "bps", "basis point", "basis points"):
        return f"{diff:+,.2f} bp"
    num = f"{diff:+,.2f}{scale}"
    if unit == "%":
        # Selisih dua angka persen = poin persen, bukan persen perubahan relatif.
        return num + " poin"
    if unit:
        return f"{num} {unit}"
    return num


def move_badge(ev):
    """Panah mengikuti naik/turunnya angka. Warna mengikuti baik/buruknya bagi indikator.
    Teks memakai satuan seri, bukan persen perubahan relatif. None kalau tidak ada pembanding."""
    direction, diff, _label = surprise(ev)
    actual = ev.get("actual")
    base = ev.get("forecast") if ev.get("forecast") is not None else ev.get("previous")
    if diff is None or actual is None or base is None:
        return None
    typ = indicator_type(ev.get("title") or "")
    news = _news(typ, direction)
    color = {"good": MOVE_GOOD, "bad": MOVE_BAD, "neutral": MOVE_NEUTRAL}[news]
    if direction == 0 or abs(diff) < 1e-9:
        text = _format_delta(ev, 0.0)
        if text.startswith("+"):
            text = text[1:]
        return {"flat": True, "up": False, "text": text, "color": MOVE_NEUTRAL, "news": "neutral"}
    arrow = "▲" if direction > 0 else "▼"
    return {
        "flat": False,
        "up": direction > 0,
        "text": f"{arrow} {_format_delta(ev, diff)}",
        "color": color,
        "news": news,
    }


def _with_move(text, ev):
    """Sisipkan panah dan perubahan di awal narasi. Grafik tidak menggambar teks ini."""
    badge = move_badge(ev)
    if not badge:
        return text, None
    return f"{badge['text']}. {text}", badge


# ---------------------------------------------------------------- bacaan makro
# Rilis dibaca dalam bahasa sehari-hari, lalu dipetakan ke tiga pasar
# (Indonesia, AS, global) dan dua horizon (hari ini, beberapa bulan ke depan).
MARKET_KEYS = ("id_pendek", "id_panjang", "us_pendek", "us_panjang",
               "global_pendek", "global_panjang")


def _clip(text, limit):
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0]
    return (cut or text[:limit - 1]).rstrip(".,;:") + "…"


def _origin(country):
    return country if country in ("US", "ID", "CN", "JP", "EU") else "OTHER"


def _place(country):
    return {
        "ID": "Indonesia", "US": "AS", "CN": "China", "EU": "eurozone", "JP": "Jepang",
        "GB": "Inggris", "KR": "Korea", "AU": "Australia", "SG": "Singapura", "IN": "India",
    }.get(country or "", country or "negara ini")


def _actor(country):
    return {
        "ID": "BI", "US": "The Fed", "CN": "PBoC", "EU": "ECB", "JP": "BoJ",
        "GB": "BoE", "KR": "BoK", "AU": "RBA", "IN": "RBI",
    }.get(country or "", "bank sentralnya")


def _family(typ):
    return {
        "rate": "rate", "inflation": "prices", "unemployment": "labor", "jobs": "labor",
        "growth": "growth", "activity": "activity", "trade": "trade",
        "reserves": "reserves", "guidance": "guidance",
    }.get(typ, "activity")


def _heat(typ, direction):
    """hot = ekonomi atau kebijakan lebih kuat. Pengangguran dibalik: naik berarti lebih lemah."""
    if typ == "unemployment":
        return "cold" if direction > 0 else "hot"
    return "hot" if direction > 0 else "cold"


def _facts(ev):
    title = ev.get("title") or "Rilis"
    typ = indicator_type(title)
    direction, diff, base = surprise(ev)
    if diff is None:
        kind, paren = "unknown", "tanpa perkiraan maupun previous"
    elif direction == 0:
        kind, paren = "inline", f"sesuai {base}"
    else:
        kind, paren = _heat(typ, direction), f"{diff:+.4g} vs {base}"
    country = ev.get("country") or ""
    vs = "perkiraan" if base == "forecast" else "rilis sebelumnya"
    return {
        "title": title, "actual": fmt_val(ev, "actual"), "paren": paren, "typ": typ, "vs": vs,
        "kind": kind, "origin": _origin(country), "place": _place(country),
        "actor": _actor(country), "family": _family(typ),
    }


def _compact_title(title):
    return "".join((title or "").lower().replace("-", " ").split())


def _note(title):
    """Satu kalimat tambahan, hanya kalau judulnya mudah salah baca."""
    t = (title or "").lower()
    if any(k in t for k in ("hourly", "wage", "earnings")):
        return "Ini upah pekerja, bukan harga barang di toko."
    if "ppi" in t or "producer price" in t:
        return "Ini harga di pabrik. Harga di toko sering menyusul."
    if "core" in t or "inti" in t:
        return "Angka ini tidak menghitung pangan dan bensin, yang sering naik turun sendiri."
    if "adp" in t:
        return "Ini hitungan perusahaan swasta, belum angka resmi pemerintah."
    if "jobless" in t or "claims" in t:
        return "Ini data mingguan, bukan tingkat pengangguran sebulan."
    if any(k in t for k in ("nonfarm", "non-farm", "non farm", "payroll")):
        return "Ini jumlah orang yang memperoleh pekerjaan baru, bukan tingkat pengangguran."
    if "minutes" in t or "notulen" in t:
        return "Ini catatan rapat, bukan angka ekonomi yang baru."
    if "qoq" in t and "yoy" not in t:
        return "Ini perubahan satu kuartal, bukan setahun penuh."
    return ""


def _dir_phrase(f):
    """Arah kejutan dalam kata sehari-hari, tanpa istilah analis."""
    t = f["title"].lower()
    kind, family = f["kind"], f["family"]
    vs = f["vs"]
    if kind == "unknown":
        return "Belum ada perkiraan untuk dibandingkan"
    if kind == "inline":
        return f"Angkanya sama dengan {vs}"
    up = kind == "hot"
    if family == "rate":
        return f"Suku bunga kebijakan lebih tinggi daripada {vs}" if up else f"Suku bunga kebijakan lebih rendah daripada {vs}"
    if family == "prices":
        if any(k in t for k in ("hourly", "wage", "earnings")):
            return f"Upah naik lebih cepat daripada {vs}" if up else f"Upah naik lebih lambat daripada {vs}"
        return f"Harga konsumen naik lebih cepat daripada {vs}" if up else f"Harga konsumen naik lebih lambat daripada {vs}"
    if family == "labor":
        if "unemployment" in t:
            return (f"Tingkat pengangguran lebih rendah daripada {vs}" if up else
                    f"Tingkat pengangguran lebih tinggi daripada {vs}")
        if "jobless" in t or "claims" in t:
            return (f"Klaim pengangguran lebih sedikit daripada {vs}" if up else
                    f"Klaim pengangguran lebih banyak daripada {vs}")
        if any(k in t for k in ("payroll", "nonfarm", "non-farm", "non farm", "employment change", "adp")):
            return (f"Perusahaan menambah tenaga kerja lebih banyak daripada {vs}" if up else
                    f"Perusahaan menambah tenaga kerja lebih sedikit daripada {vs}")
        return (f"Tingkat pengangguran lebih rendah daripada {vs}" if up else
                f"Tingkat pengangguran lebih tinggi daripada {vs}")
    if family == "growth":
        return (f"Perekonomian tumbuh lebih cepat daripada {vs}" if up else
                f"Perekonomian tumbuh lebih lambat daripada {vs}")
    if family == "activity":
        return (f"Survei bulan ini lebih kuat dari {vs}" if up else
                f"Survei bulan ini lebih lemah dari {vs}")
    if family == "trade":
        return (f"Ekspor lebih unggul dari {vs}" if up else
                f"Ekspor kalah dari impor lebih besar dari {vs}")
    if family == "reserves":
        return "Cadangan dolar bertambah" if up else "Cadangan dolar berkurang"
    if family == "guidance":
        return ("Bank sentral terdengar lebih condong menahan bunga tinggi" if up else
                "Bank sentral terdengar lebih condong menurunkan bunga")
    return f"Lebih kuat dari {vs}" if up else f"Lebih lemah dari {vs}"


def _everyday(f):
    phrase = _dir_phrase(f)
    place = f["place"]
    if f["kind"] in ("unknown", "inline"):
        return f"{phrase}."
    if f["family"] == "activity":
        return f"{phrase}. Ini gambaran satu bulan di {place}, bukan ukuran ekonomi setahun."
    if f["family"] == "labor" and any(k in f["title"].lower() for k in ("payroll", "nonfarm", "non-farm", "non farm")):
        return f"{phrase}."
    if f["family"] == "rate":
        return f"{phrase}."
    return f"{phrase}."


def _meaning(f):
    """Satu kalimat arti dalam bentuk proyeksi, tanpa menyebut pasar. Horizon menguraikan salurannya."""
    if f["kind"] in ("unknown", "inline"):
        return ""
    up = f["kind"] == "hot"
    typ, vs = f["typ"], f["vs"]
    if typ == "unemployment":
        return ("Kondisi ini berpotensi mengurangi alasan bank sentral untuk menurunkan bunga." if up else
                "Kondisi ini dapat menambah alasan bank sentral mempertimbangkan bunga yang lebih rendah.")
    if typ == "jobs":
        return ("Permintaan tenaga kerja yang masih kuat berpotensi membuat pemangkasan bunga kurang mendesak." if up else
                "Permintaan tenaga kerja yang lebih lemah dapat membuat pemangkasan bunga lebih mudah dipertimbangkan.")
    if typ == "inflation":
        return ("Laju harga yang lebih tinggi berpotensi mempersulit pemangkasan bunga." if up else
                "Laju harga yang lebih rendah berpotensi membuka ruang bagi bunga yang lebih rendah.")
    if typ == "rate":
        return (f"Suku bunga yang lebih tinggi dari {vs} berpotensi menaikkan biaya dana." if up else
                f"Suku bunga yang lebih rendah dari {vs} berpotensi meringankan biaya dana.")
    if typ == "growth":
        return ("Kegiatan ekonomi yang lebih besar berpotensi memperbaiki prospek laba perusahaan." if up else
                "Kegiatan ekonomi yang lebih kecil berisiko menekan prospek laba perusahaan.")
    return ""


def rule_analysis(ev):
    """Fakta sekali, plus arti singkat. Enam horizon menguraikan saluran pasarnya."""
    f = _facts(ev)
    parts = [_everyday(f), f"{f['title']} {f['place']} {f['actual']} ({f['paren']})."]
    meaning = _meaning(f)
    if meaning:
        parts.append(meaning)
    note = _note(f["title"])
    if note:
        parts.append(note)
    return _clip(" ".join(parts), 700)


def _pack(id_pendek, id_panjang, us_pendek, us_panjang, global_pendek, global_panjang):
    return {
        "id_pendek": id_pendek, "id_panjang": id_panjang, "us_pendek": us_pendek,
        "us_panjang": us_panjang, "global_pendek": global_pendek, "global_panjang": global_panjang,
    }


def _quiet():
    """Angka sesuai perkiraan: dampak ditulis sebagai proyeksi yang tenang, bukan kepastian."""
    return _pack(
        "Rilis yang sesuai perkiraan cenderung tidak menggeser rupiah, harga SBN (surat utang negara), maupun IHSG (saham Indonesia), karena angkanya kemungkinan sudah diperhitungkan pasar.",
        "Arah suku bunga BI diperkirakan tetap mengikuti panduan yang sudah ada. Pasar kemungkinan menunggu data berikutnya untuk arah baru.",
        "Imbal hasil surat utang dan saham Amerika Serikat diperkirakan tidak banyak bergerak, karena rilis ini tidak menambah informasi baru bagi The Fed.",
        "Jalur bunga The Fed kemungkinan tetap ditentukan oleh data inflasi dan tenaga kerja berikutnya.",
        "Dolar dan selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung stabil tanpa adanya kejutan.",
        "Arus perdagangan dan biaya dana global diperkirakan tetap pada jalurnya sampai muncul kejutan pada bunga atau pertumbuhan.",
    )


def _no_compare():
    """Tidak ada forecast maupun previous: arah dampak tidak bisa diperkirakan."""
    text = "Belum ada forecast maupun previous sebagai pembanding, sehingga arah dampaknya belum dapat diperkirakan."
    return _pack(text, "Arah ke depan baru dapat dinilai setelah ada rilis pembanding berikutnya.",
                 text, "Arah ke depan baru dapat dinilai setelah ada rilis pembanding berikutnya.",
                 text, "Arah ke depan baru dapat dinilai setelah ada rilis pembanding berikutnya.")


def _limited(place, keep=None):
    """Horizon yang tidak terkena langsung: satu-dua kalimat singkat bahwa dampaknya terbatas."""
    lines = _pack(
        f"Dampak langsung ke rupiah, harga SBN (surat utang negara), dan IHSG (saham Indonesia) diperkirakan terbatas, karena rilis di {place} bukan acuan utama pasar domestik.",
        "Arah suku bunga BI kemungkinan tetap lebih dipengaruhi The Fed dan data dalam negeri.",
        f"Dampak langsung ke imbal hasil surat utang dan saham Amerika Serikat diperkirakan terbatas, karena data {place} bukan acuan utama The Fed.",
        "Jalur bunga The Fed kemungkinan tetap ditentukan oleh data inflasi dan tenaga kerja Amerika Serikat.",
        "Dolar dan selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung tidak banyak bergerak karena rilis ini.",
        "Pengaruhnya ke arus perdagangan global kemungkinan kecil, kecuali arah yang sama berlanjut beberapa bulan.",
    )
    if keep:
        lines.update(keep)
    return lines


def _us_policy(r, hawk):
    """Data AS yang menggeser ekspektasi bunga The Fed. r = alasan, mis. 'laju harga konsumen yang lebih cepat'."""
    if hawk:
        return _pack(
            f"Rupiah berpotensi tertekan karena {r} dapat membuat pasar menunda harapan pemangkasan bunga The Fed. Harga SBN (surat utang negara) dan IHSG (saham Indonesia) cenderung melemah jika dana asing beralih ke aset dolar.",
            "Jika arah ini berlanjut beberapa bulan, BI diperkirakan lebih berhati-hati menurunkan suku bunga demi menjaga rupiah. Tekanan pada SBN dan IHSG kemungkinan baru mereda setelah dolar melunak.",
            f"Imbal hasil surat utang jangka pendek Amerika Serikat berpotensi naik karena {r} mengurangi alasan The Fed memangkas bunga. Saham yang sensitif terhadap biaya pinjaman berisiko tertekan.",
            "The Fed diproyeksikan menahan bunga lebih lama bila data berikutnya menunjukkan arah serupa. Satu rilis saja belum cukup untuk mengubah jalur kebijakan.",
            "Dolar berpotensi menguat terhadap euro dan yen, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung menurun. Arus perdagangan barang kemungkinan tidak langsung berubah.",
            "Biaya pinjaman dalam dolar diperkirakan tetap mahal selama ekspektasi bunga Amerika Serikat tinggi. Selera risiko global kemungkinan baru pulih setelah muncul tanda pelonggaran.",
        )
    return _pack(
        f"Rupiah berpeluang menguat karena {r} dapat membuka harapan pemangkasan bunga The Fed. Harga SBN (surat utang negara) dan IHSG (saham Indonesia) cenderung terdorong jika dana asing kembali ke aset rupiah.",
        "Jika arah ini bertahan, BI berpotensi mendapat ruang lebih untuk melonggarkan suku bunga tanpa menekan rupiah. Ruang itu dapat menyempit kembali bila data Amerika Serikat berbalik menguat.",
        f"Imbal hasil surat utang jangka pendek Amerika Serikat berpotensi turun karena {r} menambah alasan The Fed melonggarkan bunga. Saham yang sensitif terhadap biaya pinjaman berpeluang menguat.",
        "Pasar kemungkinan mulai memperhitungkan pemangkasan bunga The Fed bila data berikutnya searah. Keputusan tetap bergantung pada rapat, bukan satu rilis.",
        "Dolar berpotensi melemah terhadap euro dan yen, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung membaik. Arus perdagangan barang kemungkinan tidak langsung berubah.",
        "Biaya pinjaman global diperkirakan lebih ringan bila ekspektasi bunga Amerika Serikat terus turun. Arah ini dapat berbalik jika data inflasi kembali memanas.",
    )


_US_REASON = {
    ("jobs", True): "penambahan tenaga kerja yang lebih kuat",
    ("jobs", False): "penambahan tenaga kerja yang lebih lemah",
    ("unemployment", True): "tingkat pengangguran yang lebih rendah",
    ("unemployment", False): "tingkat pengangguran yang lebih tinggi",
    ("inflation", True): "laju harga yang lebih cepat",
    ("inflation", False): "laju harga yang lebih lambat",
    ("guidance", True): "nada bank sentral yang lebih ketat",
    ("guidance", False): "nada bank sentral yang lebih lunak",
    ("growth", True): "pertumbuhan ekonomi yang lebih cepat",
    ("growth", False): "pertumbuhan ekonomi yang lebih lambat",
    ("activity", True): "survei kegiatan yang lebih kuat",
    ("activity", False): "survei kegiatan yang lebih lemah",
}


def _us_rates(up, vs):
    """Keputusan suku bunga AS. Keputusannya fakta, dampak pasarnya proyeksi."""
    if up:
        return _pack(
            f"Suku bunga The Fed yang lebih tinggi dari {vs} berpotensi melebarkan selisih bunga terhadap Indonesia, sehingga rupiah berisiko tertekan. Harga SBN (surat utang negara) dan IHSG (saham Indonesia) cenderung melemah bila dana asing beralih ke dolar.",
            "BI diperkirakan menahan suku bunga lebih lama agar selisih bunga tidak menekan rupiah. Pemulihan SBN dan IHSG kemungkinan menunggu sinyal pelonggaran dari The Fed.",
            "Imbal hasil surat utang jangka pendek Amerika Serikat berpotensi naik mengikuti keputusan ini. Saham yang bergantung pada pinjaman murah berisiko tertekan karena biaya dana lebih mahal.",
            "Biaya utang perusahaan Amerika Serikat diperkirakan tetap tinggi sampai The Fed memberi sinyal pelonggaran. Arah berikutnya kemungkinan ditentukan oleh rapat selanjutnya.",
            "Dolar berpotensi menguat terhadap euro dan yen, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung menurun.",
            "Pinjaman dalam dolar diperkirakan tetap mahal selama selisih bunga lebar. Selera risiko global kemungkinan baru pulih setelah ada isyarat pemangkasan.",
        )
    return _pack(
        f"Suku bunga The Fed yang lebih rendah dari {vs} berpotensi mempersempit selisih bunga terhadap Indonesia, sehingga rupiah berpeluang menguat. Harga SBN (surat utang negara) dan IHSG (saham Indonesia) cenderung terdorong oleh biaya dana yang lebih ringan.",
        "BI berpotensi mendapat ruang melonggarkan suku bunga tanpa menekan rupiah. Ruang itu dapat menyempit bila The Fed kembali menahan pelonggaran.",
        "Imbal hasil surat utang jangka pendek Amerika Serikat berpotensi turun mengikuti keputusan ini. Saham yang sensitif terhadap biaya pinjaman berpeluang menguat.",
        "Biaya utang perusahaan diperkirakan lebih ringan selama jalur pelonggaran berlanjut. Arah ini dapat terhenti jika inflasi atau pasar kerja kembali menguat.",
        "Dolar berpotensi melemah terhadap euro dan yen, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung membaik.",
        "Pinjaman di luar Amerika Serikat diperkirakan lebih murah bila dolar terus melunak. Arah ini dapat berbalik jika selisih bunga kembali melebar.",
    )


def _market_lines(f):
    origin, family, kind = f["origin"], f["family"], f["kind"]
    if kind == "unknown":
        return _no_compare()
    if kind == "inline":
        return _quiet()
    up = kind == "hot"
    vs = f["vs"]
    if origin == "US":
        if family == "rate":
            return _us_rates(up, vs)
        typ = f.get("typ")
        key = (typ if typ in ("jobs", "unemployment", "inflation", "growth") else family, up)
        if family == "guidance":
            key = ("guidance", up)
        if key in _US_REASON:
            return _us_policy(_US_REASON[key], up)
        if family == "trade":
            return _limited("Amerika Serikat", {
                "global_pendek": ("Neraca dagang Amerika Serikat yang lebih baik dari " + vs + " berpotensi sedikit mendukung dolar. Dampaknya ke selera risiko global diperkirakan terbatas."
                                  if up else
                                  "Neraca dagang Amerika Serikat yang lebih lemah dari " + vs + " berpotensi sedikit menekan dolar. Dampaknya ke selera risiko global diperkirakan terbatas."),
            })
        return _limited("Amerika Serikat")
    if origin == "ID":
        return _id_lines(f, up)
    if origin == "CN":
        return _cn_lines(f, up)
    if origin == "JP" and family == "rate":
        return _jp_rate(up, vs)
    if origin == "EU" and family == "rate":
        return _eu_rate(up, vs)
    return _other_lines(f, up)


def _id_lines(f, up):
    family, vs = f["family"], f["vs"]
    texts = {
        ("rate", True): (
            f"Suku bunga BI yang lebih tinggi dari {vs} berpotensi mendukung rupiah karena selisih bunga terhadap dolar melebar. Harga SBN (surat utang negara) cenderung turun, dan saham properti serta sektor yang bergantung pada kredit di IHSG (saham Indonesia) berisiko tertekan.",
            "Biaya kredit diperkirakan tetap tinggi selama BI belum berbalik melonggarkan. Ruang pemangkasan kemungkinan baru terbuka bila rupiah stabil dan inflasi terkendali.",
        ),
        ("rate", False): (
            f"Suku bunga BI yang lebih rendah dari {vs} berpotensi meringankan biaya kredit dan mendorong harga SBN (surat utang negara). Saham properti dan perbankan di IHSG (saham Indonesia) berpeluang menguat, namun rupiah berisiko tertekan karena selisih bunga terhadap dolar menyempit.",
            "Bila pelonggaran berlanjut, biaya pinjaman domestik diproyeksikan lebih ringan. BI kemungkinan tetap menjaga jarak dengan The Fed agar rupiah tidak tertekan berlebihan.",
        ),
        ("prices", True): (
            f"Inflasi yang lebih tinggi dari {vs} berpotensi mempersempit ruang BI memangkas suku bunga. Harga SBN (surat utang negara) cenderung tertekan, dan saham konsumen di IHSG (saham Indonesia) berisiko melemah karena daya beli tergerus.",
            "Jika tekanan harga berlanjut, BI diperkirakan menahan suku bunga lebih lama. Sentimen terhadap SBN dan saham konsumen kemungkinan baru membaik setelah inflasi kembali melandai.",
        ),
        ("prices", False): (
            f"Inflasi yang lebih rendah dari {vs} berpotensi membuka ruang bagi BI untuk melonggarkan suku bunga. Harga SBN (surat utang negara) cenderung menguat, dan saham konsumen di IHSG (saham Indonesia) berpeluang terdorong oleh daya beli yang lebih terjaga.",
            "Bila arah ini bertahan beberapa bulan, pasar kemungkinan mulai memperhitungkan pemangkasan bunga BI. Namun ruang itu tetap bergantung pada stabilitas rupiah dan arah kebijakan The Fed.",
        ),
        ("labor", True): (
            "Data tenaga kerja yang lebih kuat berpotensi menopang konsumsi rumah tangga dan saham konsumen di IHSG (saham Indonesia). Dampak ke rupiah dan harga SBN (surat utang negara) diperkirakan terbatas.",
            "Pasar tenaga kerja yang solid kemungkinan menopang konsumsi dalam beberapa bulan ke depan. BI diperkirakan tidak mengubah arah kebijakan hanya karena data ini.",
        ),
        ("labor", False): (
            "Data tenaga kerja yang lebih lemah berisiko menekan konsumsi rumah tangga dan saham konsumen di IHSG (saham Indonesia). Rupiah dan harga SBN (surat utang negara) berpotensi ikut tertekan bila pasar membaca permintaan domestik melemah.",
            "Jika pelemahan berlanjut, BI berpotensi mendapat alasan tambahan untuk melonggarkan kebijakan, selama inflasi dan rupiah terkendali.",
        ),
        ("growth", True): (
            f"Pertumbuhan yang lebih cepat dari {vs} berpotensi memperbaiki prospek laba emiten dan mendukung IHSG (saham Indonesia). Rupiah dan harga SBN (surat utang negara) cenderung mendapat sentimen positif dari minat investor asing.",
            "Jika permintaan domestik bertahan, BI diperkirakan tidak terburu-buru memangkas suku bunga. Prospek laba emiten kemungkinan tetap terjaga selama permintaan tidak melambat kembali.",
        ),
        ("growth", False): (
            f"Pertumbuhan yang lebih lambat dari {vs} berisiko menekan proyeksi laba emiten dan IHSG (saham Indonesia). Rupiah dan harga SBN (surat utang negara) berpotensi melemah bila investor asing lebih berhati-hati.",
            "Perlambatan ini dapat menambah alasan bagi BI dan pemerintah untuk memberi stimulus. Pemulihan pasar kemungkinan menunggu tanda permintaan domestik membaik.",
        ),
        ("activity", True): (
            "Survei bulan ini yang lebih kuat berpotensi memberi sentimen positif jangka pendek bagi IHSG (saham Indonesia). Rupiah dan harga SBN (surat utang negara) cenderung tidak banyak terpengaruh oleh satu survei.",
            "Satu bulan survei belum cukup untuk mengubah arah suku bunga BI. Dampaknya kemungkinan bertahan hanya bila angka bulan berikutnya searah.",
        ),
        ("activity", False): (
            "Survei bulan ini yang lebih lemah berpotensi memberi sentimen negatif jangka pendek bagi IHSG (saham Indonesia). Rupiah dan harga SBN (surat utang negara) cenderung tidak banyak terpengaruh oleh satu survei.",
            "Satu bulan survei belum cukup untuk mengubah arah suku bunga BI. Dampaknya kemungkinan bertahan hanya bila angka bulan berikutnya searah.",
        ),
        ("trade", True): (
            f"Neraca dagang yang lebih baik dari {vs} berpotensi menambah pasokan valas dan mendukung rupiah. Harga SBN (surat utang negara) dan saham eksportir di IHSG (saham Indonesia) berpeluang ikut terdorong.",
            "Jika surplus bertahan, tekanan pada rupiah diperkirakan lebih ringan sehingga BI tidak perlu mempertahankan bunga tinggi untuk menjaganya. Arah ini dapat berbalik bila harga komoditas melemah.",
        ),
        ("trade", False): (
            f"Neraca dagang yang lebih lemah dari {vs} berisiko mengurangi pasokan valas sehingga rupiah lebih rentan. Harga SBN (surat utang negara) dan saham eksportir di IHSG (saham Indonesia) berpotensi tertekan.",
            "Bila arah ini berlanjut, BI diperkirakan lebih berhati-hati melonggarkan bunga demi menjaga rupiah. Pemulihan kemungkinan bergantung pada harga komoditas dan permintaan ekspor.",
        ),
        ("reserves", True): (
            "Cadangan devisa yang bertambah berpotensi memperkuat kepercayaan pasar terhadap kemampuan BI menjaga rupiah. Dampak ke harga SBN (surat utang negara) dan IHSG (saham Indonesia) diperkirakan terbatas.",
            "Bantalan yang lebih tebal kemungkinan memberi BI ruang menjaga rupiah tanpa harus menaikkan suku bunga.",
        ),
        ("reserves", False): (
            "Cadangan devisa yang berkurang dapat mengindikasikan intervensi BI untuk menahan pelemahan rupiah. Rupiah berpotensi lebih rentan jika penurunan berlanjut, sementara dampak ke IHSG (saham Indonesia) diperkirakan terbatas.",
            "Bila cadangan terus menipis, BI berisiko perlu memakai suku bunga untuk menjaga nilai tukar, dan itu dapat membebani harga SBN (surat utang negara).",
        ),
        ("guidance", True): (
            "Nada BI yang lebih condong menahan bunga tinggi berpotensi mendukung rupiah, namun dapat menekan harga SBN (surat utang negara) dan saham yang sensitif terhadap bunga di IHSG (saham Indonesia).",
            "Arah kebijakan sebenarnya kemungkinan baru terkonfirmasi pada rapat BI berikutnya.",
        ),
        ("guidance", False): (
            "Nada BI yang lebih condong melonggarkan bunga berpotensi mendorong harga SBN (surat utang negara) dan saham yang sensitif terhadap bunga di IHSG (saham Indonesia), namun rupiah berisiko tertekan.",
            "Arah kebijakan sebenarnya kemungkinan baru terkonfirmasi pada rapat BI berikutnya, dengan stabilitas rupiah sebagai pertimbangan utama.",
        ),
    }
    pair = texts.get((family, up))
    if not pair:
        return _limited("Indonesia")
    lines = _limited("Indonesia")
    lines["id_pendek"], lines["id_panjang"] = pair
    if family == "growth":
        lines["global_pendek"] = (
            "Selera risiko (minat pada aset yang imbal hasilnya tidak pasti) terhadap aset negara berkembang berpotensi membaik. Dolar diperkirakan tidak banyak bergerak karena rilis ini."
            if up else
            "Minat terhadap aset negara berkembang berisiko melemah. Dolar diperkirakan tidak banyak bergerak karena rilis ini."
        )
    return lines


def _cn_effect(r, positive):
    """Dampak China ke Indonesia lewat permintaan komoditas. r = penyebab, kalimat dibuka dengan r."""
    if positive:
        return _pack(
            f"{r} berpotensi mengangkat harga batu bara, nikel, dan CPO, sehingga saham komoditas di IHSG (saham Indonesia) berpeluang menguat. Rupiah dapat ikut terdukung oleh ekspektasi devisa ekspor.",
            "Jika arah ini bertahan, ekspor Indonesia ke China diproyeksikan meningkat. Dukungan bagi saham komoditas kemungkinan bergantung pada konsistensi data China berikutnya.",
            "Saham Amerika Serikat yang berorientasi ekspor ke Asia berpotensi mendapat sentimen positif, sementara imbal hasil surat utang Amerika Serikat cenderung tidak terpengaruh.",
            "Data China diperkirakan tidak mengubah perhitungan bunga The Fed.",
            "Harga logam dan komoditas berpotensi naik seiring membaiknya selera risiko (minat pada aset yang imbal hasilnya tidak pasti). Dolar cenderung tidak banyak bergerak.",
            "Bila berlanjut, permintaan bahan baku global diproyeksikan menguat, meski dampaknya ke data perdagangan baru terlihat beberapa bulan kemudian.",
        )
    return _pack(
        f"{r} berisiko menekan harga batu bara, nikel, dan CPO, sehingga saham komoditas di IHSG (saham Indonesia) berpotensi melemah. Rupiah dapat ikut tertekan bila ekspektasi devisa ekspor menurun.",
        "Jika arah ini berlanjut, ekspor Indonesia ke China diproyeksikan melambat. Saham komoditas kemungkinan baru pulih setelah permintaan China membaik.",
        "Saham Amerika Serikat yang berorientasi ekspor ke Asia berisiko mendapat sentimen negatif, sementara imbal hasil surat utang Amerika Serikat cenderung tidak terpengaruh.",
        "Data China diperkirakan tidak mengubah perhitungan bunga The Fed.",
        "Harga logam dan komoditas berpotensi turun seiring melemahnya selera risiko (minat pada aset yang imbal hasilnya tidak pasti). Dolar cenderung tidak banyak bergerak.",
        "Bila berlanjut, permintaan bahan baku global diproyeksikan melemah, meski dampaknya ke data perdagangan baru terlihat beberapa bulan kemudian.",
    )


def _cn_lines(f, up):
    family, vs = f["family"], f["vs"]
    if family in ("growth", "activity"):
        r = f"Data kegiatan China yang lebih kuat dari {vs}" if up else f"Data kegiatan China yang lebih lemah dari {vs}"
        return _cn_effect(r, up)
    if family == "rate":
        r = f"Suku bunga China yang lebih tinggi dari {vs}" if up else f"Suku bunga China yang lebih rendah dari {vs}"
        return _cn_effect(r, not up)
    if family == "guidance":
        r = "Nada bank sentral China yang lebih ketat" if up else "Nada bank sentral China yang lebih lunak"
        return _cn_effect(r, not up)
    if family == "prices" and not up:
        return _cn_effect("Inflasi China yang lebih rendah, yang dapat membuka ruang pelonggaran di sana,", True)
    if family == "labor":
        return _limited("China", {
            "id_panjang": ("Pasar kerja China yang lebih kuat berpotensi menopang permintaan barang dari Indonesia dalam beberapa bulan. Arah suku bunga BI diperkirakan tidak terpengaruh."
                           if up else
                           "Pasar kerja China yang lebih lemah berisiko mengurangi permintaan barang dari Indonesia dalam beberapa bulan. Arah suku bunga BI diperkirakan tidak terpengaruh."),
        })
    return _limited("China")


def _jp_rate(up, vs):
    if up:
        return _pack(
            f"Suku bunga Jepang yang lebih tinggi dari {vs} berpotensi memicu penutupan posisi yang dibiayai pinjaman yen. Rupiah, harga SBN (surat utang negara), dan IHSG (saham Indonesia) berisiko tertekan bila dana ditarik dari negara berkembang.",
            "Tekanan ini kemungkinan mereda setelah penutupan posisi selesai. Arah suku bunga BI diperkirakan tidak berubah karena keputusan Jepang.",
            "Saham dan obligasi Amerika Serikat berisiko terkena aksi jual dari penutupan posisi berbasis yen. Jalur bunga The Fed diperkirakan tidak terpengaruh langsung.",
            "Dampaknya ke pasar Amerika Serikat kemungkinan bersifat sementara, selama bank sentral Jepang tidak terus menaikkan bunga.",
            "Yen berpotensi menguat terhadap dolar, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung menurun.",
            "Pinjaman yen diperkirakan lebih mahal bagi pembeli aset di luar Jepang, sehingga aliran dana global berpotensi lebih berhati-hati.",
        )
    return _pack(
        f"Suku bunga Jepang yang lebih rendah dari {vs} berpotensi menghidupkan kembali pinjaman yen murah untuk membeli aset luar negeri. Rupiah, harga SBN (surat utang negara), dan IHSG (saham Indonesia) berpeluang mendapat aliran dana tambahan.",
        "Dukungan ini kemungkinan bertahan selama bunga Jepang tetap rendah. Arah suku bunga BI diperkirakan tidak berubah karena keputusan Jepang.",
        "Saham Amerika Serikat berpotensi mendapat aliran dana dari pinjaman yen. Jalur bunga The Fed diperkirakan tidak terpengaruh langsung.",
        "Saham yang dibiayai yen kemungkinan tetap peka terhadap perubahan bunga Jepang berikutnya.",
        "Yen berpotensi melemah, sementara selera risiko (minat pada aset yang imbal hasilnya tidak pasti) cenderung membaik.",
        "Pinjaman yen diperkirakan tetap murah selama bank sentral Jepang tidak berbalik menaikkan bunga.",
    )


def _eu_rate(up, vs):
    word = "lebih tinggi" if up else "lebih rendah"
    return _limited("eurozone", {
        "id_pendek": f"Suku bunga ECB yang {word} dari {vs} diperkirakan berdampak terbatas ke rupiah, harga SBN (surat utang negara), dan IHSG (saham Indonesia), karena acuan dana global tetap dolar.",
        "global_pendek": (f"Euro berpotensi menguat terhadap dolar karena bunga Eropa {word} dari {vs}. Selera risiko global diperkirakan tidak banyak berubah."
                          if up else
                          f"Euro berpotensi melemah terhadap dolar karena bunga Eropa {word} dari {vs}. Selera risiko global diperkirakan tidak banyak berubah."),
        "global_panjang": ("Biaya pinjaman di Eropa diproyeksikan lebih mahal bagi perusahaan setempat. Arah dolar kemungkinan tetap lebih ditentukan oleh The Fed."
                           if up else
                           "Biaya pinjaman di Eropa diproyeksikan lebih ringan bagi perusahaan setempat. Arah dolar kemungkinan tetap lebih ditentukan oleh The Fed."),
    })


def _other_lines(f, up):
    place = f["place"]
    word = "lebih kuat" if up else "lebih lemah"
    return _limited(place, {
        "global_pendek": f"Data {place} yang {word} dari {f['vs']} diperkirakan berdampak terbatas ke dolar dan selera risiko (minat pada aset yang imbal hasilnya tidak pasti) global.",
        "global_panjang": f"Pengaruhnya kemungkinan terasa terutama pada perusahaan dan perdagangan yang terkait langsung dengan {place}.",
    })


def _strip_fact(f, text):
    """Buang nama indikator kalau masih menempel di depan baris."""
    text = " ".join((text or "").split())
    for prefix in (f"{f['title']} {f['place']}:", f"{f['title']}:"):
        if text.lower().startswith(prefix.lower()):
            text = text[len(prefix):].strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


def market_views(ev):
    f = _facts(ev)
    lines = _market_lines(f)
    return {k: _clip(_strip_fact(f, lines.get(k)), 720) for k in MARKET_KEYS}

def build_macro_read(ev):
    read = market_views(ev)
    read["ringkasan"] = rule_analysis(ev)
    return read


def _parse_llm_json(text):
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    ring = data.get("ringkasan")
    if not isinstance(ring, str) or not ring.strip():
        return None
    out = {"ringkasan": " ".join(ring.split())}
    for key in MARKET_KEYS:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = " ".join(val.split())
    return out


def _merge_read(rule, llm):
    if not isinstance(llm, dict):
        return rule
    out = dict(rule)
    for key in ("ringkasan",) + MARKET_KEYS:
        val = llm.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = " ".join(val.split())
    return out


def llm_analysis(ev, level, read, next_txt):
    """Minta Claude menulis sinyal makro. None kalau tidak ada key atau balasan gagal."""
    if not ANTHROPIC_KEY:
        return None
    payload = {k: ev.get(k) for k in ("title", "country", "period", "actual", "forecast",
                                       "previous", "unit", "scale", "source")}
    peta = {k: read.get(k) for k in ("ringkasan",) + MARKET_KEYS}
    prompt = (
        "Kamu menjelaskan rilis ekonomi dalam bahasa Indonesia yang formal, padat, dan lugas.\n"
        "Jangan pakai kencang, melaju, melonjak, atau motor pertumbuhan. "
        "Pakai padanan formal: lebih cepat, meningkat, menurun.\n"
        "Jangan pakai kata stance, siklus, kanal, momentum, disinflasi, durasi, atau rezim. "
        "Kalau perlu menyebut bunga, dolar, rupiah, saham, atau harga barang, pakai kata itu saja.\n"
        "Gunakan HANYA angka yang diberikan. Jangan mengarang data lain. Jangan menyuruh beli atau jual.\n"
        "Balas HANYA JSON valid, tanpa markdown, dengan kunci:\n"
        "ringkasan: fakta sekali saja. Nama indikator, angkanya, dan artinya sehari-hari "
        "(lebih banyak orang dapat kerja, harga naik lebih cepat, bunga lebih tinggi). "
        "Jangan tulis akibat ke rupiah, bunga, saham, atau dolar di ringkasan.\n"
        "id_pendek, id_panjang, us_pendek, us_panjang, global_pendek, global_panjang: "
        "masing-masing DUA sampai TIGA kalimat utuh. Jangan dipotong di tengah. "
        "Kalau rilis ini tidak berdampak langsung ke suatu pasar, cukup SATU kalimat bahwa dampaknya diperkirakan terbatas.\n"
        "Setiap horizon memuat: arah dampak yang diproyeksikan, mengapa untuk jenis indikator ini, "
        "dan salurannya. Indonesia: rupiah, SBN (surat utang negara), IHSG (saham Indonesia), dan BI. "
        "Amerika: imbal hasil surat utang, saham, dan The Fed. "
        "Global: dolar, selera risiko (minat menempatkan dana pada aset yang imbal hasilnya tidak pasti), "
        "dan perdagangan barang.\n"
        "Jangan ulang pola yang sama seperti 'IHSG naik, rupiah naik' di setiap horizon. "
        "Data tenaga kerja, pertumbuhan, inflasi, dan suku bunga tidak boleh memakai kalimat yang sama.\n"
        "Jangan ulang nama indikator. Jangan ulang kalimat fakta dari ringkasan. "
        "PENTING: dampak ke pasar dan kebijakan adalah PROYEKSI, bukan kepastian. "
        "Tulis dengan frasa seperti berpotensi, diperkirakan, diproyeksikan, cenderung, berisiko, berpeluang, "
        "atau membuka ruang. Jangan menulis seolah pasar sudah bergerak atau bank sentral sudah memutuskan "
        "(salah: 'Rupiah melemah hari ini', 'BI menahan bunga'; benar: 'Rupiah berpotensi tertekan', "
        "'BI diperkirakan menahan bunga'). Fakta rilis (actual, forecast, previous) tetap ditulis pasti.\n"
        "Jika forecast kosong, pembandingnya adalah rilis sebelumnya, jadi jangan menyebut 'perkiraan'.\n"
        "Jangan pakai kalimat pengisi.\n"
        "Jangka pendek artinya hari rilis. Jangka panjang artinya beberapa bulan ke depan.\n"
        "\n"
        f"Data: {json.dumps(payload, ensure_ascii=False)}\n"
        f"Kategori dampak ke Indonesia: {level}\n"
        f"Rilis berikutnya: {next_txt}\n"
        "Peta berikut hanya supaya efek yang penting tidak terlewat. Jangan disalin kata per kata.\n"
        f"Peta: {json.dumps(peta, ensure_ascii=False)}"
    )
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": CLAUDE_MODEL, "max_tokens": 2400,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        parsed = _parse_llm_json(text)
        if not parsed:
            log.warning("Claude tidak mengembalikan JSON lengkap, pakai analisis aturan")
        return parsed
    except Exception as e:
        log.warning("Claude API gagal, pakai analisis aturan: %s", e)
        return None


def _market_fields(read):
    """Satu kolom per horizon supaya beberapa kalimat tidak terpotong batas 1024 karakter Discord."""
    rows = (
        ("Indonesia · jangka pendek", "id_pendek"),
        ("Indonesia · jangka panjang", "id_panjang"),
        ("Amerika · jangka pendek", "us_pendek"),
        ("Amerika · jangka panjang", "us_panjang"),
        ("Global · jangka pendek", "global_pendek"),
        ("Global · jangka panjang", "global_panjang"),
    )
    return [{"name": name, "value": _clip(read[key], 1000), "inline": False} for name, key in rows]


def _embed_weight(embed):
    total = len(embed.get("title") or "") + len(embed.get("description") or "")
    total += len((embed.get("footer") or {}).get("text") or "")
    for field in embed.get("fields") or []:
        total += len(field.get("name") or "") + len(str(field.get("value") or ""))
    return total


def _fit_embed(embed, limit=5600):
    while _embed_weight(embed) > limit and len(embed.get("description") or "") > 240:
        embed["description"] = _clip(embed["description"], max(240, len(embed["description"]) - 180))
    return embed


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


def discord(embeds, content=None, png=None):
    for i in range(0, len(embeds), 10):  # max 10 embed per pesan
        body = {"embeds": embeds[i:i + 10], "username": "Macro Calendar Bot"}
        if content and i == 0:
            body["content"] = content
        if DRY_RUN or not WEBHOOK:
            print(json.dumps(body, indent=2, ensure_ascii=False))
            if png:
                Path("/tmp/chart_preview.png").write_bytes(png)
            continue
        for _ in range(3):
            if png and i == 0:  # kirim gambar grafik sebagai lampiran
                r = requests.post(WEBHOOK, timeout=60,
                                  data={"payload_json": json.dumps(body)},
                                  files={"files[0]": ("chart.png", png, "image/png")})
            else:
                r = requests.post(WEBHOOK, json=body, timeout=30)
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
def fetch_events(now, back_days=2, fwd_days=2):
    """Default rentang pendek (±2 hari) supaya tiap run ringan."""
    params = {
        "from": (now - dt.timedelta(days=back_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "to": (now + dt.timedelta(days=fwd_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "countries": COUNTRIES,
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


def chart_points(ev, now, months=12):
    """Satu angka per bulan. Kalender TradingView dipotong 2000 event, jadi diambil per potongan."""
    k = series_key(ev)
    by_month = {}
    end = now
    for _ in range(14):
        batch = fetch_events(end, back_days=45, fwd_days=0)
        if not batch:
            break
        for e in batch:
            if series_key(e) != k or e.get("actual") is None:
                continue
            when = parse_dt(e["date"]).astimezone(WIB)
            key = (when.year, when.month)
            prev = by_month.get(key)
            if prev is None or e["date"] > prev["date"]:
                by_month[key] = e
        oldest = min(parse_dt(e["date"]) for e in batch)
        nxt = oldest - dt.timedelta(hours=1)
        if nxt >= end or (now - nxt).days > 420 or len(by_month) >= months:
            break
        end = nxt
    when = parse_dt(ev["date"]).astimezone(WIB)
    by_month[(when.year, when.month)] = ev
    return sorted(by_month.values(), key=lambda e: e["date"])[-months:]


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
    badge = move_badge(ev)
    news = (badge or {}).get("news")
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
        _place_note(ax, fig, (when, val), f"{val:.2f}{suffix}", offsets, occupied, **value_style)
    if show_marks:
        for idx, kind, prefer in ((peak_i, "Puncak", 1), (trough_i, "Dasar", -1)):
            when = x[idx]
            label = f"{kind} {BULAN[when.month - 1]} {when.year}"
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
    ax.set_xticklabels([f"{BULAN[d.month - 1]}\n{d.year}" for d in x], fontsize=8, color="#555555")
    ax.tick_params(axis="x", length=0, pad=4)
    ax.tick_params(axis="y", colors="#666666", labelsize=9, length=0)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.2f}{suffix}"))
    fig.text(0.06, 0.955, ev["title"], fontsize=15, fontweight="bold", color=BRAND_DARK)
    fig.text(0.06, 0.915, f"{ev.get('country')} · {len(pts)} bulan terakhir · sumber: TradingView",
             fontsize=9, color="#777777")
    ax.legend(loc="upper right", frameon=False, fontsize=9, labelcolor=BRAND_DARK)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.84, bottom=0.16)
    buf = _io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def release_embed(ev, events, now):
    level, _ = classify(ev)
    emoji, color = LEVEL_STYLE[level]
    nxt = next_release(ev, events, now)
    rule = build_macro_read(ev)
    read = _merge_read(rule, llm_analysis(ev, level, rule, nxt))
    d, diff, base = surprise(ev)
    surp = "–" if diff is None else ("sesuai" if d == 0 else f"{round(diff, 4):+g} vs {base}")
    summary, _badge = _with_move(read["ringkasan"], ev)
    embed = {
        "title": f"{emoji} {FLAGS.get(ev['country'], ev['country'])} {ev['title']}"
                 + (f" ({ev['period']})" if ev.get("period") else ""),
        "color": color,
        "description": _clip(summary, 1500),
        "fields": [
            {"name": "Actual", "value": f"**{fmt_val(ev, 'actual')}**", "inline": True},
            {"name": "Forecast", "value": fmt_val(ev, "forecast"), "inline": True},
            {"name": "Previous", "value": fmt_val(ev, "previous"), "inline": True},
            {"name": "Selisih", "value": surp, "inline": True},
            {"name": "Dampak", "value": level, "inline": True},
            {"name": "Rilis", "value": _short_wib(parse_dt(ev["date"])), "inline": True},
            {"name": "Next update", "value": nxt, "inline": False},
            *_market_fields(read),
        ],
        "footer": {"text": " · ".join(x for x in ["Sumber: TradingView", ev.get("source"),
                                                     "bukan rekomendasi investasi"] if x)},
    }
    return _fit_embed(embed)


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


def send_daily_preview(now):
    events = fetch_events(now, back_days=1, fwd_days=7)
    embeds = daily_preview_embeds(events, now)
    discord(embeds)
    if not DRY_RUN:
        st = load_state()
        st["preview_date"] = str(now.astimezone(WIB).date())
        save_state(st)
    log.info("Jadwal harian terkirim (%d bagian)", len(embeds))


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
        if LEVEL_RANK[classify(ev)[0]] < min_rank:
            log.info("CATCHUP: %s di bawah ambang, dilewati", ev.get("title"))
            continue
        log.info("CATCHUP: mengirim %s %s (%s)", ev.get("country"), ev.get("title"), ev.get("date"))
        badge = move_badge(ev)
        log.info("CATCHUP gerak: %s", badge["text"] if badge else "tanpa pembanding")
        embed = release_embed(ev, evs, now)
        log.info("CATCHUP ringkasan: %s", embed.get("description"))
        for field in embed.get("fields") or []:
            if "jangka" in (field.get("name") or ""):
                log.info("CATCHUP %s: %s", field["name"], (field.get("value") or "").replace("\n", " | "))
        png = make_chart(ev, now)
        if png:
            embed["image"] = {"url": "attachment://chart.png"}
        discord([embed], png=png)
        posted.add(str(eid))
    if not DRY_RUN:
        st["posted"] = list(posted)
        save_state(st)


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
    badge = move_badge(ev)
    log.info("TES gerak: %s", badge["text"] if badge else "tanpa pembanding")
    embed = release_embed(ev, evs, now)
    embed["title"] = "🧪 TES · " + embed["title"]
    log.info("TES ringkasan: %s", embed.get("description"))
    for field in embed.get("fields") or []:
        if field.get("name") in ("Actual",) or "jangka" in (field.get("name") or ""):
            log.info("TES %s: %s", field["name"], (field.get("value") or "").replace("\n", " | "))
    png = make_chart(ev, now)
    if png:
        embed["image"] = {"url": "attachment://chart.png"}
    discord([embed], png=png)
    if SHEETS_URL or DRY_RUN:
        push_sheets([sheet_row(ev)], now)  # aman: baris yang sama tidak akan tercatat dua kali


# ---------------------------------------------------------------- main
def main():
    now = dt.datetime.now(dt.timezone.utc)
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
            discord(daily_preview_embeds(events, now))
        st["preview_date"] = str(today)

    # 2) pengingat ±30 menit sebelum event TINGGI
    for ev in events:
        t = parse_dt(ev["date"])
        if (SEND_REMINDER and ev["id"] not in reminded and ev.get("actual") is None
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
    for ev in released:
        if LEVEL_RANK[classify(ev)[0]] >= min_rank:
            embed = release_embed(ev, events, now)
            png = make_chart(ev, now)
            if png:
                embed["image"] = {"url": "attachment://chart.png"}
            discord([embed], png=png)
            sheet_rows.append(sheet_row(ev))
        posted.add(ev["id"])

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
