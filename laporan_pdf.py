"""
Economic Update dalam bentuk PDF, memakai template Victoria Sekuritas.

Template (aset/latar.pdf) tidak diubah: header, logo, footer dan halaman disclaimer diambil apa adanya dari
PDF template (lihat tools/bikin_latar.py). Generator ini hanya mengisi area konten, tanggal di header dan
nomor halaman.

  buat_pdf(paket, keluar)   paket = [{"event": ev, "riwayat": [...], "berikut": "Jum, 08 Jan 2027 20:30 WIB"}, ...]
                            semua event dalam satu paket dirilis pada jam yang sama.

Cara kerja:
1. Tiap indikator punya tiga versi narasi: lengkap, ringkas, padat. Semuanya diukur di Chromium.
2. Dipilih versi terpanjang yang muat di samping grafik (tinggi maks GRAFIK_MAKS). Tinggi grafik lalu
   disamakan dengan tinggi narasi, jadi grafik dan narasi selalu sejajar rata bawah: narasi pendek ->
   grafik standar, narasi panjang -> grafik ikut membesar.
3. HTML akhir dicetak Chromium ke PDF transparan dan ditumpuk ke latar template (PyMuPDF).
4. Sebelum dan sesudah dicetak tata letak diperiksa: tidak boleh ada teks/grafik yang saling menimpa atau
   keluar area konten. Kalau gagal, raise TataLetakError dan PDF tidak dibuat.
"""
import datetime as dt
import html
import io
import json
import math
import re
import statistics
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pymupdf  # noqa: E402

import narasi  # noqa: E402

ROOT = Path(__file__).resolve().parent
ASET = ROOT / "aset"
LATAR = ASET / "latar.pdf"
FONT = ASET / "font"
WIB = dt.timezone(dt.timedelta(hours=7))

MERAH = "#C00000"
GARIS_JUDUL = "#FF5050"
ABU = "#8C8C8C"

W, H = 540, 780                     # ukuran halaman template (pt)
ATAS_P1, ATAS_LANJUT, BAWAH = 116, 114, 32
KIRI, KANAN = 18, 18
LEBAR = W - KIRI - KANAN
GRAFIK_W, CELAH = 240, 12
NARASI_W = LEBAR - GRAFIK_W - CELAH
GRAFIK_H, GRAFIK_H_MAKS = 148, 190
JARAK_KIRI = 6      # ruang aman di kiri label sumbu-y grafik (pt); dinaikkan otomatis bila pengecekan gagal  # tinggi grafik (proporsi tetap melebar); boleh sedikit membesar bila perlu

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = {"Sen": "Senin", "Sel": "Selasa", "Rab": "Rabu", "Kam": "Kamis", "Jum": "Jumat", "Sab": "Sabtu",
        "Min": "Minggu"}
NEGARA = {"US": "Amerika Serikat", "ID": "Indonesia", "CN": "China", "EU": "Kawasan Euro", "JP": "Jepang",
          "GB": "Inggris", "CA": "Kanada", "DE": "Jerman", "FR": "Prancis", "IT": "Italia"}
HARI_PANJANG = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BANK_SINGKAT = {"US": "Fed", "ID": "BI", "JP": "BoJ", "EU": "ECB", "GB": "BoE", "CA": "BoC", "CN": "PBoC"}


class TataLetakError(RuntimeError):
    pass


def _dt(ev):
    return dt.datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(WIB)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _e(s):
    return html.escape(s or "", quote=False)


# ================================================================ bendera (SVG sederhana, tanpa file luar)
def _bendera(c):
    garis_us = "".join(f'<rect y="{i * 11 / 13:.3f}" width="16" height="{11 / 13 + 0.02:.3f}" '
                       f'fill="{"#B22234" if i % 2 == 0 else "#fff"}"/>' for i in range(13))
    bintang_us = "".join(f'<circle cx="{0.9 + x * 1.3:.2f}" cy="{0.75 + y * 1.1:.2f}" r="0.27" fill="#fff"/>'
                         for x in range(5) for y in range(5))
    bintang_eu = "".join(f'<circle cx="{8 + 3.3 * math.cos(i * math.pi / 6):.2f}" '
                         f'cy="{5.5 + 3.3 * math.sin(i * math.pi / 6):.2f}" r="0.45" fill="#FFCC00"/>'
                         for i in range(12))
    isi = {
        "ID": '<rect width="16" height="5.5" fill="#E70011"/><rect y="5.5" width="16" height="5.5" fill="#fff"/>',
        "US": garis_us + '<rect width="7" height="5.92" fill="#3C3B6E"/>' + bintang_us,
        "CN": '<rect width="16" height="11" fill="#DE2910"/>'
              '<path fill="#FFDE00" d="M3.2 1.2 3.8 3 5.6 3 4.1 4.1 4.7 5.9 3.2 4.8 1.7 5.9 2.3 4.1 0.8 3 2.6 3Z"/>'
              + "".join(f'<circle cx="{x}" cy="{y}" r="0.45" fill="#FFDE00"/>'
                        for x, y in ((6.4, 1.2), (7.4, 2.3), (7.4, 3.8), (6.4, 4.9))),
        "EU": '<rect width="16" height="11" fill="#003399"/>' + bintang_eu,
        "JP": '<rect width="16" height="11" fill="#fff"/><circle cx="8" cy="5.5" r="3.2" fill="#BC002D"/>',
        "GB": '<rect width="16" height="11" fill="#012169"/>'
              '<path d="M0 0L16 11M16 0L0 11" stroke="#fff" stroke-width="2.2"/>'
              '<path d="M0 0L16 11M16 0L0 11" stroke="#C8102E" stroke-width="0.8"/>'
              '<path d="M8 0V11M0 5.5H16" stroke="#fff" stroke-width="3.2"/>'
              '<path d="M8 0V11M0 5.5H16" stroke="#C8102E" stroke-width="1.8"/>',
        "CA": '<rect width="16" height="11" fill="#fff"/><rect width="4" height="11" fill="#D80621"/>'
              '<rect x="12" width="4" height="11" fill="#D80621"/>'
              '<path fill="#D80621" d="M8 2 8.7 3.6 9.9 3.2 9.4 5 10.6 5.4 9.7 6.3 10 7.4 8.4 7.1 8.3 9 7.7 9 '
              '7.6 7.1 6 7.4 6.3 6.3 5.4 5.4 6.6 5 6.1 3.2 7.3 3.6Z"/>',
        "DE": '<rect width="16" height="3.67" fill="#000"/><rect y="3.67" width="16" height="3.67" fill="#DD0000"/>'
              '<rect y="7.33" width="16" height="3.67" fill="#FFCE00"/>',
        "FR": '<rect width="5.33" height="11" fill="#002395"/><rect x="5.33" width="5.34" height="11" fill="#fff"/>'
              '<rect x="10.67" width="5.33" height="11" fill="#ED2939"/>',
        "IT": '<rect width="5.33" height="11" fill="#009246"/><rect x="5.33" width="5.34" height="11" fill="#fff"/>'
              '<rect x="10.67" width="5.33" height="11" fill="#CE2B37"/>',
    }.get(c)
    if not isi:
        return ""
    return (f'<svg class="flag" viewBox="0 0 16 11">{isi}'
            f'<rect width="16" height="11" fill="none" stroke="#BDBDBD" stroke-width="0.4"/></svg>')


# ================================================================ grafik
def _register_font():
    from matplotlib import font_manager
    for f in FONT.glob("Selawik-*.ttf"):
        font_manager.fontManager.addfont(str(f))


_register_font()


def _fmt_sumbu(ev):
    unit = (ev.get("unit") or "").strip()
    d = narasi._desimal(ev)

    def f(v, _pos=None):
        if unit == "%":
            return f"{narasi.angka(v, min(d, 2))}%"
        return narasi.nilai(ev, v, d=0 if abs(v) >= 100 else min(d, 1))
    return f


def _seri(ev, riwayat):
    seri = [e for e in narasi.per_periode(riwayat) if _num(e.get("actual"))]
    akhir = _dt(ev)
    return [e for e in seri if (akhir - _dt(e)).days <= 731]


def ada_grafik(ev, riwayat):
    """(ada grafik, ada garis proyeksi)"""
    seri = _seri(ev, riwayat)
    return len(seri) >= 2, sum(1 for e in seri if _num(e.get("forecast"))) >= 2


def _x(e):
    """Posisi titik di sumbu waktu: bulan periode data (data November -> November), bukan bulan rilis.
    Data mingguan/harian dan periode yang bukan bulan memakai tanggal rilis."""
    per = narasi.periode(e) or ""
    for i, nama in enumerate(narasi.BULAN, 1):
        if per.startswith(nama + " ") and per.split()[-1].isdigit():
            return dt.datetime(int(per.split()[-1]), i, 15)
    return _dt(e).replace(tzinfo=None)


def grafik_svg(ev, riwayat, w, h):
    """Garis merah Victoria (actual) + garis putus-putus abu-abu (proyeksi, bila ada).
    Tanpa bingkai, tanpa fill, tanpa gridline."""
    seri = _seri(ev, riwayat)
    xs = [_x(e) for e in seri]
    ys = [e["actual"] for e in seri]
    fx = [_x(e) for e in seri if _num(e.get("forecast"))]
    fy = [e["forecast"] for e in seri if _num(e.get("forecast"))]
    ada_proyeksi = len(fy) >= 2
    rate = narasi.cari_profil(ev).jenis == "rate"

    plt.rcParams.update({"font.family": "Selawik", "font.weight": "light", "svg.fonttype": "path"})
    fig = plt.figure(figsize=(w / 72, h / 72))
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    gaya = {"drawstyle": "steps-post"} if rate else {}
    if ada_proyeksi:
        ax.plot(fx, fy, color=ABU, lw=0.9, ls=(0, (3, 2)), zorder=2, **gaya)
    ax.plot(xs, ys, color=MERAH, lw=1.5, zorder=3, solid_joinstyle="round", **gaya)
    ax.plot([xs[-1]], [ys[-1]], "o", color=MERAH, ms=3.2, zorder=4)
    semua = ys + (fy if ada_proyeksi else [])
    lo, hi = min(semua), max(semua)
    pad = (hi - lo) * 0.12 or abs(hi) * 0.1 or 1
    ax.set_ylim(lo - pad, hi + pad)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.grid(False)
    ax.tick_params(length=0, labelsize=6.3, colors="#555555", pad=2)
    y0, y1 = ax.get_ylim()
    tick = matplotlib.ticker.MaxNLocator(max(3, min(6, int(h / 40)))).tick_values(y0, y1)
    jarak = (y1 - y0) * 0.07          # label sumbu-y tidak boleh mepet ke label tanggal di bawah
    ax.yaxis.set_major_locator(matplotlib.ticker.FixedLocator([t for t in tick if y0 + jarak <= t <= y1 - jarak / 2]))
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(_fmt_sumbu(ev)))
    ax.xaxis.set_major_locator(mdates.MonthLocator())          # label per bulan, ditulis vertikal
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _p: (lambda d: f"{BLN[d.month - 1]} {d.year % 100:02d}")(mdates.num2date(v))))
    ax.set_xlim(xs[0] - dt.timedelta(days=8), xs[-1] + dt.timedelta(days=8))
    for t in ax.get_xticklabels():
        t.set_rotation(90)
        t.set_fontsize(5.8)
    # nilai terakhir ditulis di kanan titik akhir, di luar jalur garis
    label = ax.annotate(narasi.nilai(ev, ys[-1]), (xs[-1], ys[-1]), xytext=(4, 0), textcoords="offset points",
                        ha="left", va="center", fontsize=6.8, color=MERAH, fontweight="semibold", zorder=5,
                        annotation_clip=False)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    lebar_y = max(t.get_window_extent(r).width for t in ax.get_yticklabels() if t.get_text()) / fig.dpi * 72
    tinggi_x = max(t.get_window_extent(r).height for t in ax.get_xticklabels() if t.get_text()) / fig.dpi * 72
    lebar_label = label.get_window_extent(r).width / fig.dpi * 72 + 6
    kiri, bawah = (lebar_y + 4 + JARAK_KIRI) / w, (tinggi_x + 4) / h
    kanan, atas = 1 - (lebar_y + 6 + lebar_label) / w, 1 - (tinggi_x + 9) / h
    ax.set_position([kiri, bawah, kanan, atas])
    # Pastikan semua label (termasuk label tanggal vertikal di ujung) berada di dalam gambar:
    # bila ada yang menonjol keluar, area plot digeser/dipersempit secukupnya.
    for _ in range(3):
        fig.canvas.draw()
        kotak = [t.get_window_extent(r) for t in ax.get_xticklabels() + ax.get_yticklabels() + [label]
                 if t.get_visible() and t.get_text()]
        x0 = min(b.x0 for b in kotak) / fig.dpi * 72
        x1 = max(b.x1 for b in kotak) / fig.dpi * 72
        y0 = min(b.y0 for b in kotak) / fig.dpi * 72
        kurang_kiri = max(0, JARAK_KIRI - x0)
        kurang_kanan, kurang_bawah = max(0, x1 - (w - 1)), max(0, 1 - y0)
        if not (kurang_kiri or kurang_kanan or kurang_bawah):
            break
        kiri += kurang_kiri / w
        bawah += kurang_bawah / h
        kanan -= (kurang_kiri + kurang_kanan) / w
        atas -= kurang_bawah / h
        ax.set_position([kiri, bawah, kanan, atas])
    buf = io.StringIO()
    fig.savefig(buf, format="svg", transparent=True)
    plt.close(fig)
    svg = buf.getvalue()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'width="[^"]+" height="[^"]+"', f'width="{w}pt" height="{h}pt"', svg, count=1)
    return svg.replace("<svg ", '<svg class="chart" ', 1)


# ================================================================ narasi
def _panah(arah):
    if arah > 0:
        return '<svg class="pn" viewBox="0 0 10 10"><path d="M5 1 L9.5 9 L0.5 9 Z"/></svg>'
    if arah < 0:
        return '<svg class="pn" viewBox="0 0 10 10"><path d="M0.5 1 L9.5 1 L5 9 Z"/></svg>'
    return ""


def kotak_angka(ev):
    """Tabel kecil Actual / Proyeksi / Previous dengan panah selisih. Kolom tanpa data tidak ditampilkan."""
    prof = narasi.cari_profil(ev)
    a, d = ev["actual"], narasi._desimal(ev)
    kol = [("Actual", f'<b>{_e(narasi.nilai(ev, a))}</b>', "")]
    for key, label in (("forecast", "Forecast"), ("previous", "Previous")):
        b = ev.get(key)
        if not _num(b):
            continue
        arah = narasi._arah(a, b, d)
        sel = ("sama" if arah == 0 else
               f"{_panah(arah)}&#8239;{_e(narasi.selisih(ev, a - b, prof).lstrip('+'))}")
        kol.append((label, _e(narasi.nilai(ev, b)), sel))
    sel = "".join(f'<td>{c[2]}</td>' for c in kol)
    return ('<table class="angka"><tr>' + "".join(f"<th>{c[0]}</th>" for c in kol) + "</tr><tr>"
            + "".join(f'<td class="v{" a" if i == 0 else ""}">{c[1]}</td>' for i, c in enumerate(kol))
            + f'</tr><tr class="sel">{sel}</tr></table>')


def ringkasan_angka(ev):
    """'Actual 6,25% · Proyeksi 6,00% ▲ +25 bp · Previous 6,00% ▲ +25 bp' (proyeksi hilang bila tidak ada)."""
    prof = narasi.cari_profil(ev)
    a, d = ev["actual"], narasi._desimal(ev)
    out = [f'<span class="seg">Actual <b>{_e(narasi.nilai(ev, a))}</b></span>']
    for key, label in (("forecast", "Forecast"), ("previous", "Previous")):
        b = ev.get(key)
        if not _num(b):
            continue
        arah = narasi._arah(a, b, d)
        sel = "" if arah == 0 else f" {_panah(arah)}&#8239;{_e(narasi.selisih(ev, a - b, prof))}"
        out.append(f'<span class="seg">{label} {_e(narasi.nilai(ev, b))}{sel}</span>')
    return ' <span class="tt">·</span> '.join(out)


_GANTI = ["berpeluang", "cenderung"]


def rapikan(teks):
    """Gaya tulisan analis: tanpa titik koma, dan kata 'berpotensi' tidak diulang dalam satu paragraf."""
    t = re.sub(r"\s*;\s*(\w)", lambda m: ". " + m.group(1).upper(), teks)
    n = [0]

    def ganti(m):
        n[0] += 1
        return m.group(0) if n[0] == 1 else _GANTI[(n[0] - 2) % len(_GANTI)]
    return re.sub(r"\bberpotensi\b", ganti, t)


def _klausa(teks):
    """'Kondisi ini berpotensi ...' -> 'berpotensi ...'; kalimat lain -> huruf awal kecil, tanpa titik."""
    t = teks.strip().rstrip(".")
    t = re.sub(r"^(Kondisi ini|Hal ini|Kenaikan ini|Penurunan ini)\s+", "", t)
    return t[:1].lower() + t[1:] if not t[:2].isupper() else t


def _inti(klausa):
    """Bagian pertama klausa, sebelum koma/titik koma pertama."""
    return re.split(r"[,;]\s", klausa, maxsplit=1)[0].strip()


def _kalimat1(teks):
    return re.split(r"(?<=\.)\s+(?=[A-Z])", teks.strip(), maxsplit=1)[0]


def _jadwal(berikut):
    """'Jum, 08 Jan 2027 20:30 WIB' -> 'Jumat, 8 Januari 2027 pukul 20:30 WIB'."""
    m = re.match(r"(\w+), (\d+) (\w+) (\d{4}) (\d{2}:\d{2}) WIB", berikut or "")
    if not m:
        return ""
    hari, tgl, bln, th, jam = m.groups()
    bln = BULAN[BLN.index(bln)] if bln in BLN else bln
    return f"{HARI.get(hari, hari)}, {int(tgl)} {bln} {th} pukul {jam} WIB"


def _konteks(ev, riwayat):
    """Kisaran dan rata-rata setahun terakhir, plus besarnya kejutan terhadap proyeksi."""
    seri = [e for e in narasi.per_periode(riwayat) if _num(e.get("actual"))]
    akhir = _dt(ev)
    tahun = [e for e in seri if 0 <= (akhir - _dt(e)).days <= 366]
    out = []
    prof = narasi.cari_profil(ev)
    if len(tahun) >= 5:
        vals = [e["actual"] for e in tahun]
        lo, hi = min(vals), max(vals)
        if prof.jenis == "rate":
            out.append(f"Dalam setahun terakhir suku bunga bergerak di kisaran {narasi.nilai(ev, lo)} hingga "
                       f"{narasi.nilai(ev, hi)}." if lo != hi else
                       f"Dalam setahun terakhir suku bunga tidak berubah di {narasi.nilai(ev, lo)}.")
        else:
            out.append(f"Dalam setahun terakhir angkanya bergerak di kisaran {narasi.nilai(ev, lo)} hingga "
                       f"{narasi.nilai(ev, hi)}, dengan rata-rata {narasi.nilai(ev, statistics.mean(vals))}.")
    f = ev.get("forecast")
    if _num(f) and ev["actual"] != f:
        lalu = [abs(e["actual"] - e["forecast"]) for e in tahun[:-1] if _num(e.get("forecast"))]
        if len(lalu) >= 5 and abs(ev["actual"] - f) > max(lalu):
            out.append("Selisih terhadap proyeksi kali ini menjadi yang terbesar dalam setahun terakhir.")
    return " ".join(out)


def _skenario(ev, berikut, singkat=False):
    """'Yang perlu dicermati': jadwal rilis berikutnya + dua arah kemungkinan."""
    prof = narasi.cari_profil(ev)
    jadwal = _jadwal(berikut)
    awal = f"Rilis berikutnya dijadwalkan pada {jadwal}." if jadwal else ""
    if singkat:
        return awal
    if prof.jenis == "rate":
        bank = prof.bank or ev.get("country")
        ketat, longgar = narasi._RATE_KETAT.get(bank), narasi._RATE_LONGGAR.get(bank)
        if not (ketat and longgar):
            return awal
        siapa = narasi._BANK.get(bank, "bank sentral")
        k = _inti(_klausa(narasi._ringkas(ketat.replace("{s}", "").strip())))
        lg = _inti(_klausa(narasi._ringkas(longgar.replace("{s}", "").strip())))
        return (f"{awal} Pasar akan mencermati panduan {siapa} soal arah suku bunga. Sinyal pengetatan "
                f"{k}, sedangkan sinyal pelonggaran {lg}.").strip()
    naik, turun = prof.naik, prof.turun
    if not (naik and turun):
        return awal
    kn = _inti(_klausa(narasi._dampak(naik, ev, "dari perkiraan")))
    kt = _inti(_klausa(narasi._dampak(turun, ev, "dari perkiraan")))
    return (f"{awal} Bila angkanya lebih tinggi dari perkiraan, {kn}. Sebaliknya, bila lebih rendah, "
            f"{kt}.").strip()


def _nama_aset(n):
    return n if n[:2].isupper() else n[:1].lower() + n[1:]


def _daftar(xs):
    xs = [_nama_aset(x) for x in xs]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " dan " + xs[-1]


def _potensi(ev, bag):
    """(judul, kalimat_aset, kalimat_lanjutan) atau None. Bila rilis sesuai proyeksi, arah terhadap previous
    dipakai sebagai skenario bila tren berlanjut."""
    kunci, awal, teks = bag.get("rotasi_kunci"), "", bag.get("rotasi", "")
    if not kunci:
        prof = narasi.cari_profil(ev)
        a, p, d = ev.get("actual"), ev.get("previous"), narasi._desimal(ev)
        if not (_num(a) and _num(p)) or narasi._arah(a, p, d) == 0:
            return None
        arah = narasi._arah(a, p, d)
        if prof.jenis == "rate":
            kunci = f"rate_{(prof.bank or ev.get('country') or '').lower()}_{'ketat' if arah > 0 else 'longgar'}"
        else:
            kunci = narasi._ROTASI_PROFIL.get(prof.id, ("", ""))[0 if arah > 0 else 1]
        awal, teks = "Bila tren ini berlanjut, ", narasi.ROTASI.get(kunci, "")
    aset = narasi.POTENSI.get(kunci)
    if not aset:
        return None
    naik = [n for n, x in aset if x > 0]
    turun = [n for n, x in aset if x < 0]
    if naik and turun:
        kal = f"{_daftar(naik)} berpeluang menguat, sementara {_daftar(turun)} cenderung melemah."
    elif naik:
        kal = f"{_daftar(naik)} berpeluang menguat."
    else:
        kal = f"{_daftar(turun)} cenderung melemah."
    kal = awal + kal if awal else kal[:1].upper() + kal[1:]
    lanjut = re.split(r"(?<=\.)\s+(?=Bila)", teks, maxsplit=1)
    return "Potensi Pergerakan Aset", kal, lanjut[1] if len(lanjut) > 1 else ""


def judul_utama(ev, riwayat, fakta):
    """Judul poin pertama: inti rilis dalam satu kalimat pendek."""
    prof = narasi.cari_profil(ev)
    if prof.jenis == "rate":
        return _inti(fakta)
    sj = narasi.subjek(ev, prof)
    a, f, p, d = ev["actual"], ev.get("forecast"), ev.get("previous"), narasi._desimal(ev)
    if _num(f):
        arah = narasi._arah(a, f, d)
        if arah == 0:
            return f"{sj} sesuai proyeksi"
        return f"{sj} {narasi._magnitude(ev, riwayat)}{'di atas' if arah > 0 else 'di bawah'} proyeksi"
    if _num(p):
        arah = narasi._arah(a, p, d)
        return f"{sj} {'naik' if arah > 0 else 'turun' if arah < 0 else 'stabil'}"
    return sj


def varian_narasi(ev, riwayat, berikut):
    """Empat versi poin [(judul, isi_html)] dari paling lengkap (0) ke paling padat (3)."""
    b = narasi.susun(ev, riwayat).get("bagian") or {}
    fakta, tren, kenapa, dampak = b.get("fakta", ""), b.get("tren", ""), b.get("kenapa", ""), b.get("dampak", "")
    indo = re.sub(r"^Bagi Indonesia,\s*", "", b.get("indonesia", ""))
    indo = indo[:1].upper() + indo[1:]
    pot = _potensi(ev, b)
    kont = _konteks(ev, riwayat)
    j1 = judul_utama(ev, riwayat, fakta)
    out = []
    for lv in range(4):
        p = []
        isi1 = [fakta, tren, kont] if lv <= 1 else [fakta, tren] if lv == 2 else [fakta]
        p.append((j1, " ".join(x for x in isi1 if x)))
        dm = " ".join(x for x in (kenapa, dampak) if x) if lv <= 1 else (dampak or kenapa)
        if lv == 3 and dm:
            dm = _kalimat1(dm)
        if dm:
            p.append(("Dampak ke Kebijakan dan Pasar", dm))
        if pot:
            jp, kal, lanjut = pot
            p.append((jp, " ".join(x for x in (kal, lanjut if lv <= 1 else "") if x)))
        if indo:
            p.append(("Implikasi bagi Indonesia", indo))
        sk = _skenario(ev, berikut, singkat=lv >= 2)
        if sk:
            p.append(("Yang Perlu Dicermati", sk))
        out.append([(j, _e(rapikan(t))) for j, t in p])
    return out


# ================================================================ HTML
BELAH_KETUPAT = ('<svg class="bk" viewBox="0 0 20 20"><g fill="#C00000">'
                 '<path d="M10 0 L13 3.5 L10 7 L7 3.5Z"/><path d="M10 13 L13 16.5 L10 20 L7 16.5Z"/>'
                 '<path d="M0 10 L3.5 7 L7 10 L3.5 13Z"/><path d="M13 10 L16.5 7 L20 10 L16.5 13Z"/></g></svg>')


def _css():
    ff = "".join(
        f"@font-face{{font-family:'Selawik';font-weight:{w};src:url('{(FONT / f'Selawik-{n}.ttf').as_uri()}')}}"
        for n, w in (("Light", 300), ("Semilight", 350), ("Regular", 400), ("Semibold", 600), ("Bold", 700)))
    return ff + f"""
@page{{size:{W}pt {H}pt;margin:{ATAS_LANJUT}pt {KANAN}pt {BAWAH}pt {KIRI}pt}}
@page:first{{margin-top:{ATAS_P1}pt}}
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0;background:transparent}}
body{{width:{LEBAR}pt;font-family:'Selawik';font-weight:300;font-size:8.4pt;line-height:1.42;color:#1f1f1f}}
.blok{{break-inside:avoid;margin:0}}
.hal{{display:block}}
.blok.pecah{{break-inside:auto}}
.kepala{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:2pt 10pt;
  border-bottom:0.5pt solid {GARIS_JUDUL};padding-bottom:2pt;margin-bottom:7pt;break-after:avoid}}
h2{{margin:0;font-weight:300;font-size:14pt;line-height:1.15;color:{MERAH};letter-spacing:0.1pt;
  text-transform:uppercase}}
.sub{{display:inline-flex;align-items:center;gap:4pt;font-size:7.6pt;color:#6b6b6b;white-space:nowrap}}
svg.flag{{width:13pt;height:9pt;display:block}}
.baris{{display:flex;gap:{CELAH}pt;align-items:flex-start}}
.kiri{{flex:0 0 {GRAFIK_W}pt;width:{GRAFIK_W}pt}}
.kiri svg.chart{{display:block}}
table.angka{{width:100%;border-collapse:collapse;margin:3pt 0 2pt 0;font-size:7pt;line-height:1.2;
  text-align:left;table-layout:fixed;border-top:0.75pt solid {MERAH};border-bottom:0.75pt solid {MERAH}}}
table.angka th{{font-weight:300;color:#6b6b6b;padding:2pt 0 0 0;font-size:6.4pt}}
table.angka td{{padding:0;white-space:nowrap}}
table.angka td.v{{font-size:8pt;font-weight:400;padding-top:0.5pt}}
table.angka td.v.a{{color:{MERAH}}}
table.angka td.v b{{font-weight:600}}
table.angka tr.sel td{{font-size:6.3pt;color:#555;padding-bottom:2pt}}
.narasi{{flex:0 0 {NARASI_W}pt;width:{NARASI_W}pt;min-width:0}}
.lanjut{{margin-top:2pt}}
.ket{{font-size:6.6pt;color:#6b6b6b;line-height:1.3}}
.ket:empty{{display:none}}
.leg{{display:inline-flex;align-items:center;gap:3pt;margin-right:8pt}}
svg.lg{{width:12pt;height:4pt}}
.poin{{break-inside:avoid;margin:0 0 5pt 0}}
.poin:last-child{{margin-bottom:0}}
.poin h3{{padding-left:12pt;text-indent:-12pt;margin:0 0 1pt 0;font-size:8.4pt;font-weight:600;color:#111;
  line-height:1.35}}
.poin h3 b{{font-weight:700}}
.poin p{{margin:0;padding-left:12pt;text-align:justify;hyphens:none}}
.chips{{display:flex;flex-wrap:wrap;gap:2.5pt 4pt;margin:1pt 0 2.5pt 0}}
.cp{{display:inline-flex;align-items:center;gap:2pt;border:0.5pt solid #D9D9D9;border-radius:2pt;
  padding:0.6pt 4pt;font-size:7.6pt;line-height:1.3;white-space:nowrap;font-weight:350}}
svg.bk{{width:7pt;height:7pt;margin-right:5pt;vertical-align:-0.5pt}}
svg.pn{{width:5.4pt;height:5.4pt;fill:#111;vertical-align:0.2pt;flex:none}}
.tt{{color:#9a9a9a;padding:0 2pt}}
.seg{{white-space:nowrap}}
.ukur{{width:{NARASI_W}pt;margin-bottom:20pt}}
.ukurkiri{{width:{GRAFIK_W}pt;margin-bottom:20pt}}
"""


def judul(ev):
    t = ev.get("title") or ""
    if narasi.cari_profil(ev).jenis == "rate" and t.lower() in ("interest rate", "interest rate decision"):
        return f"{BANK_SINGKAT.get(ev.get('country'), '')} Interest Rate Decision".strip()
    return t


def _poin_html(poin):
    return "".join(f'<div class="poin"><h3>{BELAH_KETUPAT}{_e(j[:1].upper() + j[1:])}</h3><p>{t}</p></div>'
                   for j, t in poin)


def _kiri(item, tinggi_grafik):
    ev = item["event"]
    punya, ada_proyeksi = ada_grafik(ev, item["riwayat"])
    sumber = narasi.sumber_singkat(ev)
    sumber = f"Sumber: {sumber}, TradingView" if sumber else "Sumber: TradingView"
    leg = ('<span class="leg"><svg class="lg" viewBox="0 0 12 4"><line x1="0" y1="2" x2="12" y2="2" '
           f'stroke="{MERAH}" stroke-width="1.6"/></svg>Actual</span><span class="leg"><svg class="lg" '
           f'viewBox="0 0 12 4"><line x1="0" y1="2" x2="12" y2="2" stroke="{ABU}" stroke-width="1" '
           'stroke-dasharray="2.4 1.6"/></svg>Forecast</span>' if ada_proyeksi else "")
    svg = grafik_svg(ev, item["riwayat"], GRAFIK_W, tinggi_grafik) if punya else ""
    return (f'<div class="kiri">{svg}<div class="ket">{leg}</div>{kotak_angka(ev)}'
            f'<div class="ket">{_e(sumber)}</div></div>')


def _blok(item, poin, tinggi_grafik):
    ev = item["event"]
    c = ev.get("country")
    t = _dt(ev)
    rilis = f"{HARI_PANJANG[t.weekday()]}, {t.day} {BLN[t.month - 1]} {t.year} · {t:%H:%M} WIB"
    sub = " · ".join(x for x in (NEGARA.get(c, c), narasi.periode(ev), rilis) if x)
    kepala = (f'<div class="kepala"><h2>{_e(judul(ev))}</h2><span class="sub">{_e(sub)}{_bendera(c)}</span>'
              f'</div>')
    return (f'<section class="blok">{kepala}<div class="baris">{_kiri(item, tinggi_grafik)}'
            f'<div class="narasi">{_poin_html(poin)}</div></div><div class="lanjut"></div></section>')


def _doc(body):
    return (f'<!doctype html><html lang="id"><head><meta charset="utf-8"><style>{_css()}</style></head>'
            f'<body>{body}</body></html>')


# Pengecekan di Chromium sebelum mencetak. Poin yang tetap tidak muat di samping grafik (kasus ekstrem)
# dipindah utuh ke bawah; blok setinggi lebih dari satu halaman boleh dipecah per poin. Lalu semua kotak
# teks dan grafik diperiksa supaya tidak saling menimpa dan tidak keluar kolom.
_JS_CEK = f"""
() => {{
  const pt = 96/72, tinggiHal = ({H} - {ATAS_LANJUT} - {BAWAH}) * pt, lebar = {LEBAR} * pt;
  document.querySelectorAll('.blok').forEach(b => {{
    const g = b.querySelector('.kiri'), n = b.querySelector('.narasi'), l = b.querySelector('.lanjut');
    if (g) {{
      const batas = g.getBoundingClientRect().height + 8 * pt;
      while (n.children.length > 1 && n.getBoundingClientRect().height > batas) l.prepend(n.lastElementChild);
    }}
    if (b.getBoundingClientRect().height > tinggiHal) b.classList.add('pecah');
  }});
  // susun halaman: maks 2 indikator per halaman. Sisa ruang dibagi proporsional: sedikit di atas
  // indikator pertama, sedikit lebih banyak di antara keduanya, sisanya di bawah (dengan batas, supaya
  // kedua indikator tetap terasa satu halaman dan tidak berjauhan).
  const tinggiP1 = ({H} - {ATAS_P1} - {BAWAH}) * pt;
  const bloks = [...document.querySelectorAll('.blok')];
  const halaman = [];
  for (const b of bloks) {{
    const h = b.getBoundingClientRect().height;
    const hal = halaman[halaman.length - 1];
    const batasHal = (halaman.length <= 1 ? tinggiP1 : tinggiHal) - 4;
    if (hal && hal.isi.length < 2 && !hal.besar && hal.tinggi + h + 14 * pt <= batasHal && h <= tinggiHal) {{
      hal.isi.push(b); hal.tinggi += h + 14 * pt;
    }} else {{
      halaman.push({{isi: [b], tinggi: h, besar: h > tinggiHal}});
    }}
  }}
  halaman.forEach((hal, i) => {{
    const div = document.createElement('div');
    div.className = 'hal';
    if (i < halaman.length - 1) div.style.breakAfter = 'page';
    hal.isi[0].parentNode.insertBefore(div, hal.isi[0]);
    const tinggi = (i === 0 ? tinggiP1 : tinggiHal) - 3;
    const isi = hal.isi.reduce((a, b) => a + b.getBoundingClientRect().height, 0);
    const sisa = Math.max(0, tinggi - isi - (hal.isi.length - 1) * 14 * pt);
    const atas = Math.min(sisa * 0.2, 14 * pt), antara = Math.min(sisa * 0.35, 30 * pt);
    hal.isi.forEach((b, j) => {{
      b.style.marginTop = (j === 0 ? atas : 14 * pt + antara) + 'px';
      div.appendChild(b);
    }});
  }});
  const kotak = [];
  document.querySelectorAll('.blok').forEach(b => {{
    const w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
    let n; while ((n = w.nextNode())) {{
      if (!n.textContent.trim() || n.parentElement.closest('svg')) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      for (const k of r.getClientRects()) if (k.width > 0.5 && k.height > 0.5) kotak.push({{jenis:'teks', k}});
    }}
    b.querySelectorAll('svg.chart').forEach(s => kotak.push({{jenis:'grafik', k:s.getBoundingClientRect()}}));
  }});
  const masalah = [];
  for (const a of kotak) if (a.k.left < -0.5 || a.k.right > lebar + 0.5) masalah.push('keluar kolom: ' + a.jenis);
  for (let i = 0; i < kotak.length; i++) for (let j = i + 1; j < kotak.length; j++) {{
    const a = kotak[i].k, b = kotak[j].k;
    const ix = Math.min(a.right, b.right) - Math.max(a.left, b.left), iy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (ix > 1 && iy > 1.5) masalah.push('tumpang: ' + kotak[i].jenis + '/' + kotak[j].jenis);
  }}
  return masalah.slice(0, 10);
}}
"""

_JS_UKUR = """
() => [...document.querySelectorAll('.ukur')].map(u => [+u.dataset.b, +u.dataset.v, u.getBoundingClientRect().height * 72 / 96])
"""


class _Browser:
    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            self.b = self._pw.chromium.launch()
        except Exception:
            self.b = self._pw.chromium.launch(channel="chrome")
        self.tmp = tempfile.TemporaryDirectory()
        return self

    def buka(self, html_doc):
        f = Path(self.tmp.name) / f"isi{len(list(Path(self.tmp.name).iterdir()))}.html"
        f.write_text(html_doc, encoding="utf-8")
        page = self.b.new_page(viewport={"width": int(W * 96 / 72), "height": 1200})
        page.emulate_media(media="print")
        page.goto(f.as_uri())
        page.evaluate("document.fonts.ready")
        return page

    def __exit__(self, *a):
        self.b.close()
        self._pw.stop()
        self.tmp.cleanup()


_JS_UKUR_KIRI = """
() => [...document.querySelectorAll('.ukurkiri')].map(u => [+u.dataset.b, u.getBoundingClientRect().height * 72 / 96])
"""


def susun_html(paket, br):
    """Kolom kiri (grafik + kotak angka + sumber) berukuran tetap. Dipilih versi narasi terlengkap yang muat
    sejajar kolom kiri. Bila versi terpadat pun masih lebih tinggi, grafik dibesarkan sedikit (proporsi tetap
    wajar, maks GRAFIK_H_MAKS)."""
    varian = [varian_narasi(it["event"], it["riwayat"], it.get("berikut")) for it in paket]
    ukur = "".join(f'<div class="ukur" data-b="{i}" data-v="{v}">{_poin_html(p)}</div>'
                   for i, vs in enumerate(varian) for v, p in enumerate(vs))
    ukur += "".join(f'<div class="ukurkiri" data-b="{i}">{_kiri(it, GRAFIK_H)}</div>' for i, it in enumerate(paket))
    page = br.buka(_doc(ukur))
    tinggi = {(b, v): h for b, v, h in page.evaluate(_JS_UKUR)}
    kiri = dict(page.evaluate(_JS_UKUR_KIRI))      # tinggi kolom kiri dengan grafik standar
    page.close()
    blok = []
    for i, it in enumerate(paket):
        ruang = GRAFIK_H_MAKS - GRAFIK_H
        # versi terlengkap yang muat bila grafik dibesarkan sampai batas wajar
        pilih = next((v for v in range(len(varian[i])) if tinggi[(i, v)] <= kiri[i] + ruang + 4),
                     len(varian[i]) - 1)
        lebih = tinggi[(i, pilih)] - kiri[i]
        gh = GRAFIK_H + min(ruang, max(0, lebih))     # grafik menyesuaikan supaya kedua kolom rata bawah
        blok.append(_blok(it, varian[i][pilih], round(gh, 1)))
    return _doc("".join(blok))


# ================================================================ PDF
def _cetak(paket):
    with _Browser() as br:
        page = br.buka(susun_html(paket, br))
        masalah = page.evaluate(_JS_CEK)
        if masalah:
            raise TataLetakError("; ".join(masalah))
        return page.pdf(print_background=False, prefer_css_page_size=True)


def _teks_spasi(page, teks, kanan, baseline, size, spasi, fontfile, color=(1, 1, 1)):
    font = pymupdf.Font(fontfile=str(fontfile))
    lebar = sum(font.text_length(c, fontsize=size) for c in teks) + spasi * (len(teks) - 1)
    x = kanan - lebar
    for c in teks:
        page.insert_text((x, baseline), c, fontsize=size, fontname="selawik", fontfile=str(fontfile), color=color)
        x += font.text_length(c, fontsize=size) + spasi


def _periksa_pdf(isi):
    """Semua teks dan gambar isi harus berada di area konten tiap halaman."""
    for i, pg in enumerate(isi):
        atas = ATAS_P1 if i == 0 else ATAS_LANJUT
        for blk in pg.get_text("dict")["blocks"]:
            x0, y0, x1, y1 = blk["bbox"]
            if x0 < KIRI - 1 or x1 > W - KANAN + 1 or y0 < atas - 4 or y1 > H - BAWAH + 4:
                raise TataLetakError(f"teks keluar area konten di halaman {i + 1}: {blk['bbox']}")
        for d in pg.get_drawings():
            r = d["rect"]
            if r.width * r.height > 0 and (r.x0 < KIRI - 1 or r.x1 > W - KANAN + 1 or r.y0 < atas - 4
                                           or r.y1 > H - BAWAH + 4):
                raise TataLetakError(f"grafik keluar area konten di halaman {i + 1}: {tuple(r)} "
                                     f"fill={d.get('fill')} items={[it[0] for it in d['items']][:6]}")


def buat_pdf(paket, keluar, tanggal=None):
    """paket: daftar item satu jam rilis (lihat docstring modul). Menulis PDF ke `keluar`, mengembalikan path.
    tanggal: teks tanggal di header (default tanggal rilis), mis. rentang minggu untuk rekap mingguan."""
    if not paket:
        raise ValueError("paket kosong")
    global JARAK_KIRI
    asal = JARAK_KIRI
    try:
        for coba in range(3):          # bila ada yang menonjol keluar area, ulangi dengan jarak lebih lega
            try:
                isi = pymupdf.open(stream=_cetak(paket), filetype="pdf")
                _periksa_pdf(isi)
                break
            except TataLetakError:
                if coba == 2:
                    raise
                JARAK_KIRI += 8
    finally:
        JARAK_KIRI = asal
    latar = pymupdf.open(LATAR)
    out = pymupdf.open()
    rect = pymupdf.Rect(0, 0, W, H)
    light = FONT / "Selawik-Light.ttf"
    for i in range(len(isi)):
        pg = out.new_page(width=W, height=H)
        pg.show_pdf_page(rect, latar, 0 if i == 0 else 1)
        pg.show_pdf_page(rect, isi, i)
    pg = out.new_page(width=W, height=H)
    pg.show_pdf_page(rect, latar, 2)
    # tanggal rilis di header halaman pertama, huruf berjarak seperti template
    t = _dt(paket[0]["event"])
    _teks_spasi(out[0], tanggal or f"{t.day} {BULAN[t.month - 1]} {t.year}", 520.6, 93.1, 10.6, 3.15, light)
    for i in range(1, len(out)):
        _teks_spasi(out[i], str(i + 1), 522.4, 774.6, 8, 0, light)
    meta = out.metadata
    meta.update({"title": f"Economic Update {t:%d-%m-%Y %H.%M} WIB",
                 "author": "Research Division, PT Victoria Sekuritas Indonesia"})
    out.set_metadata(meta)
    out.subset_fonts()
    out.save(str(keluar), garbage=4, deflate=True)
    return Path(keluar)


SINGKATAN = {"non farm payrolls": "NFP", "initial jobless claims": "Jobless Claims", "nonfarm payrolls": "NFP",
             "gdp growth rate": "GDP", "balance of trade": "Trade Balance", "foreign exchange reserves": "FX Reserves",
             "ism manufacturing pmi": "ISM Manufacturing PMI", "ism services pmi": "ISM Services PMI",
             "nbs manufacturing pmi": "PMI", "michigan consumer sentiment": "Michigan Sentiment",
             "michigan inflation expectations": "Michigan Inflation Expectations",
             "retail sales control group": "Retail Sales Control Group", "jolts job openings": "JOLTS"}


def nama_pendek(ev):
    """'Core Inflation Rate YoY' -> 'Core Inflation', 'Non Farm Payrolls' -> 'NFP', keputusan bunga -> 'BoJ Rate'."""
    if narasi.cari_profil(ev).jenis == "rate":
        return f"{BANK_SINGKAT.get(ev.get('country'), '')} Rate".strip()
    t = re.sub(r"\s+(YoY|MoM|QoQ|Prel|Adv|Flash|Final|2nd Est|3rd Est|Revised)\b", "", ev.get("title") or "",
               flags=re.I).strip()
    t = re.sub(r"\bInflation Rate\b", "Inflation", t)
    return SINGKATAN.get(t.lower(), t)


def _gabung(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " & " + xs[-1]


def nama_file(paket):
    """'Economic Update_NFP, Core Inflation & PMI US.pdf' (nama indikator, lalu kode negara)."""
    nama, negara = [], []
    for it in paket:
        n, c = nama_pendek(it["event"]), it["event"].get("country") or ""
        if n not in nama:
            nama.append(n)
        if c and c not in negara:
            negara.append(c)
    if len(nama) > 5:
        nama = nama[:4] + [f"{len(nama) - 4} lainnya"]
    teks = f"{_gabung(nama)} {' '.join(negara)}".strip()
    teks = re.sub(r"[\\/:*?\"<>|]", "-", teks)          # karakter terlarang di nama file
    return f"Economic Update_{teks}.pdf"


if __name__ == "__main__":       # uji cepat: python laporan_pdf.py contoh.json paket keluar.pdf
    import sys
    d = json.load(open(sys.argv[1]))
    print(buat_pdf(d["paket"][sys.argv[2]], sys.argv[3]))
