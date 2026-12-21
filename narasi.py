#!/usr/bin/env python3
"""
Narasi rilis per indikator (tanpa AI)
-------------------------------------
Setiap rilis dijelaskan dalam satu paragraf yang mengikuti logika indikatornya sendiri,
dengan kerangka 5W+1H (unsur yang datanya tidak ada dilewati):

  Who   lembaga perilis (BPS, BLS, NBS, Bank Indonesia, ...)
  When  hari, tanggal, dan jam rilis (WIB)
  What  indikator, periode data, angka actual vs proyeksi vs previous
  Where negara (tersirat dari nama lembaga/indikator)
  Why   mengapa indikator ini penting dan dicermati pasar (BUKAN penyebab pergerakan)
  How   proyeksi dampaknya ke kebijakan dan pasar (saham per sektor, obligasi, mata uang,
        komoditas). Indonesia disebut hanya kalau saluran dampaknya jelas.

Ditambah kalimat tren yang dihitung dari riwayat rilis (tertinggi/terendah sejak ...,
naik/turun N kali berturut-turut, berbalik arah, zona ekspansi PMI, dst).

Semua dampak pasar ditulis sebagai proyeksi (berpotensi, cenderung, berisiko, berpeluang).
Fakta rilis ditulis pasti. Tidak ada nama saham, hanya sektor.

Fungsi utama:
  susun(ev, riwayat)  -> {"poin", "teks", "banding", "kabar", "profil"}
  kabar(ev)           -> "good" / "bad" / "neutral" (warna garis embed dan grafik)
  nilai(ev, v)        -> angka berformat Indonesia lengkap dengan satuan
"""
import datetime as dt
import re
import statistics
from dataclasses import dataclass
from zoneinfo import ZoneInfo

WIB = ZoneInfo("Asia/Jakarta")
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
         "September", "Oktober", "November", "Desember"]
BULAN_EN = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
ANGKA_KATA = {2: "dua", 3: "tiga", 4: "empat", 5: "lima", 6: "enam", 7: "tujuh", 8: "delapan",
              9: "sembilan", 10: "sepuluh", 11: "sebelas", 12: "dua belas"}
URUTAN = {2: "kedua", 3: "ketiga", 4: "keempat", 5: "kelima", 6: "keenam", 7: "ketujuh",
          8: "kedelapan", 9: "kesembilan", 10: "kesepuluh"}


# ================================================================ format angka
def _parse(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _desimal(ev):
    """Jumlah desimal yang dipakai untuk satu rilis: ikut angka paling presisi (maks. 2)."""
    d = 0
    for k in ("actual", "forecast", "previous"):
        v = ev.get(k)
        if _num(v):
            s = f"{abs(v):.4f}".rstrip("0")
            d = max(d, len(s.split(".")[1]) if "." in s else 0)
    return min(d, 2)


def angka(v, d=0):
    """1234.5 -> '1.234,5' (format Indonesia), tanpa tanda minus."""
    s = f"{abs(v):,.{d}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


_SKALA = {"K": "ribu", "M": "juta", "B": "miliar", "T": "triliun"}
_MATA_UANG = {"$": "US$", "€": "€", "¥": "¥", "CNY": "yuan", "£": "£"}


def nilai(ev, v, d=None, tanda=False):
    """Angka + satuan, mis. '41,8%', 'US$147,9 miliar', '-6 ribu', '55,7'."""
    if not _num(v):
        return "–"
    d = _desimal(ev) if d is None else d
    unit = (ev.get("unit") or "").strip()
    scale = (ev.get("scale") or "").strip()
    sign = "-" if v < 0 and round(abs(v), d) != 0 else ("+" if tanda and v > 0 else "")
    n = angka(v, d)
    if unit == "%":
        return f"{sign}{n}%"
    kata = _SKALA.get(scale, scale)
    kata = f" {kata}" if kata else ""
    if unit in ("$", "€", "¥", "£"):
        return f"{sign}{_MATA_UANG[unit]}{n}{kata}"
    if unit == "CNY":
        return f"{sign}{n}{kata} yuan"
    if unit:
        return f"{sign}{n}{kata} {unit}"
    return f"{sign}{n}{kata}"


# ================================================================ waktu dan periode
def kapan(ev):
    w = _parse(ev["date"]).astimezone(WIB)
    return f"{HARI[w.weekday()]}, {w.day} {BULAN[w.month - 1]} {w.year} pukul {w:%H:%M} WIB"


def periode(ev):
    """'Nov. 2026' -> 'November 2026', 'Q3' -> 'kuartal III 2026', 'Nov/28' -> 'pekan hingga 28 November'."""
    p = (ev.get("period") or "").strip()
    rel = _parse(ev["date"]).astimezone(WIB)
    m = re.match(r"(?i)^([a-z]{3})[a-z]*\.?\s*(\d{4})?$", p)
    if m and m.group(1).lower() in BULAN_EN:
        mon = BULAN_EN[m.group(1).lower()]
        year = int(m.group(2)) if m.group(2) else (rel.year - 1 if mon > rel.month else rel.year)
        return f"{BULAN[mon - 1]} {year}"
    m = re.match(r"(?i)^q([1-4])\s*(\d{4})?$", p)
    if m:
        q = int(m.group(1))
        year = int(m.group(2)) if m.group(2) else (rel.year - 1 if q * 3 > rel.month else rel.year)
        return f"kuartal {['I', 'II', 'III', 'IV'][q - 1]} {year}"
    m = re.match(r"(?i)^([a-z]{3})[a-z]*\.?\s*/\s*(\d{1,2})$", p)
    if m and m.group(1).lower() in BULAN_EN:
        return f"pekan hingga {int(m.group(2))} {BULAN[BULAN_EN[m.group(1).lower()] - 1]}"
    if re.fullmatch(r"\d{4}", p):
        return f"tahun {p}"
    return ""


def tahun_periode(ev):
    """Tahun milik periode data (bukan tahun rilis): data Desember 2025 yang rilis Januari 2026 = 2025."""
    p = (ev.get("period") or "").strip()
    rel = _parse(ev["date"]).astimezone(WIB)
    m = re.search(r"(\d{4})", p)
    if m:
        return int(m.group(1))
    m = re.match(r"(?i)^([a-z]{3})", p)
    if m and m.group(1).lower() in BULAN_EN:
        return rel.year - 1 if BULAN_EN[m.group(1).lower()] > rel.month else rel.year
    m = re.match(r"(?i)^q([1-4])", p)
    if m:
        return rel.year - 1 if int(m.group(1)) * 3 > rel.month else rel.year
    return rel.year


def _label_waktu(ev):
    """Penanda waktu untuk kalimat 'sejak ...': periode data, atau bulan rilis."""
    p = periode(ev)
    if p and not p.startswith("pekan"):
        return p
    w = _parse(ev["date"]).astimezone(WIB)
    return f"{BULAN[w.month - 1]} {w.year}"


def frekuensi(hist):
    """'pekan' / 'bulan' / 'kuartal' / 'tahun' dari periode data; kalau tidak jelas, dari jarak antar-rilis."""
    per = periode(hist[-1]) if hist else ""
    if per.startswith("kuartal"):
        return "kuartal"
    if per.startswith("pekan"):
        return "pekan"
    if per.startswith("tahun"):
        return "tahun"
    if per and per.split()[0] in BULAN:
        return "bulan"
    if len(hist) < 3:
        return "periode"
    gaps = [(_parse(b["date"]) - _parse(a["date"])).days for a, b in zip(hist, hist[1:])]
    g = statistics.median(gaps)
    if g <= 10:
        return "pekan"
    if g <= 45:
        return "bulan"
    if g <= 120:
        return "kuartal"
    return "periode"


# ================================================================ lembaga perilis
_PERILIS = [
    (None, "bureau of labour statistics", "Biro Statistik Tenaga Kerja AS (BLS)"),
    (None, "bls", "Biro Statistik Tenaga Kerja AS (BLS)"),
    ("US", "department of labour", "Departemen Tenaga Kerja AS"),
    (None, "bureau of economics analysis", "Biro Analisis Ekonomi AS (BEA)"),
    (None, "census bureau", "Biro Sensus AS"),
    (None, "institute for supply management", "Institute for Supply Management (ISM)"),
    (None, "university of michigan", "Universitas Michigan"),
    (None, "automatic data processing", "ADP"),
    (None, "national association of realtors", "Asosiasi Realtor Nasional AS (NAR)"),
    (None, "national federation of independent business", "Federasi Bisnis Independen Nasional AS (NFIB)"),
    (None, "federal reserve bank of cleveland", "The Fed Cleveland"),
    ("US", "federal reserve", "The Fed"),
    (None, "statistics indonesia", "Badan Pusat Statistik (BPS)"),
    ("ID", "central bank", "Bank Indonesia"),
    ("CN", "central bank", "Bank Sentral China (PBoC)"),
    ("JP", "central bank", "Bank of Japan"),
    (None, "general administration of customs", "Administrasi Umum Kepabeanan China (GACC)"),
    (None, "national bureau of statistics", "Biro Statistik Nasional China (NBS)"),
    ("CN", "ministry of commerce", "Kementerian Perdagangan China"),
    (None, "european central bank", "Bank Sentral Eropa (ECB)"),
    (None, "eurostat", "Eurostat"),
    (None, "lseg/ipsos", "LSEG/Ipsos"),
]


def sumber_singkat(ev):
    """'BLS', 'BPS', 'Bank Indonesia' ... untuk footer."""
    nama = perilis(ev)
    m = re.search(r"\(([^)]+)\)$", nama)
    return m.group(1) if m else (nama or (ev.get("source") or ""))


def perilis(ev):
    src = (ev.get("source") or "").lower()
    c = ev.get("country")
    for cc, key, name in _PERILIS:
        if (cc is None or cc == c) and key in src:
            return name
    return ""


_NEGARA = {"ID": "Indonesia", "US": "AS", "CN": "China", "EU": "kawasan euro", "JP": "Jepang", "GB": "Inggris",
           "CA": "Kanada", "DE": "Jerman", "FR": "Prancis", "IT": "Italia"}
_BANK = {"ID": "Bank Indonesia", "US": "The Fed", "CN": "PBoC", "EU": "ECB", "JP": "Bank of Japan",
         "GB": "Bank of England", "CA": "Bank of Canada", "DE": "ECB", "FR": "ECB", "IT": "ECB"}


# ================================================================ profil indikator
@dataclass
class Profil:
    id: str
    negara: str                    # "US", "ID", "CN", "EU", atau "*" (semua)
    cocok: tuple                   # alternatif: tiap alternatif = tuple kata yang wajib ada
    nama: object                   # str, atau list (kata_kunci, nama) yang dicek berurutan
    jenis: str                     # pertumbuhan / tingkat / perubahan / neraca / jumlah / indeks / pmi / rate
    baik_naik: object              # True: naik = kabar baik, False: naik = kabar buruk, None: netral
    kenapa: object = ""            # str, atau list (kata_kunci, kalimat)
    naik: str = ""                 # dampak bila actual di atas pembanding. {vs} = 'dari perkiraan' dst
    turun: str = ""
    id_naik: str = ""              # kalimat dampak ke Indonesia (hanya bila saluran jelas)
    id_turun: str = ""
    larang: tuple = ()             # kata yang tidak boleh ada di judul
    modifier: bool = True          # tambahkan 'inti', 'bulanan', 'tahunan', ... ke nama
    bank: str = ""                 # untuk jenis 'rate': ID / US / CN / EU / JP

    def match(self, country, title):
        if self.negara not in ("*", country):
            return False
        if any(w in title for w in self.larang):
            return False
        return any(all(w in title for w in alt) for alt in self.cocok)


# ---- kalimat dampak yang dipakai bersama untuk data AS
_US_HAWK = ("Peluang pemangkasan bunga The Fed berpotensi mengecil, sehingga yield UST dan dolar AS cenderung "
            "menguat; saham teknologi dan sektor sensitif suku bunga berisiko tertekan.")
_US_DOVE = ("Ekspektasi pemangkasan bunga The Fed berpotensi menguat, sehingga yield UST dan dolar AS cenderung "
            "melemah; saham sektor sensitif suku bunga berpeluang terangkat.")
_ID_HAWK = "Bagi Indonesia, dolar yang menguat berisiko menekan rupiah dan memicu arus keluar asing dari SBN."
_ID_DOVE = "Bagi Indonesia, dolar yang melemah berpeluang mendukung rupiah dan arus masuk asing ke SBN."
_ID_KOMODITAS_NAIK = ("Bagi Indonesia, kondisi ini berpeluang mengangkat saham komoditas seperti batu bara dan "
                      "nikel, serta menopang ekspor dan rupiah.")
_ID_KOMODITAS_TURUN = ("Bagi Indonesia, kondisi ini berisiko membebani saham komoditas dan prospek ekspor batu "
                       "bara, nikel, dan CPO.")


def _h(alasan):
    return _US_HAWK


def _d(alasan):
    return _US_DOVE


# ---- rotasi aset: ke mana dana berpotensi berpindah (jangka pendek), lalu skenario bila berlanjut
ROTASI = {
    "us_kuat": "Dana berpotensi kembali ke dolar AS dan UST tenor pendek, sementara emas (XAU) dan saham "
               "teknologi rawan aksi ambil untung. Bila ekonomi tetap kuat, saham siklikal seperti perbankan "
               "dan industri cenderung lebih diuntungkan.",
    "us_lemah": "Dana berpotensi masuk ke emas (XAU), UST tenor panjang, dan saham teknologi. Bila berlanjut "
                "jadi perlambatan, emas dan UST tetap diuntungkan, sementara saham teknologi bisa ditinggalkan "
                "ke sektor defensif.",
    "us_inflasi": "Dana berpotensi bergeser ke dolar AS dan UST tenor pendek; emas (XAU) cenderung tertekan "
                  "dalam jangka pendek. Bila inflasi bertahan tinggi, saham energi dan komoditas cenderung "
                  "lebih tahan.",
    "us_disinflasi": "Dana berpotensi masuk ke UST tenor panjang, emas (XAU), dan saham teknologi. Bila "
                     "disinflasi berlanjut, saham growth dan obligasi tenor panjang cenderung diuntungkan "
                     "lebih lama.",
    "us_tumbuh": "Dana berpotensi masuk ke saham siklikal (industri, konsumsi, perbankan) dan dolar AS, "
                 "sementara UST dan emas (XAU) cenderung kurang diminati. Bila momentum berlanjut, saham "
                 "siklikal berpeluang mengungguli sektor defensif.",
    "us_melambat": "Dana berpotensi beralih ke UST, emas (XAU), dan saham defensif seperti utilitas dan "
                   "kesehatan. Bila perlambatan berlanjut, rotasi ke aset aman cenderung bertahan.",
    "cn_naik": "Dana berpotensi mengalir ke komoditas industri (tembaga, bijih besi, batu bara) dan saham "
               "Asia berbasis ekspor. Bila pemulihan China berlanjut, saham komoditas dan mata uang Asia "
               "cenderung ikut diuntungkan.",
    "cn_turun": "Dana berpotensi keluar dari komoditas industri dan saham Asia ke aset aman seperti UST dan "
                "emas (XAU). Bila pelemahan berlanjut, ekspektasi stimulus Beijing bisa menahan penurunan "
                "lebih dalam.",
    "id_ketat": "Dana berpotensi bergeser dari SBN tenor panjang dan saham konsumsi ke instrumen tenor pendek "
                "seperti SRBI dan deposito. Bila inflasi bertahan tinggi, saham komoditas dan energi "
                "cenderung lebih tahan.",
    "id_longgar": "Dana berpotensi masuk ke SBN tenor panjang serta saham perbankan, properti, dan konsumsi. "
                  "Bila BI kemudian memangkas bunga, rotasi ke saham sensitif suku bunga cenderung berlanjut.",
    "id_tumbuh": "Dana asing berpotensi masuk ke IHSG, terutama saham perbankan besar dan konsumsi. Bila "
                 "momentum berlanjut, saham siklikal domestik cenderung mengungguli sektor defensif.",
    "id_melambat": "Dana berpotensi beralih ke SBN dan saham defensif seperti barang konsumsi pokok dan "
                   "telekomunikasi. Bila perlambatan berlanjut, ekspektasi pelonggaran BI dapat menopang SBN "
                   "lebih lama.",
    "id_eksternal_naik": "Dana asing berpotensi lebih nyaman masuk ke SBN dan aset rupiah. Bila surplus "
                         "bertahan, saham eksportir komoditas ikut diuntungkan.",
    "id_eksternal_turun": "Dana asing berpotensi menahan diri dari aset rupiah, sementara permintaan dolar "
                          "cenderung naik. Bila berlanjut, emiten berpendapatan dolar cenderung lebih tahan "
                          "dibanding importir.",
    "id_konsumsi_naik": "Dana berpotensi masuk ke saham ritel, barang konsumsi, dan otomotif. Bila daya beli "
                        "terus membaik, saham perbankan dengan kredit konsumer ikut diuntungkan.",
    "id_konsumsi_turun": "Dana berpotensi keluar dari saham ritel dan konsumsi diskresioner ke barang konsumsi "
                         "pokok yang lebih defensif. Bila pelemahan berlanjut, ekspektasi pelonggaran BI dapat "
                         "menopang SBN.",
    # keputusan suku bunga
    "rate_us_ketat": "Dana berpotensi masuk ke dolar AS dan UST tenor pendek, sementara emas (XAU) dan saham "
                     "teknologi rawan tertekan.",
    "rate_us_longgar": "Dana berpotensi masuk ke emas (XAU), saham teknologi, dan aset negara berkembang. Bila "
                       "siklus pelonggaran berlanjut, obligasi tenor panjang dan saham small-cap cenderung "
                       "ikut diuntungkan.",
    "rate_id_ketat": "Dana berpotensi bergeser ke instrumen tenor pendek seperti SRBI dan deposito, sementara "
                     "saham perbankan dan properti rawan dilepas.",
    "jp_longgar": "Dana murah berbasis yen berpotensi terus mengalir ke aset berisiko global, termasuk saham dan "
                  "obligasi negara berkembang.",
    "rate_jp_ketat": "Dana berpotensi masuk ke yen sebagai aset aman, sementara aset berisiko global rawan "
                     "dilepas.",
}
ROTASI["rate_id_longgar"] = ("Dana berpotensi masuk ke SBN tenor panjang serta saham perbankan, properti, dan "
                             "konsumsi. Bila siklus pelonggaran berlanjut, saham sensitif suku bunga cenderung "
                             "terus diuntungkan.")
ROTASI["rate_cn_longgar"] = ROTASI["cn_naik"]
ROTASI["rate_cn_ketat"] = ROTASI["cn_turun"]

# Potensi arah tiap aset untuk skenario rotasi di atas. +1 = berpotensi naik, -1 = berpotensi turun.
POTENSI = {
    "us_kuat": [("Dolar AS", 1), ("Yield UST", 1), ("Emas", -1), ("Saham teknologi", -1), ("Rupiah", -1),
                ("Harga SBN", -1)],
    "us_lemah": [("Dolar AS", -1), ("Yield UST", -1), ("Emas", 1), ("Saham teknologi", 1), ("Rupiah", 1),
                 ("Harga SBN", 1)],
    "us_inflasi": [("Dolar AS", 1), ("Yield UST", 1), ("Emas", -1), ("Saham energi", 1), ("Rupiah", -1),
                   ("Harga SBN", -1)],
    "us_disinflasi": [("Dolar AS", -1), ("Yield UST", -1), ("Emas", 1), ("Saham teknologi", 1), ("Rupiah", 1),
                      ("Harga SBN", 1)],
    "us_tumbuh": [("Dolar AS", 1), ("Yield UST", 1), ("Saham siklikal", 1), ("Emas", -1)],
    "us_melambat": [("Yield UST", -1), ("Emas", 1), ("Saham defensif", 1), ("Saham siklikal", -1)],
    "cn_naik": [("Komoditas industri", 1), ("Saham komoditas RI", 1), ("Mata uang Asia", 1), ("Rupiah", 1)],
    "cn_turun": [("Komoditas industri", -1), ("Saham komoditas RI", -1), ("Emas", 1), ("Rupiah", -1)],
    "id_ketat": [("Rupiah", 1), ("Harga SBN", -1), ("Saham konsumsi", -1), ("SRBI & deposito", 1)],
    "id_longgar": [("Harga SBN", 1), ("Saham perbankan", 1), ("Saham properti", 1), ("Saham konsumsi", 1)],
    "id_tumbuh": [("IHSG", 1), ("Saham perbankan", 1), ("Saham konsumsi", 1)],
    "id_melambat": [("IHSG", -1), ("Harga SBN", 1), ("Saham defensif", 1)],
    "id_eksternal_naik": [("Rupiah", 1), ("Harga SBN", 1), ("Saham eksportir komoditas", 1)],
    "id_eksternal_turun": [("Rupiah", -1), ("Harga SBN", -1), ("Emiten berpendapatan dolar", 1)],
    "id_konsumsi_naik": [("Saham ritel", 1), ("Saham konsumsi", 1), ("Saham otomotif", 1)],
    "id_konsumsi_turun": [("Saham ritel", -1), ("Saham konsumsi pokok", 1), ("Harga SBN", 1)],
    "jp_longgar": [("Yen", -1), ("Aset berisiko global", 1)],
    "rate_us_ketat": [("Dolar AS", 1), ("Yield UST", 1), ("Emas", -1), ("Saham teknologi", -1), ("Rupiah", -1)],
    "rate_us_longgar": [("Dolar AS", -1), ("Emas", 1), ("Saham teknologi", 1), ("Rupiah", 1), ("Harga SBN", 1)],
    "rate_id_ketat": [("Rupiah", 1), ("Harga SBN", -1), ("Saham perbankan", -1), ("Saham properti", -1)],
    "rate_id_longgar": [("Harga SBN", 1), ("Saham perbankan", 1), ("Saham properti", 1), ("Rupiah", -1)],
    "rate_jp_ketat": [("Yen", 1), ("Aset berisiko global", -1), ("IHSG & SBN", -1)],
}
POTENSI["rate_cn_longgar"] = POTENSI["cn_naik"]
POTENSI["rate_cn_ketat"] = POTENSI["cn_turun"]

# profil -> (rotasi bila actual di atas pembanding, rotasi bila di bawah)
_ROTASI_PROFIL = {}
for _ids, _pair in (
        (("us_nfp", "us_adp", "us_jolts", "us_ism_jobs"), ("us_kuat", "us_lemah")),
        (("us_unemp", "us_claims"), ("us_lemah", "us_kuat")),
        (("us_ahe", "us_infl_exp", "us_ism_prices", "us_pce", "us_cpi", "us_ppi"), ("us_inflasi", "us_disinflasi")),
        (("us_gdp", "us_retail", "us_income", "us_ism_svc", "us_ism_mfg", "us_durable"), ("us_tumbuh", "us_melambat")),
        (("id_inflation",), ("id_ketat", "id_longgar")),
        (("id_gdp",), ("id_tumbuh", "id_melambat")),
        (("id_trade", "id_exports"), ("id_eksternal_naik", "id_eksternal_turun")),
        (("id_retail", "id_confidence"), ("id_konsumsi_naik", "id_konsumsi_turun")),
        (("cn_exports", "cn_imports", "cn_pmi", "cn_ip", "cn_gdp", "cn_retail"), ("cn_naik", "cn_turun")),
        (("cn_cpi",), ("cn_naik", "")),
        (("jp_cpi",), ("rate_jp_ketat", "jp_longgar")),
):
    for _i in _ids:
        _ROTASI_PROFIL[_i] = _pair

# subjek kalimat fakta (kalau beda dari nama indikator)
_SUBJEK = {
    "us_nfp": [("benchmark", ""), ("private", "Lapangan kerja swasta AS"), ("", "Lapangan kerja AS")],
}


_EU_CPI_NAIK = ("Kondisi ini berpotensi membuat ECB menahan suku bunga lebih lama, sehingga euro dan yield Bund "
                "cenderung menguat, sementara dolar AS berpeluang melemah.")
_EU_CPI_TURUN = ("Kondisi ini berpotensi membuka ruang pemangkasan bunga ECB, sehingga euro cenderung melemah dan "
                 "dolar AS menguat.")

PROFIL = [
    # ------------------------------------------------------------ suku bunga
    Profil("us_fomc", "US", (("fed interest rate",), ("interest rate",)), "suku bunga acuan (Fed Funds Rate)",
           "rate", False, larang=("projection", "reserve balances", "mortgage"), modifier=False, bank="US"),
    Profil("id_bi_rate", "ID", (("interest rate decision",), ("bi rate",), ("7-day reverse repo",)),
           "BI-Rate", "rate", False, modifier=False, bank="ID"),
    Profil("cn_lpr", "CN", (("loan prime rate",),),
           [("5y", "suku bunga pinjaman acuan (LPR) tenor 5 tahun"),
            ("", "suku bunga pinjaman acuan (LPR) tenor 1 tahun")], "rate", False, modifier=False, bank="CN"),
    Profil("eu_ecb", "EU", (("interest rate decision",),), "suku bunga acuan", "rate", False,
           modifier=False, bank="EU"),
    Profil("jp_boj", "JP", (("interest rate",),), "suku bunga acuan", "rate", False,
           modifier=False, bank="JP"),

    # ------------------------------------------------------------ Jepang dan Eropa (acuan global)
    Profil("jp_cpi", "JP", (("inflation rate",), ("cpi",)),
           [("tokyo", "inflasi inti Tokyo"), ("core", "inflasi inti"), ("", "inflasi")], "tingkat", False,
           "Inflasi Jepang menentukan seberapa cepat Bank of Japan menaikkan suku bunga, yang memengaruhi yen dan "
           "aliran dana carry trade global.",
           "Kondisi ini berpotensi menambah peluang kenaikan bunga BoJ, sehingga yen dan yield obligasi Jepang "
           "(JGB) cenderung naik; posisi carry trade berbasis yen berisiko ditutup.",
           "Kondisi ini berpotensi menunda kenaikan bunga BoJ, sehingga yen cenderung melemah dan aliran dana murah "
           "berbasis yen ke aset global berpeluang berlanjut.",
           "Bagi Indonesia, penutupan carry trade yen berisiko memicu arus keluar dana dari SBN dan IHSG.", "",
           modifier=False),
    Profil("jp_tankan", "JP", (("tankan",),), "indeks Tankan produsen besar", "indeks", True,
           "Survei Tankan Bank of Japan mengukur keyakinan produsen besar Jepang dan ikut menjadi pertimbangan BoJ.",
           "Kondisi ini berpotensi menopang ekspektasi kenaikan bunga BoJ dan sentimen saham eksportir Jepang.",
           "Kondisi ini berisiko menunda kenaikan bunga BoJ dan membebani sentimen saham Jepang.", modifier=False),
    Profil("jp_trade", "JP", (("balance of trade",),), "neraca perdagangan", "neraca", True,
           "Jepang termasuk pembeli utama batu bara dan LNG Indonesia; neraca dagangnya mencerminkan kekuatan ekspor "
           "dan permintaan impor energinya.",
           "Kondisi ini menunjukkan ekspor Jepang masih kuat, yang berpotensi menopang yen dan saham eksportir Jepang.",
           "Kondisi ini dapat menandakan ekspor Jepang melemah atau tagihan impor energi membengkak, yang berisiko "
           "menekan yen.", modifier=False),
    Profil("eu_cpi", "EU", (("inflation rate",),), "inflasi", "tingkat", False,
           "Inflasi kawasan euro menjadi acuan utama ECB dalam menentukan suku bunga.",
           _EU_CPI_NAIK, _EU_CPI_TURUN),
    Profil("de_cpi", "DE", (("inflation rate",),), "inflasi", "tingkat", False,
           "Inflasi Jerman, ekonomi terbesar kawasan euro, sering menjadi petunjuk awal inflasi kawasan euro dan "
           "arah ECB.", _EU_CPI_NAIK, _EU_CPI_TURUN),
    Profil("de_ifo", "DE", (("ifo",),), "indeks iklim bisnis Ifo", "indeks", True,
           "Indeks Ifo mengukur iklim bisnis Jerman, pusat industri kawasan euro.",
           "Kondisi ini berpotensi menopang euro dan saham industri Eropa.",
           "Kondisi ini berisiko menambah kekhawatiran perlambatan Eropa dan membebani euro serta saham industri.",
           modifier=False),

    # ------------------------------------------------------------ AS: tenaga kerja
    Profil("us_productivity", "US", (("nonfarm productivity",),), "produktivitas tenaga kerja non-pertanian",
           "pertumbuhan", True,
           "Produktivitas yang meningkat memungkinkan ekonomi tumbuh tanpa menambah tekanan inflasi, karena "
           "biaya tenaga kerja per unit cenderung tertahan.",
           "Produktivitas yang lebih tinggi {vs} berpotensi meredakan kekhawatiran inflasi dari sisi upah dan "
           "menopang margin laba emiten.",
           "Produktivitas yang lebih rendah {vs} berisiko menambah tekanan biaya tenaga kerja per unit dan "
           "membebani margin laba emiten."),
    Profil("us_nfp", "US", (("non farm payrolls",), ("nonfarm payrolls",)),
           [("benchmark", "revisi tahunan data Non Farm Payrolls"),
            ("private", "Non Farm Payrolls sektor swasta"), ("", "Non Farm Payrolls")],
           "perubahan", True,
           "NFP adalah ukuran utama kekuatan pasar kerja AS dan acuan The Fed dalam menentukan suku bunga.",
           _h("Penambahan lapangan kerja yang lebih kuat {vs}"),
           _d("Penambahan lapangan kerja yang lebih lemah {vs}"),
           _ID_HAWK, _ID_DOVE, modifier=False),
    Profil("us_unemp", "US", (("unemployment rate",),),
           [("u6", "tingkat pengangguran versi luas (U-6)"), ("", "tingkat pengangguran")],
           "tingkat", False,
           "Tingkat pengangguran menunjukkan seberapa ketat pasar kerja AS dan menjadi salah satu dari dua "
           "mandat utama The Fed selain stabilitas harga.",
           _d("Tingkat pengangguran yang lebih tinggi {vs}"),
           _h("Tingkat pengangguran yang lebih rendah {vs}"),
           _ID_DOVE, _ID_HAWK, modifier=False),
    Profil("us_claims", "US", (("jobless claims",),),
           [("continuing", "klaim tunjangan pengangguran lanjutan"),
            ("4-week", "rata-rata empat pekan klaim tunjangan pengangguran"),
            ("", "klaim awal tunjangan pengangguran")],
           "jumlah", False,
           "Klaim tunjangan pengangguran dirilis setiap pekan sehingga menjadi petunjuk paling cepat tentang "
           "kondisi pasar kerja AS.",
           "Klaim yang lebih tinggi {vs} dapat menandakan pasar kerja mulai melonggar, yang berpotensi "
           "menambah ekspektasi pemangkasan suku bunga The Fed dan menekan yield US Treasury.",
           "Klaim yang lebih rendah {vs} menandakan pasar kerja masih ketat, yang berpotensi membuat The Fed "
           "tidak terburu-buru memangkas suku bunga sehingga yield US Treasury cenderung bertahan tinggi.",
           modifier=False),
    Profil("us_adp", "US", (("adp employment change",),),
           [("weekly", "data tenaga kerja mingguan ADP"), ("", "penambahan tenaga kerja swasta versi ADP")],
           "perubahan", True,
           "Data ADP sering dipakai pasar sebagai gambaran awal kondisi tenaga kerja swasta sebelum rilis NFP "
           "resmi.",
           "Data yang lebih kuat {vs} berpotensi menaikkan ekspektasi terhadap NFP dan mengurangi peluang "
           "pemangkasan suku bunga The Fed dalam waktu dekat, sehingga yield US Treasury cenderung naik.",
           "Data yang lebih lemah {vs} berpotensi menurunkan ekspektasi terhadap NFP dan memperkuat peluang "
           "pemangkasan suku bunga The Fed, sehingga yield US Treasury cenderung turun.",
           modifier=False),
    Profil("us_jolts", "US", (("jolts",),),
           [("quits", "jumlah pekerja yang mengundurkan diri (JOLTS)"), ("", "jumlah lowongan kerja (JOLTS)")],
           "jumlah", True,
           [("quits", "Jumlah pekerja yang mengundurkan diri mencerminkan keyakinan pekerja untuk mendapat "
                      "pekerjaan baru; angka yang tinggi biasanya ikut mendorong kenaikan upah."),
            ("", "Data JOLTS menunjukkan besarnya permintaan tenaga kerja dari perusahaan; lowongan yang banyak "
                 "dapat menjaga tekanan kenaikan upah.")],
           _h("Pasar kerja yang lebih ketat {vs}"),
           _d("Pasar kerja yang lebih longgar {vs}"), modifier=False),
    Profil("us_ahe", "US", (("average hourly earnings",),), "upah rata-rata per jam", "pertumbuhan", True,
           "Pertumbuhan upah dicermati karena memengaruhi daya beli rumah tangga sekaligus menjadi sumber "
           "tekanan inflasi di sektor jasa.",
           _h("Kenaikan upah yang lebih cepat {vs}"),
           _d("Kenaikan upah yang lebih lambat {vs}")),

    # ------------------------------------------------------------ AS: harga
    Profil("us_infl_exp", "US", (("inflation expectations",),),
           [("5 year", "ekspektasi inflasi 5 tahun ke depan versi Universitas Michigan"),
            ("", "ekspektasi inflasi 1 tahun ke depan versi Universitas Michigan")],
           "tingkat", False,
           "Ekspektasi inflasi rumah tangga diperhatikan The Fed, karena ekspektasi yang naik dapat membuat "
           "inflasi lebih sulit dijinakkan.",
           _h("Ekspektasi inflasi yang lebih tinggi {vs}"),
           _d("Ekspektasi inflasi yang lebih rendah {vs}"), modifier=False),
    Profil("us_ism_prices", "US", (("ism", "prices"),),
           [("services", "komponen harga survei ISM jasa"), ("", "komponen harga survei ISM manufaktur")],
           "pmi", False,
           "Komponen harga dalam survei ISM menunjukkan biaya input yang dibayar perusahaan, sehingga menjadi "
           "petunjuk awal arah inflasi.",
           _h("Kenaikan biaya input yang lebih tinggi {vs}"),
           _d("Biaya input yang lebih rendah {vs}"), modifier=False),
    Profil("us_pce", "US", (("pce",),), "indeks harga PCE", "tingkat", False,
           [("core", "Indeks harga PCE inti, yang tidak memasukkan pangan dan energi, adalah ukuran inflasi "
                     "yang paling diacu The Fed untuk menilai apakah target inflasi 2% tercapai."),
            ("", "Indeks harga PCE adalah ukuran inflasi yang paling diacu The Fed dalam menilai target "
                 "inflasi 2%.")],
           _h("Inflasi PCE yang lebih tinggi {vs}"),
           _d("Inflasi PCE yang lebih rendah {vs}"),
           _ID_HAWK, _ID_DOVE),
    Profil("us_cpi", "US", (("inflation rate",), ("cpi",), ("consumer prices",)),
           [("cleveland", "CPI versi The Fed Cleveland"), ("cpi-w", "indeks CPI pekerja perkotaan (CPI-W)"),
            ("seasonally adjusted", "indeks harga konsumen (CPI) disesuaikan musiman"),
            ("core consumer prices", "indeks harga konsumen inti"), ("inflation rate", "inflasi konsumen (CPI)"),
            ("", "indeks harga konsumen (CPI)")],
           "tingkat", False,
           [("core", "Inflasi inti, yang tidak memasukkan harga pangan dan energi yang bergejolak, dianggap "
                     "The Fed lebih mencerminkan tren harga yang sebenarnya."),
            ("", "Inflasi konsumen (CPI) menjadi acuan utama pasar untuk menilai apakah tekanan harga mereda, "
                 "sehingga sangat menentukan arah suku bunga The Fed.")],
           _h("Inflasi yang lebih tinggi {vs}"),
           _d("Inflasi yang lebih rendah {vs}"),
           _ID_HAWK, _ID_DOVE, larang=("expectation",)),
    Profil("us_ppi", "US", (("ppi",),),
           [("machinery", "indeks harga produsen sektor mesin manufaktur"), ("mom", "inflasi tingkat produsen (PPI)"),
            ("yoy", "inflasi tingkat produsen (PPI)"), ("", "indeks harga produsen (PPI)")], "tingkat", False,
           "Inflasi di tingkat produsen dapat menjadi indikator awal tekanan harga yang kemudian diteruskan "
           "ke konsumen.",
           "Harga produsen yang lebih tinggi {vs} berpotensi menambah kekhawatiran inflasi ke depan, sehingga "
           "yield US Treasury cenderung naik dan margin laba emiten berisiko tertekan.",
           "Harga produsen yang lebih rendah {vs} berpotensi meredakan kekhawatiran inflasi ke depan, sehingga "
           "yield US Treasury cenderung turun dan margin laba emiten berpeluang membaik."),

    # ------------------------------------------------------------ AS: pertumbuhan dan aktivitas
    Profil("us_gdp", "US", (("gdp growth",),), "ekonomi AS", "pertumbuhan", True,
           "PDB adalah ukuran paling menyeluruh dari kondisi ekonomi AS dan menjadi dasar proyeksi laba emiten.",
           "Pertumbuhan yang lebih kuat {vs} berpotensi memperbaiki prospek laba emiten dan mendukung saham AS, "
           "namun juga dapat mengurangi urgensi The Fed memangkas suku bunga sehingga yield US Treasury "
           "cenderung naik.",
           "Pertumbuhan yang lebih lemah {vs} menambah kekhawatiran perlambatan ekonomi; yield US Treasury "
           "cenderung turun karena ekspektasi pelonggaran The Fed menguat, sementara saham siklikal berisiko "
           "tertekan.",
           "Bagi Indonesia, ekonomi AS yang solid dapat menopang permintaan ekspor, meski dolar yang kuat "
           "berisiko menekan rupiah.",
           "Bagi Indonesia, perlambatan AS berisiko mengurangi permintaan ekspor, meski pelemahan dolar dapat "
           "memberi ruang bagi rupiah."),
    Profil("us_retail", "US", (("retail sales",),), "penjualan ritel", "pertumbuhan", True,
           "Penjualan ritel mencerminkan belanja konsumen, motor utama sekitar dua pertiga ekonomi AS.",
           "Belanja yang lebih kuat {vs} berpotensi mendukung saham sektor ritel dan barang konsumsi, namun juga "
           "dapat membuat The Fed tidak terburu-buru memangkas suku bunga sehingga yield US Treasury cenderung "
           "naik.",
           "Belanja yang lebih lemah {vs} berisiko menekan saham sektor ritel dan barang konsumsi, sekaligus "
           "memperkuat ekspektasi pelonggaran The Fed yang dapat menurunkan yield US Treasury."),
    Profil("us_income", "US", (("personal income",), ("personal spending",)),
           [("income", "pendapatan pribadi"), ("", "belanja pribadi")], "pertumbuhan", True,
           "Pendapatan dan belanja pribadi menunjukkan kemampuan dan kemauan rumah tangga AS untuk berbelanja, "
           "yang menopang sebagian besar ekonomi.",
           "Angka yang lebih kuat {vs} berpotensi mendukung saham sektor konsumsi, namun dapat menahan harapan "
           "pemangkasan suku bunga The Fed.",
           "Angka yang lebih lemah {vs} berisiko membebani saham sektor konsumsi, sekaligus memperkuat "
           "ekspektasi pelonggaran The Fed."),
    Profil("us_ism_jobs", "US", (("ism", "employment"),),
           [("services", "komponen tenaga kerja survei ISM jasa"),
            ("", "komponen tenaga kerja survei ISM manufaktur")], "pmi", True,
           "Komponen tenaga kerja ISM memberi gambaran awal rencana perekrutan perusahaan sebelum data "
           "ketenagakerjaan resmi dirilis.",
           "Perekrutan yang lebih kuat {vs} berpotensi menopang ekspektasi pasar kerja yang solid dan menahan "
           "harapan pemangkasan suku bunga The Fed.",
           "Perekrutan yang lebih lemah {vs} berpotensi menambah ekspektasi pelonggaran The Fed dan menekan "
           "yield US Treasury.", modifier=False),
    Profil("us_ism_orders", "US", (("ism", "new orders"),),
           [("services", "komponen pesanan baru survei ISM jasa"),
            ("", "komponen pesanan baru survei ISM manufaktur")], "pmi", True,
           "Pesanan baru menjadi petunjuk awal arah aktivitas bisnis dalam beberapa bulan ke depan.",
           "Pesanan yang lebih kuat {vs} berpotensi menopang prospek aktivitas dan saham sektor industri.",
           "Pesanan yang lebih lemah {vs} berisiko menandakan perlambatan aktivitas ke depan dan membebani "
           "saham sektor industri.", modifier=False),
    Profil("us_ism_svc", "US", (("ism services",),),
           [("business activity", "komponen aktivitas bisnis survei ISM jasa"), ("", "PMI jasa ISM")],
           "pmi", True,
           "PMI jasa ISM mengukur aktivitas sektor jasa, yang mendominasi ekonomi AS; angka di atas 50 "
           "menandakan ekspansi.",
           "Aktivitas jasa yang lebih kuat {vs} berpotensi mendukung saham sektor jasa dan konsumsi, namun "
           "dapat menahan harapan pemangkasan suku bunga The Fed sehingga yield US Treasury cenderung naik.",
           "Aktivitas jasa yang lebih lemah {vs} berisiko menambah kekhawatiran perlambatan ekonomi, sementara "
           "ekspektasi pelonggaran The Fed dapat menekan yield US Treasury.", modifier=False),
    Profil("us_ism_mfg", "US", (("ism manufacturing",),), "PMI manufaktur ISM", "pmi", True,
           "PMI manufaktur ISM adalah survei manajer pembelian; angka di atas 50 menandakan aktivitas pabrik "
           "berekspansi, di bawah 50 berarti berkontraksi.",
           "Aktivitas manufaktur yang lebih kuat {vs} berpotensi mendukung saham sektor industri dan bahan "
           "baku, serta dapat mendorong yield US Treasury naik.",
           "Aktivitas manufaktur yang lebih lemah {vs} berisiko menekan saham sektor industri dan bahan baku, "
           "serta dapat menambah ekspektasi pelonggaran The Fed.", modifier=False),
    Profil("us_michigan", "US", (("michigan",),),
           [("current conditions", "indeks kondisi saat ini Universitas Michigan"),
            ("expectations", "indeks ekspektasi konsumen Universitas Michigan"),
            ("", "indeks sentimen konsumen Universitas Michigan")], "indeks", True,
           "Survei Universitas Michigan mengukur keyakinan rumah tangga AS, yang memengaruhi keputusan "
           "belanja ke depan.",
           "Sentimen yang lebih baik {vs} berpotensi menopang ekspektasi belanja konsumen dan saham sektor "
           "konsumsi.",
           "Sentimen yang lebih buruk {vs} berisiko menandakan konsumen menahan belanja, yang dapat membebani "
           "saham sektor konsumsi.", modifier=False),
    Profil("us_nfib", "US", (("nfib",),), "indeks optimisme usaha kecil NFIB", "indeks", True,
           "Survei NFIB menggambarkan optimisme usaha kecil, yang menyerap sebagian besar tenaga kerja AS.",
           "Optimisme yang lebih tinggi {vs} berpotensi menandakan rencana investasi dan perekrutan yang "
           "lebih kuat.",
           "Optimisme yang lebih rendah {vs} berisiko menandakan usaha kecil menahan investasi dan perekrutan.",
           modifier=False),
    Profil("us_housing", "US", (("housing starts",), ("building permits",), ("home sales",)),
           [("permits", "izin pembangunan rumah"), ("existing", "penjualan rumah bekas"),
            ("new home", "penjualan rumah baru"), ("", "pembangunan rumah baru")], "jumlah", True,
           "Data properti sangat sensitif terhadap suku bunga KPR, sehingga mencerminkan seberapa besar "
           "dampak suku bunga tinggi terhadap ekonomi.",
           "Angka yang lebih tinggi {vs} berpotensi mendukung saham sektor properti, konstruksi, dan bahan "
           "bangunan.",
           "Angka yang lebih rendah {vs} berisiko menekan saham sektor properti dan konstruksi, sekaligus "
           "menandakan suku bunga tinggi masih membebani."),
    Profil("us_durable", "US", (("durable goods",),), "pesanan barang tahan lama", "pertumbuhan", True,
           "Pesanan barang tahan lama menggambarkan rencana belanja modal perusahaan dan arah aktivitas "
           "manufaktur.",
           "Pesanan yang lebih kuat {vs} berpotensi mendukung saham sektor industri dan barang modal.",
           "Pesanan yang lebih lemah {vs} berisiko menandakan perusahaan menahan investasi, yang dapat membebani "
           "saham sektor industri."),

    # ------------------------------------------------------------ Indonesia
    Profil("id_inflation", "ID", (("inflation",), ("cpi",)), "inflasi", "tingkat", False,
           [("core", "Inflasi inti, yang tidak memasukkan harga pangan bergejolak dan harga yang diatur "
                     "pemerintah, mencerminkan tekanan harga dari sisi permintaan dan menjadi perhatian "
                     "utama Bank Indonesia."),
            ("", "Inflasi menjadi pertimbangan utama Bank Indonesia dalam menentukan suku bunga, sekaligus "
                 "memengaruhi daya beli rumah tangga.")],
           "Inflasi yang lebih tinggi {vs} berpotensi mempersempit ruang BI untuk melonggarkan suku bunga; "
           "harga SBN cenderung tertekan dan saham sektor konsumsi berisiko melemah karena daya beli tergerus.",
           "Inflasi yang lebih rendah {vs} berpotensi membuka ruang BI untuk melonggarkan suku bunga; harga SBN "
           "cenderung menguat, dan saham sektor perbankan, properti, serta konsumsi berpeluang mendapat "
           "sentimen positif."),
    Profil("id_gdp", "ID", (("gdp",),), "ekonomi Indonesia", "pertumbuhan", True,
           "PDB menjadi gambaran menyeluruh kondisi ekonomi Indonesia dan dasar proyeksi laba emiten.",
           "Pertumbuhan yang lebih kuat {vs} berpotensi memperbaiki prospek laba emiten dan mendukung IHSG, "
           "terutama sektor perbankan dan konsumsi, serta menjaga minat investor asing terhadap aset rupiah.",
           "Pertumbuhan yang lebih lemah {vs} berisiko menekan proyeksi laba emiten dan IHSG, sekaligus "
           "menambah dorongan bagi BI dan pemerintah untuk memberi stimulus.", larang=("current account",)),
    Profil("id_trade", "ID", (("balance of trade",), ("trade balance",)), "neraca perdagangan", "neraca", True,
           "Neraca perdagangan menentukan pasokan valas dari ekspor, yang menjadi salah satu penopang utama "
           "nilai tukar rupiah.",
           "Neraca dagang yang lebih baik {vs} berpotensi menambah pasokan valas dan mendukung rupiah, serta "
           "memberi sentimen positif bagi SBN.",
           "Neraca dagang yang lebih lemah {vs} berisiko mengurangi pasokan valas sehingga rupiah lebih rentan "
           "tertekan.", modifier=False),
    Profil("id_exports", "ID", (("exports",),), "ekspor", "pertumbuhan", True,
           "Ekspor mencerminkan permintaan global terhadap produk Indonesia, terutama komoditas seperti batu "
           "bara, CPO, dan nikel.",
           "Ekspor yang lebih kuat {vs} berpotensi menopang surplus dagang dan rupiah, serta memberi sentimen "
           "positif bagi saham sektor komoditas.",
           "Ekspor yang lebih lemah {vs} berisiko mempersempit surplus dagang dan membebani saham sektor "
           "komoditas."),
    Profil("id_imports", "ID", (("imports",),), "impor", "pertumbuhan", True,
           "Impor, terutama bahan baku dan barang modal, menjadi petunjuk kuatnya aktivitas produksi dan "
           "investasi di dalam negeri.",
           "Impor yang lebih tinggi {vs} dapat menandakan aktivitas produksi dan investasi yang menguat, meski "
           "di sisi lain berpotensi mempersempit surplus dagang dan menahan penguatan rupiah.",
           "Impor yang lebih rendah {vs} dapat menandakan melemahnya permintaan dan aktivitas produksi di "
           "dalam negeri, walaupun membantu menjaga surplus dagang."),
    Profil("id_reserves", "ID", (("reserves",),), "cadangan devisa", "jumlah", True,
           "Cadangan devisa dicermati karena menjadi bantalan BI untuk menstabilkan rupiah saat terjadi "
           "gejolak arus modal.",
           "Kenaikan ini berpotensi memperkuat kepercayaan pasar terhadap stabilitas rupiah dan mendukung minat "
           "asing pada SBN, sementara dampaknya ke saham cenderung terbatas.",
           "Penurunan ini dapat mengindikasikan BI memakai cadangan untuk menahan pelemahan rupiah; bila "
           "berlanjut, rupiah berpotensi lebih rentan terhadap gejolak arus modal.", modifier=False),
    Profil("id_retail", "ID", (("retail sales",),), "penjualan eceran", "pertumbuhan", True,
           "Survei Penjualan Eceran Bank Indonesia menggambarkan kekuatan konsumsi rumah tangga, penyumbang "
           "terbesar PDB Indonesia.",
           "Penjualan yang lebih kuat {vs} berpotensi memberi sentimen positif bagi saham sektor ritel dan "
           "barang konsumsi.",
           "Penjualan yang lebih lemah {vs} berisiko membebani saham sektor ritel dan barang konsumsi."),
    Profil("id_confidence", "ID", (("consumer confidence",), ("consumer sentiment",)),
           [("ipsos", "indeks sentimen konsumen LSEG/Ipsos"), ("", "Indeks Keyakinan Konsumen")], "indeks", True,
           [("ipsos", "Survei LSEG/Ipsos mengukur sentimen rumah tangga terhadap kondisi ekonomi dan keuangan "
                      "pribadi."),
            ("", "Indeks Keyakinan Konsumen mengukur optimisme rumah tangga; angka di atas 100 berarti "
                 "konsumen optimistis.")],
           "Keyakinan yang lebih tinggi {vs} berpotensi menopang prospek konsumsi serta saham sektor konsumsi "
           "dan ritel.",
           "Keyakinan yang lebih rendah {vs} berisiko menandakan rumah tangga mulai menahan belanja, yang dapat "
           "membebani saham sektor konsumsi.", modifier=False),
    Profil("id_loans", "ID", (("loan growth",),), "kredit perbankan", "pertumbuhan", True,
           "Pertumbuhan kredit menunjukkan seberapa aktif perbankan menyalurkan pembiayaan ke dunia usaha dan "
           "rumah tangga.",
           "Kredit yang tumbuh lebih cepat {vs} berpotensi mendukung prospek pendapatan bunga dan saham sektor "
           "perbankan.",
           "Kredit yang melambat {vs} berisiko membebani prospek pendapatan saham sektor perbankan.",
           modifier=False),
    Profil("id_m2", "ID", (("m2",),), "uang beredar (M2)", "pertumbuhan", True,
           "Uang beredar (M2) menggambarkan likuiditas di perekonomian.",
           "Likuiditas yang tumbuh lebih cepat {vs} berpotensi mendukung aktivitas ekonomi dan kondisi pasar "
           "keuangan domestik.",
           "Likuiditas yang melambat {vs} dapat menandakan kondisi keuangan yang lebih ketat.", modifier=False),
    Profil("id_ca", "ID", (("current account",),), "transaksi berjalan terhadap PDB", "tingkat", True,
           "Transaksi berjalan menunjukkan apakah Indonesia lebih banyak menerima atau mengeluarkan devisa; "
           "defisit yang melebar membuat rupiah lebih bergantung pada arus modal asing.",
           "Posisi yang lebih baik {vs} berpotensi mengurangi tekanan struktural terhadap rupiah dan mendukung "
           "SBN.",
           "Posisi yang lebih lemah {vs} berisiko menambah ketergantungan pada arus modal asing sehingga rupiah "
           "lebih rentan.", modifier=False),

    # ------------------------------------------------------------ China
    Profil("cn_trade", "CN", (("balance of trade",), ("trade balance",)), "neraca perdagangan", "neraca", True,
           "Neraca dagang China mencerminkan kekuatan ekspor ke pasar global sekaligus permintaan domestik "
           "China terhadap impor.",
           "Surplus yang lebih besar {vs} menunjukkan ekspor China masih tangguh, yang berpotensi menopang "
           "sentimen terhadap rantai pasok manufaktur Asia.",
           "Surplus yang lebih kecil {vs} dapat menandakan ekspor melambat atau impor menguat; arah dampaknya "
           "lebih jelas bila dibaca bersama data ekspor dan impor.", modifier=False),
    Profil("cn_exports", "CN", (("exports",),), "ekspor", "pertumbuhan", True,
           "Ekspor China menjadi barometer permintaan global terhadap barang manufaktur.",
           "Ekspor yang lebih kuat {vs} berpotensi menopang aktivitas industri China dan sentimen pasar Asia.",
           "Ekspor yang lebih lemah {vs} berisiko menandakan permintaan global melambat.",
           "Bagi Indonesia, industri China yang aktif berpeluang menopang permintaan bahan baku seperti batu "
           "bara dan nikel.",
           "Bagi Indonesia, melemahnya industri China berisiko menekan permintaan bahan baku dan saham sektor "
           "komoditas."),
    Profil("cn_imports", "CN", (("imports",),), "impor", "pertumbuhan", True,
           "Impor China dicermati karena mencerminkan kekuatan permintaan domestik dari importir komoditas "
           "terbesar dunia.",
           "Permintaan yang lebih kuat {vs} berpotensi menopang harga batu bara, nikel, dan CPO.",
           "Permintaan yang lebih lemah {vs} berisiko menekan harga batu bara, nikel, dan CPO.",
           _ID_KOMODITAS_NAIK, _ID_KOMODITAS_TURUN),
    Profil("cn_cpi", "CN", (("inflation",), ("cpi",)), "inflasi", "tingkat", True,
           "Inflasi China yang rendah menandakan permintaan domestik yang lemah, sehingga kenaikan harga justru "
           "dibaca sebagai tanda pemulihan konsumsi.",
           "Inflasi yang lebih tinggi {vs} dapat menandakan permintaan domestik China mulai pulih, yang "
           "berpotensi mendukung harga komoditas.",
           "Inflasi yang lebih rendah {vs} menandakan permintaan domestik China masih lemah, yang dapat "
           "mendorong ekspektasi stimulus tambahan dari pemerintah dan PBoC.",
           "Bagi Indonesia, pemulihan permintaan China berpeluang memberi sentimen positif bagi saham sektor "
           "komoditas."),
    Profil("cn_pmi", "CN", (("pmi",),),
           [("non manufacturing", "PMI non-manufaktur NBS"), ("general", "PMI gabungan NBS"),
            ("", "PMI manufaktur NBS")], "pmi", True,
           "PMI resmi dari NBS mengukur aktivitas bisnis China; angka di atas 50 menandakan ekspansi, di bawah "
           "50 berarti kontraksi.",
           "Aktivitas yang lebih kuat {vs} berpotensi menopang harga komoditas industri.",
           "Aktivitas yang lebih lemah {vs} berisiko menekan harga komoditas industri.",
           _ID_KOMODITAS_NAIK, _ID_KOMODITAS_TURUN, modifier=False),
    Profil("cn_ip", "CN", (("industrial production",),), "produksi industri", "pertumbuhan", True,
           "Produksi industri mencerminkan aktivitas pabrik China, konsumen terbesar bahan baku dunia.",
           "Produksi yang lebih kuat {vs} berpotensi menopang permintaan dan harga komoditas industri.",
           "Produksi yang lebih lemah {vs} berisiko menekan permintaan dan harga komoditas industri.",
           _ID_KOMODITAS_NAIK, _ID_KOMODITAS_TURUN),
    Profil("cn_retail", "CN", (("retail sales",),), "penjualan ritel", "pertumbuhan", True,
           "Penjualan ritel menunjukkan kekuatan konsumsi rumah tangga China, yang menjadi fokus pemerintah "
           "untuk mengurangi ketergantungan pada ekspor.",
           "Konsumsi yang lebih kuat {vs} berpotensi menopang sentimen terhadap pemulihan ekonomi China.",
           "Konsumsi yang lebih lemah {vs} dapat menambah tekanan bagi pemerintah China untuk memberi stimulus."),
    Profil("cn_gdp", "CN", (("gdp",),), "ekonomi China", "pertumbuhan", True,
           "Pertumbuhan ekonomi China, mitra dagang terbesar Indonesia, menentukan permintaan terhadap komoditas "
           "ekspor Indonesia.",
           "Pertumbuhan yang lebih kuat {vs} berpotensi menopang permintaan dan harga komoditas global.",
           "Pertumbuhan yang lebih lemah {vs} berisiko menekan permintaan komoditas dan menambah ekspektasi "
           "stimulus dari pemerintah China.",
           _ID_KOMODITAS_NAIK, _ID_KOMODITAS_TURUN),
    Profil("cn_fdi", "CN", (("foreign direct investment",),), "investasi asing langsung", "pertumbuhan", True,
           "Investasi asing langsung mencerminkan minat investor global terhadap ekonomi China.",
           "Arus investasi yang lebih kuat {vs} berpotensi memperbaiki sentimen terhadap prospek ekonomi China.",
           "Arus investasi yang lebih lemah {vs} berisiko menandakan investor global masih berhati-hati "
           "terhadap China."),
]

# ---- profil umum (cadangan) per jenis data, kalau tidak ada profil khusus
_UMUM = {
    "inflasi": Profil("umum_inflasi", "*", (), "inflasi", "tingkat", False,
                      "Data inflasi memengaruhi arah suku bunga {bank}.",
                      "Tekanan harga yang lebih tinggi {vs} berpotensi membuat {bank} menahan suku bunga lebih "
                      "lama, sehingga imbal hasil obligasi di {negara} cenderung naik.",
                      "Tekanan harga yang lebih rendah {vs} berpotensi membuka ruang pelonggaran oleh {bank}, "
                      "sehingga imbal hasil obligasi di {negara} cenderung turun."),
    "pengangguran": Profil("umum_pengangguran", "*", (), "tingkat pengangguran", "tingkat", False,
                           "Tingkat pengangguran menunjukkan kondisi pasar kerja {negara}.",
                           "Pengangguran yang lebih tinggi {vs} berisiko menekan konsumsi dan menambah "
                           "ekspektasi pelonggaran oleh {bank}.",
                           "Pengangguran yang lebih rendah {vs} menandakan pasar kerja yang solid dan berpotensi "
                           "menopang konsumsi."),
    "tenaga_kerja": Profil("umum_kerja", "*", (), "data tenaga kerja", "perubahan", True,
                           "Data tenaga kerja menunjukkan kekuatan pasar kerja {negara}.",
                           "Data yang lebih kuat {vs} berpotensi menopang konsumsi dan menahan ekspektasi "
                           "pelonggaran oleh {bank}.",
                           "Data yang lebih lemah {vs} berisiko menekan konsumsi dan menambah ekspektasi "
                           "pelonggaran oleh {bank}."),
    "pertumbuhan": Profil("umum_pdb", "*", (), "ekonomi", "pertumbuhan", True,
                          "PDB menjadi gambaran menyeluruh kondisi ekonomi {negara}.",
                          "Pertumbuhan yang lebih kuat {vs} berpotensi memberi sentimen positif bagi pasar saham "
                          "{negara}.",
                          "Pertumbuhan yang lebih lemah {vs} berisiko membebani pasar saham {negara} dan menambah "
                          "ekspektasi stimulus."),
    "perdagangan": Profil("umum_dagang", "*", (), "data perdagangan", "pertumbuhan", True,
                          "Data perdagangan mencerminkan permintaan global terhadap produk {negara}.",
                          "Angka yang lebih kuat {vs} berpotensi mendukung mata uang {negara}.",
                          "Angka yang lebih lemah {vs} berisiko menekan mata uang {negara}."),
    "cadangan": Profil("umum_cadangan", "*", (), "cadangan devisa", "jumlah", True,
                       "Cadangan devisa menjadi bantalan bank sentral untuk menjaga stabilitas nilai tukar.",
                       "Kenaikan ini berpotensi memperkuat kepercayaan terhadap stabilitas mata uang {negara}.",
                       "Penurunan ini dapat menandakan intervensi untuk menahan pelemahan mata uang {negara}."),
    "aktivitas": Profil("umum_aktivitas", "*", (), "", "indeks", None,
                        "Data ini menjadi salah satu gambaran kondisi ekonomi {negara}; arah dampaknya ke pasar "
                        "sebaiknya dibaca bersama data lain yang lebih utama."),
}


def _jenis_umum(title):
    t = title
    if any(k in t for k in ("rate decision", "interest rate", "loan prime", "reverse repo")):
        return "rate"
    if any(k in t for k in ("unemployment", "jobless")):
        return "pengangguran"
    if any(k in t for k in ("cpi", "inflation", "pce", "ppi", "price index")):
        return "inflasi"
    if any(k in t for k in ("payroll", "employment change", "adp", "jolts")):
        return "tenaga_kerja"
    if "gdp" in t:
        return "pertumbuhan"
    if any(k in t for k in ("trade", "exports", "imports")):
        return "perdagangan"
    if "reserves" in t:
        return "cadangan"
    return "aktivitas"


def cari_profil(ev):
    title = (ev.get("title") or "").lower()
    country = ev.get("country") or ""
    for p in PROFIL:
        if p.match(country, title):
            return p
    jenis = _jenis_umum(title)
    if jenis == "rate":
        return Profil("umum_rate", "*", (), "suku bunga acuan", "rate", False, modifier=False, bank=country)
    return _UMUM[jenis]


# ================================================================ nama dan kalimat
def _pilih(val, title):
    if isinstance(val, list):
        for key, text in val:
            if key in title:
                return text
        return val[-1][1]
    return val or ""


_BASIS = (("mom", "bulanan"), ("yoy", "tahunan"), ("qoq", "kuartalan"))


def basis_waktu(title):
    for key, word in _BASIS:
        if re.search(rf"\b{key}\b", title):
            return word
    return ""


def _modifier(title, tanpa_basis=False):
    mods = []
    if "core" in title and "inti" not in mods:
        mods.append("inti")
    for key, word in (("control group", "kelompok kontrol"), ("ex gas/autos", "di luar otomotif dan BBM"),
                      ("ex autos", "di luar otomotif"), ("ex transp", "di luar transportasi"),
                      ("ex defense", "di luar pertahanan"), ("ex food, energy & housing",
                                                              "di luar pangan, energi, dan perumahan"),
                      ("ex food energy and trade", "di luar pangan, energi, dan jasa perdagangan"),
                      ("non manufacturing", "non-manufaktur")):
        if key in title:
            mods.append(word)
    if not tanpa_basis:
        for key, word in _BASIS:
            if re.search(rf"\b{key}\b", title):
                mods.append(word)
    if "ytd" in title:
        mods.append("kumulatif tahun berjalan")
    return " ".join(mods)


def status_rilis(title):
    """'(perkiraan awal)', '(final)', ... ditaruh setelah angka."""
    for key, word in (("adv", "perkiraan awal"), ("2nd est", "estimasi kedua"), ("3rd est", "estimasi ketiga"),
                      ("prel", "angka awal"), ("final", "angka final"), ("revised", "revisi"),
                      ("flash", "angka awal")):
        if re.search(rf"\b{re.escape(key)}\b", title):
            return f" ({word})"
    return ""


def nama_indikator(ev, prof):
    title = (ev.get("title") or "").lower()
    base = _pilih(prof.nama, title) or (ev.get("title") or "data ini")
    if prof.modifier:
        mod = _modifier(title, tanpa_basis=prof.jenis == "pertumbuhan")
        if mod:
            base = f"{base} {mod}"
    return base


def _isi(text, ev, vs=""):
    c = ev.get("country") or ""
    return (text.replace("{vs}", vs)
            .replace("{negara}", _NEGARA.get(c, c or "negara ini"))
            .replace("{bank}", _BANK.get(c, "bank sentral")))


def _kapital(s):
    return s[:1].upper() + s[1:] if s else s


def _hitung(n):
    return ANGKA_KATA.get(n, str(n))


# ================================================================ pembanding
def _pembanding(ev):
    """(base, label, vs) : forecast kalau ada, kalau tidak previous."""
    if _num(ev.get("forecast")):
        return ev["forecast"], "forecast", "dari perkiraan"
    if _num(ev.get("previous")):
        return ev["previous"], "previous", "dari periode sebelumnya"
    return None, None, ""


def _arah(a, b, d):
    if not (_num(a) and _num(b)):
        return None
    if round(a - b, d + 2) == 0:
        return 0
    return 1 if a > b else -1


def kabar(ev, prof=None):
    """good / bad / neutral bagi ekonomi indikator itu (dasar warna garis embed dan grafik)."""
    prof = prof or cari_profil(ev)
    base, _, _ = _pembanding(ev)
    arah = _arah(ev.get("actual"), base, _desimal(ev))
    if not arah or prof.baik_naik is None:
        return "neutral"
    return "good" if (arah > 0) == prof.baik_naik else "bad"


def selisih(ev, diff, prof):
    d = _desimal(ev)
    unit = (ev.get("unit") or "").strip()
    sign = "+" if diff > 0 else "-"
    if prof.jenis == "rate" and unit == "%":
        return f"{sign}{angka(diff * 100, 0)} bp"
    if unit == "%":
        return f"{sign}{angka(diff, d)} poin"
    return nilai(ev, diff, d, tanda=True)


def baris_banding(ev, prof=None):
    """'▲ +1,8 poin vs proyeksi (40,0%) · ▲ +0,2 poin vs previous (41,6%)'"""
    prof = prof or cari_profil(ev)
    a, d = ev.get("actual"), _desimal(ev)
    parts = []
    for key, label in (("forecast", "proyeksi"), ("previous", "previous")):
        b = ev.get(key)
        if not _num(b):
            if key == "forecast":
                parts.append("Proyeksi: –")
            continue
        arah = _arah(a, b, d)
        if arah == 0:
            parts.append(f"Sama dengan {label} ({nilai(ev, b)})")
        else:
            arrow = "▲" if arah > 0 else "▼"
            parts.append(f"{arrow} {selisih(ev, a - b, prof)} vs {label} ({nilai(ev, b)})")
    return " · ".join(parts)


# ================================================================ kalimat "what"
def _frasa_nilai(ev, prof, title):
    a = ev["actual"]
    v = nilai(ev, a)
    v_abs = nilai(ev, abs(a))
    unit = (ev.get("unit") or "").strip()
    bulanan = bool(re.search(r"\bmom\b", title))
    if prof.jenis == "pmi":
        zona = "zona ekspansi" if a >= 50 else "zona kontraksi"
        return f"berada di level {angka(a, _desimal(ev))}, di {zona}"
    if prof.jenis == "neraca":
        if a > 0:
            return f"mencatat surplus {v_abs}"
        if a < 0:
            return f"mencatat defisit {v_abs}"
        return f"seimbang di {v}"
    if prof.jenis == "perubahan":
        if a > 0:
            return f"bertambah {v_abs}"
        if a < 0:
            return f"berkurang {v_abs}"
        return "tidak berubah"
    if prof.jenis == "pertumbuhan" and unit == "%":
        basis = basis_waktu(title)
        if basis == "kuartalan" and prof.id == "us_gdp":
            basis = "kuartalan disetahunkan"
        tail = f" secara {basis}" if basis else ""
        if bulanan:
            return (f"naik {v_abs}{tail}" if a > 0 else (f"turun {v_abs}{tail}" if a < 0 else
                                                         f"tidak berubah{tail}"))
        return (f"tumbuh {v_abs}{tail}" if a > 0 else (f"terkontraksi {v_abs}{tail}" if a < 0 else
                                                       f"stagnan di 0%{tail}"))
    if prof.jenis == "tingkat" and prof.id in ("id_inflation", "cn_cpi", "umum_inflasi") and a < 0:
        return f"mencatat deflasi {v_abs}"
    if not unit and not ev.get("scale"):
        return f"berada di level {angka(a, _desimal(ev))}"
    return f"tercatat {v}"


def _magnitude(ev, hist):
    """'jauh ' / 'sedikit ' / '' berdasarkan besar kejutan dibanding kejutan historis."""
    f, a = ev.get("forecast"), ev.get("actual")
    if not (_num(f) and _num(a)):
        return ""
    past = [abs(e["actual"] - e["forecast"]) for e in hist[:-1]
            if _num(e.get("forecast")) and _num(e.get("actual"))]
    if len(past) < 4:
        return ""
    med = statistics.median(past)
    s = abs(a - f)
    if med <= 0:
        return ""
    if s >= 2 * med:
        return "jauh "
    if s <= 0.4 * med:
        return "sedikit "
    return ""


def _label_lalu(ev, hist, fq):
    """'di Oktober' / 'di kuartal II' / 'pekan sebelumnya' untuk angka previous."""
    seri = per_periode(hist)
    if len(seri) >= 2 and fq in ("bulan", "kuartal"):
        lalu, kini = periode(seri[-2]), periode(seri[-1])
        if lalu and lalu != kini:
            th_lalu, th_kini = lalu.split()[-1], kini.split()[-1]
            return f"di {lalu.rsplit(' ', 1)[0] if th_lalu == th_kini else lalu}"
    return f"{fq} sebelumnya" if fq != "periode" else "periode sebelumnya"


def _klausa_banding(ev, prof, hist, fq):
    a, d = ev["actual"], _desimal(ev)
    out = []
    f = ev.get("forecast")
    if _num(f):
        arah = _arah(a, f, d)
        if arah == 0:
            out.append("sesuai proyeksi")
        elif prof.jenis == "neraca" and a < 0 and f < 0:
            ukuran = "lebih kecil" if arah > 0 else "lebih besar"
            out.append(f"{_magnitude(ev, hist)}{ukuran} dari proyeksi defisit {nilai(ev, abs(f))}")
        else:
            posisi = "di atas" if arah > 0 else "di bawah"
            out.append(f"{_magnitude(ev, hist)}{posisi} proyeksi {nilai(ev, f)}")
    p = ev.get("previous")
    if _num(p):
        arah = _arah(a, p, d)
        lalu = _label_lalu(ev, hist, fq)
        if arah == 0:
            out.append(f"sama dengan {lalu[3:] if lalu.startswith('di ') else lalu}")
        elif prof.jenis == "neraca" and a < 0 and p < 0:
            out.append(f"{'menyempit' if arah > 0 else 'melebar'} dari defisit {nilai(ev, abs(p))} {lalu}")
        elif prof.jenis in ("perubahan", "neraca") and (a < 0 <= p or p < 0 <= a):
            out.append(f"berbalik dari {nilai(ev, p, tanda=True)} {lalu}")
        else:
            out.append(f"{'naik' if arah > 0 else 'turun'} dari {nilai(ev, p)} {lalu}")
    return " dan ".join(out)


_SUDAH_BERNEGARA = ("Tokyo", "Ifo", "Tankan", "ISM", "NBS", "Michigan", "NFIB", "ADP", "JOLTS", "LSEG", "Fed", "Indonesia", "AS",
                    "China", "Keyakinan Konsumen", "BI-Rate")


def subjek(ev, prof):
    title = (ev.get("title") or "").lower()
    if prof.id in _SUBJEK:
        sj = _pilih(_SUBJEK[prof.id], title)
        if sj:
            return sj
    nama = nama_indikator(ev, prof)
    c = ev.get("country") or ""
    if c in _NEGARA and not any(w in nama for w in _SUDAH_BERNEGARA):
        neg = _NEGARA[c]
        if " di luar " in nama:
            i = nama.index(" di luar ")
            nama = f"{nama[:i]} {neg}{nama[i:]}"     # 'Penjualan ritel AS di luar otomotif'
        else:
            nama = f"{nama} {neg}"                   # 'Inflasi inti tahunan Indonesia'
    return _kapital(nama)


def kalimat_apa(ev, prof, hist, fq):
    """Poin fakta: tanpa tanggal dan perilis (ada di footer)."""
    title = (ev.get("title") or "").lower()
    frasa = _frasa_nilai(ev, prof, title)
    frasa += status_rilis(title) if prof.modifier or prof.id.startswith("us_michigan") else ""
    banding = _klausa_banding(ev, prof, hist, fq)
    tail = f", {banding}" if banding else ""
    return f"{subjek(ev, prof)} {frasa}{tail}."


def _gabung(frags):
    frags = [f for f in frags if f]
    if not frags:
        return ""
    s = frags[0] if len(frags) == 1 else ", ".join(frags[:-1]) + ", dan " + frags[-1]
    return _kapital(s) + "."


# ================================================================ tren
def per_periode(hist):
    """Satu rilis per periode data (rilis terakhir menang): perkiraan awal, estimasi kedua, dan final
    untuk kuartal yang sama dihitung sebagai satu titik."""
    out = {}
    for e in hist:
        key = periode(e) or e["date"][:10]
        out[key] = e
    return sorted(out.values(), key=lambda e: e["date"])


_INDEKS_HARGA = ("us_cpi", "us_pce", "us_ppi")


def kalimat_tren(ev, hist, prof, fq):
    if prof.id in _INDEKS_HARGA and not (ev.get("unit") or "").strip():
        return ""   # level indeks harga hampir selalu naik: 'tertinggi dalam setahun' tidak bermakna
    hist = per_periode(hist)
    vals = [float(e["actual"]) for e in hist if _num(e.get("actual"))]
    if len(vals) < 4:
        return ""
    cur, prior = vals[-1], vals[:-1]
    satuan = fq if fq != "periode" else "periode"
    days = (_parse(hist[-1]["date"]) - _parse(hist[0]["date"])).days
    rentang = "setahun terakhir" if days >= 330 else f"{len(vals)} {satuan} terakhir"
    out = []

    if prof.jenis == "pmi":
        prev = prior[-1]
        if (cur >= 50) != (prev >= 50):
            zona = "ekspansi" if cur >= 50 else "kontraksi"
            j = next((i for i in range(len(prior) - 1, -1, -1) if (prior[i] >= 50) == (cur >= 50)), None)
            if j is None:
                out.append(f"pertama kalinya masuk zona {zona} dalam {rentang}")
            else:
                out.append(f"kembali ke zona {zona} untuk pertama kalinya sejak {_label_waktu(hist[j])}")

    predikat = []
    naik = turun = 0
    for x, y in zip(reversed(vals[:-1]), reversed(vals[1:])):
        if y > x and turun == 0:
            naik += 1
        elif y < x and naik == 0:
            turun += 1
        else:
            break
    if naik >= 3:
        predikat.append(f"naik {_hitung(naik)} {satuan} berturut-turut")
    elif turun >= 3:
        predikat.append(f"turun {_hitung(turun)} {satuan} berturut-turut")
    elif naik == 1 or turun == 1:
        sebelumnya = 0
        arah_balik = 1 if naik == 1 else -1
        seri = vals[:-1]
        for x, y in zip(reversed(seri[:-1]), reversed(seri[1:])):
            if (y < x and arah_balik > 0) or (y > x and arah_balik < 0):
                sebelumnya += 1
            else:
                break
        if sebelumnya >= 3:
            predikat.append(f"berbalik {'naik' if arah_balik > 0 else 'turun'} setelah "
                            f"{'turun' if arah_balik > 0 else 'naik'} {_hitung(sebelumnya)} {satuan} berturut-turut")

    if cur > max(prior):
        predikat.append(f"tertinggi dalam {rentang}")
    elif cur < min(prior):
        predikat.append(f"terendah dalam {rentang}")
    else:
        j_hi = max((i for i, v in enumerate(prior) if v >= cur), default=None)
        j_lo = max((i for i, v in enumerate(prior) if v <= cur), default=None)
        if j_hi is not None and len(prior) - j_hi >= 4 and cur > prior[-1]:
            predikat.append(f"tertinggi sejak {_label_waktu(hist[j_hi])}")
        elif j_lo is not None and len(prior) - j_lo >= 4 and cur < prior[-1]:
            predikat.append(f"terendah sejak {_label_waktu(hist[j_lo])}")

    out += predikat[:2]

    if prof.jenis in ("perubahan", "neraca") and cur < 0:
        year = tahun_periode(hist[-1])
        neg = sum(1 for e in hist if _num(e.get("actual")) and e["actual"] < 0
                  and tahun_periode(e) == year)
        if neg >= 2:
            angka_neg = "defisit" if prof.jenis == "neraca" else "negatif"
            kapan_th = "tahun ini" if year == _parse(ev["date"]).astimezone(WIB).year else f"sepanjang {year}"
            out.append(f"{URUTAN.get(neg, f'ke-{neg}')} kalinya {kapan_th} angkanya {angka_neg}")
    return _gabung(out[:2])


# ================================================================ suku bunga
_RATE_KENAPA = {
    "ID": "BI-Rate memengaruhi biaya kredit perbankan, imbal hasil SBN, dan daya tarik aset rupiah bagi "
          "investor asing.",
    "US": "Suku bunga The Fed menjadi acuan biaya dana global serta memengaruhi arah dolar AS dan arus modal ke "
          "negara berkembang.",
    "CN": "LPR menjadi acuan bunga kredit di China; perubahannya mencerminkan seberapa besar dukungan PBoC "
          "terhadap ekonomi.",
    "EU": "Suku bunga ECB menentukan biaya pinjaman di kawasan euro dan memengaruhi nilai tukar euro.",
    "JP": "Suku bunga Bank of Japan memengaruhi nilai yen dan aliran dana global yang dibiayai pinjaman yen.",
    "GB": "Suku bunga Bank of England menentukan biaya pinjaman di Inggris dan arah poundsterling.",
    "CA": "Suku bunga Bank of Canada menentukan arah dolar Kanada dan sering searah dengan siklus The Fed.",
}
_RATE_KETAT = {
    "ID": "{s} berpotensi mendukung rupiah karena selisih bunga terhadap dolar melebar, namun harga SBN "
          "cenderung tertekan dan saham sektor perbankan serta properti berisiko melemah.",
    "US": "{s} berpotensi mendorong naik yield US Treasury dan dolar AS, sementara saham AS, terutama sektor "
          "teknologi, berisiko tertekan.",
    "CN": "{s} menandakan pengetatan yang berisiko menahan pemulihan ekonomi China.",
    "EU": "{s} berpotensi mendukung euro dan mendorong naik imbal hasil obligasi pemerintah di kawasan euro, "
          "sementara saham Eropa yang sensitif suku bunga berisiko tertekan.",
    "JP": "{s} berpotensi memperkuat yen dan memicu penutupan posisi yang dibiayai pinjaman yen di pasar global.",
    "GB": "{s} berpotensi menguatkan poundsterling dan menaikkan yield gilt, sementara saham Inggris berisiko tertekan.",
    "CA": "{s} berpotensi menguatkan dolar Kanada dan menaikkan yield obligasi Kanada.",
}
_RATE_LONGGAR = {
    "ID": "{s} berpotensi mendorong harga SBN dan memberi sentimen positif bagi saham sektor perbankan, "
          "properti, dan konsumsi, meski rupiah berisiko tertekan karena selisih bunga menyempit.",
    "US": "{s} berpotensi menurunkan yield US Treasury dan melemahkan dolar AS, sementara saham AS berpeluang "
          "menguat.",
    "CN": "{s} menandakan PBoC menambah stimulus, yang berpotensi menopang aktivitas ekonomi dan permintaan "
          "komoditas China.",
    "EU": "{s} berpotensi melemahkan euro dan menurunkan imbal hasil obligasi pemerintah di kawasan euro, "
          "sementara saham Eropa berpeluang menguat.",
    "JP": "{s} berpotensi melemahkan yen dan menopang aliran dana yang dibiayai pinjaman yen ke aset global.",
    "GB": "{s} berpotensi melemahkan poundsterling dan menurunkan yield gilt, sementara saham Inggris berpeluang menguat.",
    "CA": "{s} berpotensi melemahkan dolar Kanada dan menurunkan yield obligasi Kanada.",
}
_RATE_ID = {   # dampak ke Indonesia untuk keputusan bank sentral asing (ketat, longgar)
    "US": ("Bagi Indonesia, selisih bunga yang melebar berisiko menekan rupiah dan memicu arus keluar dana asing "
           "dari SBN.",
           "Bagi Indonesia, kondisi ini berpeluang memberi ruang penguatan rupiah dan masuknya dana asing ke SBN "
           "dan IHSG."),
    "CN": ("Bagi Indonesia, kondisi ini berisiko membebani permintaan komoditas ekspor.",
           "Bagi Indonesia, kondisi ini berpeluang memberi sentimen positif bagi saham sektor komoditas."),
    "JP": ("Bagi Indonesia, penutupan posisi berbasis yen berisiko memicu arus keluar dana dari aset negara "
           "berkembang, termasuk SBN dan IHSG.", ""),
}


def _narasi_rate(ev, prof, hist):
    """Keputusan suku bunga dalam bentuk poin."""
    bank = prof.bank or ev.get("country") or ""
    title = (ev.get("title") or "").lower()
    a, p, f = ev.get("actual"), ev.get("previous"), ev.get("forecast")
    nama = _pilih(prof.nama, title)
    siapa = {"ID": "Bank Indonesia", "US": "The Fed", "CN": "PBoC", "EU": "ECB",
             "JP": "Bank of Japan", "GB": "Bank of England", "CA": "Bank of Canada"}.get(bank) or perilis(ev) or "Bank sentral"
    unit_pct = (ev.get("unit") or "").strip() == "%"
    aksi = _arah(a, p, 2) if _num(p) else None
    if aksi is None or aksi == 0:
        verb = f"mempertahankan {nama} di {nilai(ev, a)}"
    else:
        bp = f"{angka(abs(a - p) * 100, 0)} bp" if unit_pct else nilai(ev, abs(a - p))
        verb = f"{'menaikkan' if aksi > 0 else 'memangkas'} {nama} {bp} menjadi {nilai(ev, a)}"
    klausa = ""
    if _num(f):
        s = _arah(a, f, 2)
        klausa = (", sesuai proyeksi" if s == 0 else
                  f", {'lebih tinggi' if s > 0 else 'lebih rendah'} dari proyeksi {nilai(ev, f)}")
    bag = {"fakta": f"{siapa} {verb}{klausa}.", "tren": "", "kenapa": "", "dampak": "", "rotasi": "",
           "indonesia": ""}

    # tren keputusan
    vals = [e["actual"] for e in per_periode(hist) if _num(e.get("actual"))]
    if len(vals) >= 3:
        if aksi == 0:
            k = 1
            for v in reversed(vals[:-1]):
                if round(v - a, 4) == 0:
                    k += 1
                else:
                    break
            if k >= 2:
                bag["tren"] = f"Keputusan menahan suku bunga {URUTAN.get(k, f'ke-{k}')} kalinya berturut-turut."
        elif aksi:
            perubahan = [_arah(y, x, 2) for x, y in zip(vals[:-2], vals[1:-1])]
            berturut = 1
            for c in reversed(perubahan):
                if c == aksi:
                    berturut += 1
                else:
                    break
            kata = "Kenaikan" if aksi > 0 else "Pemangkasan"
            if berturut >= 2:
                bag["tren"] = f"{kata} {URUTAN.get(berturut, f'ke-{berturut}')} kalinya berturut-turut."
            elif aksi not in perubahan:
                bag["tren"] = f"{kata} pertama dalam {_hitung(len(vals))} keputusan terakhir."

    bag["kenapa"] = (_RATE_KENAPA.get(bank, "Suku bunga acuan menentukan biaya pinjaman dan arah pasar keuangan "
                                       "negara tersebut."))

    # dampak
    s = _arah(a, f, 2) if _num(f) else aksi
    if _num(f) and s != 0:
        sj = "Keputusan yang lebih ketat dari perkiraan" if s > 0 else "Keputusan yang lebih longgar dari perkiraan"
    elif aksi:
        sj = "Kenaikan suku bunga ini" if aksi > 0 else "Pemangkasan suku bunga ini"
    else:
        sj = ""
    if s and sj:
        template = (_RATE_KETAT if s > 0 else _RATE_LONGGAR).get(bank)
        if template:
            bag["dampak"] = _ringkas(template.replace("{s}", sj))
        kunci = f"rate_{bank.lower()}_{'ketat' if s > 0 else 'longgar'}"
        rot = ROTASI.get(kunci)
        if rot:
            bag["rotasi"] = rot
            bag["rotasi_kunci"] = kunci
        id_text = _RATE_ID.get(bank, ("", ""))[0 if s > 0 else 1]
        if id_text:
            bag["indonesia"] = id_text
    elif aksi and _num(f):
        bag["dampak"] = ("Langkah ini sudah diantisipasi pasar, sehingga dampaknya diperkirakan terbatas; perhatian "
                    "beralih ke sinyal kebijakan berikutnya.")
    else:
        bag["dampak"] = ("Reaksi pasar diperkirakan terbatas; perhatian beralih ke panduan bank sentral soal arah "
                    "suku bunga ke depan.")
    return bag


def _ringkas(text):
    return (text.replace("US Treasury", "UST").replace("suku bunga The Fed", "bunga The Fed")
            .replace("  ", " "))


def _dampak(text, ev, vs):
    """Buang subjek pembuka ('Belanja yang lebih kuat dari perkiraan ...') karena sudah ada di poin fakta."""
    if "{vs}" in text:
        head, tail = text.split("{vs}", 1)
        if len(head) < 80 and "," not in head:
            text = "Kondisi ini " + tail.strip()
    return _kapital(_ringkas(_isi(text, ev, vs)))


# ================================================================ rakit
def susun(ev, hist=None):
    """Narasi satu rilis dalam poin. hist = riwayat rilis seri ini (urut waktu, termasuk ev di akhir).
    Urutan poin: fakta -> tren -> kenapa penting -> dampak -> rotasi aset -> Indonesia (bila jelas)."""
    prof = cari_profil(ev)
    hist = [e for e in (hist or []) if _num(e.get("actual"))] or [ev]
    if hist[-1].get("id") != ev.get("id"):
        hist = [e for e in hist if e.get("id") != ev.get("id")] + [ev]
    fq = frekuensi(per_periode(hist))
    banding = baris_banding(ev, prof)
    hasil = {"poin": [], "teks": "", "banding": banding, "kabar": "neutral", "profil": prof.id}
    if not _num(ev.get("actual")):
        return hasil
    if prof.jenis == "rate":
        bag = _narasi_rate(ev, prof, hist)
    else:
        title = (ev.get("title") or "").lower()
        bag = {"fakta": kalimat_apa(ev, prof, hist, fq), "tren": kalimat_tren(ev, hist, prof, fq),
               "kenapa": _isi(_pilih(prof.kenapa, title), ev), "dampak": "", "rotasi": "", "indonesia": ""}
        base, label, vs = _pembanding(ev)
        if label == "previous" and fq != "periode":
            vs = f"dari {fq} sebelumnya"
        arah = _arah(ev["actual"], base, _desimal(ev))
        if arah == 0:
            bag["dampak"] = ("Karena sesuai proyeksi, dampaknya ke pasar diperkirakan terbatas." if label == "forecast"
                             else "Karena tidak berubah, dampaknya ke pasar diperkirakan terbatas.")
        elif arah:
            dampak = prof.naik if arah > 0 else prof.turun
            if dampak:
                bag["dampak"] = _dampak(dampak, ev, vs)
            rot = _ROTASI_PROFIL.get(prof.id, ("", ""))[0 if arah > 0 else 1]
            if rot:
                bag["rotasi"] = ROTASI[rot]
                bag["rotasi_kunci"] = rot
            id_text = prof.id_naik if arah > 0 else prof.id_turun
            if id_text and ev.get("country") != "ID":
                bag["indonesia"] = id_text
    poin = [bag[k] for k in ("fakta", "tren", "kenapa", "dampak", "rotasi", "indonesia")]
    poin = [p for p in poin if p]
    hasil.update(poin=poin, teks="\n".join(f"- {p}" for p in poin), kabar=kabar(ev, prof), bagian=bag)
    return hasil
