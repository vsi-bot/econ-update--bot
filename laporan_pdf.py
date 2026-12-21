"""
Economic Update dalam bentuk PDF, memakai template Victoria Sekuritas.

Template (aset/latar.pdf) tidak diubah: header, logo, footer dan halaman disclaimer diambil apa adanya dari
PDF template (lihat tools/bikin_latar.py). Generator ini hanya mengisi area konten, tanggal di header dan
nomor halaman.

  buat_pdf(paket, keluar)   paket = [{"event": ev, "riwayat": [...], "berikut": "Jum, 08 Jan 2027 20:30 WIB"}, ...]
                            semua event dalam satu paket dirilis pada jam yang sama.

Isi dibentuk sebagai HTML lalu dicetak Chromium (Playwright) ke PDF transparan, kemudian ditumpuk ke latar
template dengan PyMuPDF. Sebelum dan sesudah dicetak, tata letak diperiksa: tidak boleh ada teks atau grafik
yang saling menimpa atau keluar dari area konten. Kalau gagal, PDF tidak dibuat (raise TataLetakError).
"""
import datetime as dt
import html
import io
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
ATAS_P1, ATAS_LANJUT, BAWAH = 176, 114, 32
KIRI, KANAN = 18, 18
GRAFIK_W, GRAFIK_H = 206, 132

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = {"Sen": "Senin", "Sel": "Selasa", "Rab": "Rabu", "Kam": "Kamis", "Jum": "Jumat", "Sab": "Sabtu",
        "Min": "Minggu"}
NEGARA = {"US": "Amerika Serikat", "ID": "Indonesia", "CN": "China", "EU": "Kawasan Euro", "JP": "Jepang",
          "GB": "Inggris", "CA": "Kanada", "DE": "Jerman", "FR": "Prancis", "IT": "Italia"}


class TataLetakError(RuntimeError):
    pass


def _dt(ev):
    return dt.datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(WIB)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _e(s):
    return html.escape(s or "", quote=False)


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


def grafik_svg(ev, riwayat, w=GRAFIK_W, h=GRAFIK_H):
    """Garis merah Victoria (actual), garis putus-putus abu-abu (proyeksi, bila ada). Tanpa bingkai, tanpa fill."""
    seri = [e for e in narasi.per_periode(riwayat) if _num(e.get("actual"))]
    akhir = _dt(ev)
    seri = [e for e in seri if (akhir - _dt(e)).days <= 731]
    if len(seri) < 2:
        return None, False
    xs = [_dt(e).replace(tzinfo=None) for e in seri]
    ys = [e["actual"] for e in seri]
    fx = [_dt(e).replace(tzinfo=None) for e in seri if _num(e.get("forecast"))]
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
    lo, hi = min(ys + fy), max(ys + fy)
    pad = (hi - lo) * 0.18 or abs(hi) * 0.1 or 1
    ax.set_ylim(lo - pad, hi + pad * 1.6)
    if lo < 0 < hi:
        ax.axhline(0, color="#BDBDBD", lw=0.6, zorder=1)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.grid(axis="y", color="#E3E3E3", lw=0.5)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, labelsize=6.3, colors="#555555", pad=2)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(_fmt_sumbu(ev)))
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7]))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _p: (lambda d: f"{BLN[d.month - 1]} {d.year % 100:02d}")(mdates.num2date(v))))
    ax.set_xlim(xs[0] - dt.timedelta(days=8), xs[-1] + dt.timedelta(days=8))
    # label nilai terakhir, di atas titik, rata kanan supaya tidak keluar bingkai
    label = ax.annotate(narasi.nilai(ev, ys[-1]), (xs[-1], ys[-1]), xytext=(4, 0), textcoords="offset points",
                        ha="left", va="center", fontsize=6.8, color=MERAH, fontweight="semibold", zorder=5,
                        annotation_clip=False)
    # area plot menyesuaikan lebar label sumbu
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    lebar_y = max(t.get_window_extent(r).width for t in ax.get_yticklabels() if t.get_text()) / fig.dpi * 72
    tinggi_x = max(t.get_window_extent(r).height for t in ax.get_xticklabels() if t.get_text()) / fig.dpi * 72
    lebar_label = label.get_window_extent(r).width / fig.dpi * 72 + 6
    ax.set_position([(lebar_y + 4) / w, (tinggi_x + 4) / h, 1 - (lebar_y + 6 + lebar_label) / w,
                     1 - (tinggi_x + 6) / h])
    buf = io.StringIO()
    fig.savefig(buf, format="svg", transparent=True)
    plt.close(fig)
    svg = buf.getvalue()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'width="[^"]+" height="[^"]+"', f'width="{w}pt" height="{h}pt"', svg, count=1)
    return svg, ada_proyeksi


# ================================================================ narasi
def _panah(arah):
    if arah > 0:
        return '<svg class="pn" viewBox="0 0 10 10"><path d="M5 1 L9.5 9 L0.5 9 Z"/></svg>'
    if arah < 0:
        return '<svg class="pn" viewBox="0 0 10 10"><path d="M0.5 1 L9.5 1 L5 9 Z"/></svg>'
    return ""


def ringkasan_angka(ev):
    """'Actual 6,25% · Proyeksi 6,00% ▲ +25 bp · Previous 6,00% ▲ +25 bp' (proyeksi hilang bila tidak ada)."""
    prof = narasi.cari_profil(ev)
    a, d = ev["actual"], narasi._desimal(ev)
    out = [f'<span class="seg">Actual <b>{_e(narasi.nilai(ev, a))}</b></span>']
    for key, label in (("forecast", "Proyeksi"), ("previous", "Previous")):
        b = ev.get(key)
        if not _num(b):
            continue
        arah = narasi._arah(a, b, d)
        sel = "" if arah == 0 else f" {_panah(arah)}&#8239;{_e(narasi.selisih(ev, a - b, prof))}"
        out.append(f'<span class="seg">{label} {_e(narasi.nilai(ev, b))}{sel}</span>')
    return ' <span class="tt">·</span> '.join(out)


def _klausa(teks):
    """'Kondisi ini berpotensi ...' -> 'berpotensi ...'; kalimat lain -> huruf awal kecil, tanpa titik."""
    t = teks.strip().rstrip(".")
    t = re.sub(r"^(Kondisi ini|Hal ini)\s+", "", t)
    return t[:1].lower() + t[1:] if not t[:2].isupper() else t


def _inti(klausa):
    """Bagian pertama klausa dampak, sebelum koma/titik koma pertama."""
    return re.split(r"[,;]", klausa, maxsplit=1)[0].strip()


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
        kejut = abs(ev["actual"] - f)
        if len(lalu) >= 5 and kejut > max(lalu):
            out.append("Selisih terhadap proyeksi kali ini menjadi yang terbesar dalam setahun terakhir.")
        elif len(lalu) >= 5 and kejut < statistics.median(lalu):
            out.append("Selisihnya terhadap proyeksi relatif kecil dibanding rilis-rilis sebelumnya.")
    return " ".join(out)


def _skenario(ev, berikut):
    """Paragraf 'yang perlu dicermati': jadwal rilis berikutnya + dua arah kemungkinan."""
    prof = narasi.cari_profil(ev)
    jadwal = _jadwal(berikut)
    awal = f"Rilis berikutnya dijadwalkan pada {jadwal}." if jadwal else ""
    if prof.jenis == "rate":
        bank = prof.bank or ev.get("country")
        ketat, longgar = narasi._RATE_KETAT.get(bank), narasi._RATE_LONGGAR.get(bank)
        if not (ketat and longgar):
            return awal
        siapa = narasi._BANK.get(bank, "bank sentral")
        k = _inti(_klausa(narasi._ringkas(ketat.replace("{s}", "").strip())))
        lg = _inti(_klausa(narasi._ringkas(longgar.replace("{s}", "").strip())))
        return (f"{awal} Pasar diperkirakan mencermati panduan {siapa} soal arah suku bunga. Bila sinyalnya "
                f"cenderung mengetatkan, langkah tersebut {k}; sebaliknya bila mengarah ke pelonggaran, "
                f"langkah tersebut {lg}.").strip()
    naik, turun = prof.naik, prof.turun
    if not (naik and turun):
        return awal
    vs = "dari perkiraan"
    kn = _inti(_klausa(narasi._dampak(naik, ev, vs)))
    kt = _inti(_klausa(narasi._dampak(turun, ev, vs)))
    return (f"{awal} Bila angka berikutnya lebih tinggi dari perkiraan, {kn}; sebaliknya bila lebih "
            f"rendah, {kt}.").strip()


def poin_pdf(ev, riwayat, berikut):
    """[(judul_html, paragraf), ...] untuk satu indikator. Poin pertama selalu ringkasan angka."""
    r = narasi.susun(ev, riwayat)
    b = r.get("bagian") or {}
    poin = [(ringkasan_angka(ev), " ".join(x for x in (b.get("fakta"), b.get("tren"), _konteks(ev, riwayat)) if x))]
    dampak = " ".join(x for x in (b.get("kenapa"), b.get("dampak")) if x)
    if dampak:
        poin.append(("Dampak ke Kebijakan dan Pasar", dampak))
    if b.get("rotasi"):
        poin.append(("Potensi Rotasi Aset", b["rotasi"]))
    if b.get("indonesia"):
        t = re.sub(r"^Bagi Indonesia,\s*", "", b["indonesia"])
        poin.append(("Implikasi bagi Indonesia", t[:1].upper() + t[1:]))
    sk = _skenario(ev, berikut)
    if sk:
        poin.append(("Yang Perlu Dicermati", sk))
    return poin, r.get("kabar", "neutral")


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
body{{width:{W - KIRI - KANAN}pt;font-family:'Selawik';font-weight:300;font-size:8.4pt;line-height:1.42;color:#1f1f1f}}
.blok{{break-inside:avoid;margin:0 0 15pt 0}}
.blok.pecah{{break-inside:auto}}
.kepala{{display:flex;align-items:baseline;justify-content:space-between;gap:10pt;
  border-bottom:0.5pt solid {GARIS_JUDUL};padding-bottom:2pt;margin-bottom:7pt;break-after:avoid}}
h2{{margin:0;font-weight:300;font-size:14pt;line-height:1.15;color:{MERAH};letter-spacing:0.1pt;
  text-transform:uppercase}}
.sub{{font-size:7.6pt;color:#6b6b6b;white-space:nowrap}}
.baris{{display:flex;gap:13pt;align-items:flex-start}}
.narasi{{flex:1;min-width:0}}
.lanjut{{margin-top:2pt}}
.grafik{{flex:0 0 {GRAFIK_W}pt;width:{GRAFIK_W}pt}}
.grafik svg.chart{{display:block;width:{GRAFIK_W}pt;height:{GRAFIK_H}pt}}
.ket{{font-size:6.6pt;color:#6b6b6b;margin-top:3pt;line-height:1.3}}
.leg{{display:inline-flex;align-items:center;gap:3pt;margin-right:8pt}}
.leg i{{display:inline-block;width:12pt;height:0;border-top:1.4pt solid {MERAH}}}
.leg i.p{{border-top:1pt dashed {ABU}}}
.poin{{break-inside:avoid;margin:0 0 5pt 0}}
.poin h3{{padding-left:12pt;text-indent:-12pt;margin:0 0 1pt 0;font-size:8.4pt;font-weight:600;color:#111;line-height:1.35}}
.poin h3 b{{font-weight:700}}
.poin p{{margin:0;padding-left:12pt;text-align:justify;hyphens:none}}
svg.bk{{width:7pt;height:7pt;margin-right:5pt;vertical-align:-0.5pt}}
svg.pn{{width:5.4pt;height:5.4pt;fill:#111;vertical-align:0.2pt}}
.tt{{color:#9a9a9a;padding:0 2pt}}
.seg{{white-space:nowrap}}
"""


BANK_SINGKAT = {"US": "Fed", "ID": "BI", "JP": "BoJ", "EU": "ECB", "GB": "BoE", "CA": "BoC", "CN": "PBoC"}


def judul(ev):
    t = ev.get("title") or ""
    if narasi.cari_profil(ev).jenis == "rate" and t.lower() in ("interest rate", "interest rate decision"):
        return f"{BANK_SINGKAT.get(ev.get('country'), '')} Interest Rate Decision".strip()
    return t


def _blok(item):
    ev = item["event"]
    svg, ada_proyeksi = grafik_svg(ev, item["riwayat"])
    poin, _kabar = poin_pdf(ev, item["riwayat"], item.get("berikut"))
    sumber = narasi.sumber_singkat(ev)
    sumber = f"Sumber: {sumber}, TradingView" if sumber else "Sumber: TradingView"
    leg = ""
    if ada_proyeksi:
        leg = '<span class="leg"><i></i>Actual</span><span class="leg"><i class="p"></i>Proyeksi</span><br>'
    grafik = ""
    if svg:
        grafik = (f'<div class="grafik">{svg.replace("<svg ", "<svg class=\"chart\" ", 1)}'
                  f'<div class="ket">{leg}{_e(sumber)}</div></div>')
    sub = " · ".join(x for x in (NEGARA.get(ev.get("country"), ev.get("country")), narasi.periode(ev)) if x)
    isi = "".join(f'<div class="poin"><h3>{BELAH_KETUPAT}{j}</h3><p>{_e(t)}</p></div>' for j, t in poin)
    return (f'<section class="blok"><div class="kepala"><h2>{_e(judul(ev))}</h2>'
            f'<span class="sub">{_e(sub)}</span></div><div class="baris">{grafik}<div class="narasi">{isi}</div>'
            f'</div><div class="lanjut"></div></section>')


# Dijalankan di Chromium sebelum mencetak: blok yang lebih tinggi dari satu halaman boleh dipecah per poin,
# lalu semua kotak teks dan grafik diperiksa supaya tidak saling menimpa dan tidak keluar dari kolom.
_JS_CEK = f"""
() => {{
  const pt = 96/72, tinggiHal = ({H} - {ATAS_LANJUT} - {BAWAH}) * pt, lebar = ({W} - {KIRI} - {KANAN}) * pt;
  // poin yang tidak muat di samping grafik dipindah utuh ke bawah (tidak dipotong di tengah paragraf)
  document.querySelectorAll('.blok').forEach(b => {{
    const g = b.querySelector('.grafik'), n = b.querySelector('.narasi'), l = b.querySelector('.lanjut');
    if (!g) {{ while (n.firstChild) l.appendChild(n.firstChild); n.parentElement.remove(); return; }}
    const batas = g.getBoundingClientRect().height + 10 * pt;
    while (n.children.length > 1 && n.getBoundingClientRect().height > batas) l.prepend(n.lastElementChild);
  }});
  document.querySelectorAll('.blok').forEach(b => {{ if (b.getBoundingClientRect().height > tinggiHal) b.classList.add('pecah'); }});
  const kotak = [];
  document.querySelectorAll('.blok').forEach((b, bi) => {{
    const w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
    let n; while ((n = w.nextNode())) {{
      if (!n.textContent.trim() || n.parentElement.closest('svg')) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      for (const k of r.getClientRects()) if (k.width > 0.5 && k.height > 0.5) kotak.push({{bi, jenis:'teks', k}});
    }}
    b.querySelectorAll('svg.chart').forEach(s => kotak.push({{bi, jenis:'grafik', k:s.getBoundingClientRect()}}));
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


def html_laporan(paket):
    return (f'<!doctype html><html lang="id"><head><meta charset="utf-8"><style>{_css()}</style></head>'
            f'<body>{"".join(_blok(it) for it in paket)}</body></html>')


# ================================================================ PDF
def _cetak(html_doc):
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "isi.html"
        f.write_text(html_doc, encoding="utf-8")
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception:
                browser = p.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": int(W * 96 / 72), "height": 1200})
            page.emulate_media(media="print")
            page.goto(f.as_uri())
            page.evaluate("document.fonts.ready")
            masalah = page.evaluate(_JS_CEK)
            if masalah:
                browser.close()
                raise TataLetakError("; ".join(masalah))
            pdf = page.pdf(print_background=False, prefer_css_page_size=True)
            browser.close()
    return pdf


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
                raise TataLetakError(f"grafik keluar area konten di halaman {i + 1}: {tuple(r)}")


def buat_pdf(paket, keluar):
    """paket: daftar item satu jam rilis (lihat docstring modul). Menulis PDF ke `keluar`, mengembalikan path."""
    if not paket:
        raise ValueError("paket kosong")
    isi = pymupdf.open(stream=_cetak(html_laporan(paket)), filetype="pdf")
    _periksa_pdf(isi)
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
    # tanggal rilis di header halaman pertama, gaya huruf berjarak seperti template
    t = _dt(paket[0]["event"])
    _teks_spasi(out[0], f"{t.day} {BULAN[t.month - 1]} {t.year}", 526.6, 151.6, 10.6, 3.15, light)
    for i in range(1, len(out)):
        _teks_spasi(out[i], str(i + 1), 522.4, 774.6, 8, 0, light)
    meta = out.metadata
    meta.update({"title": f"Economic Update {t:%d-%m-%Y %H.%M} WIB",
                 "author": "Research Division, PT Victoria Sekuritas Indonesia"})
    out.set_metadata(meta)
    out.subset_fonts()
    out.save(str(keluar), garbage=4, deflate=True)
    return Path(keluar)


def nama_file(paket):
    t = _dt(paket[0]["event"])
    return f"Economic Update {t:%Y-%m-%d %H%M} WIB.pdf"
