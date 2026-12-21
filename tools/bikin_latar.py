"""Sekali jalan: dari PDF template, buat 3 latar halaman.
0 = halaman pertama (header besar, tanggal dikosongkan), 1 = halaman lanjutan, 2 = disclaimer.
Header, logo, footer dan teks disclaimer tidak diubah; yang dihapus hanya isi contoh, tanggal dan nomor halaman."""
import sys
import pymupdf as fitz

src = fitz.open(sys.argv[1])
out = fitz.open()
R = fitz


def redact(p, rect, teks=True, grafis=False):
    p.add_redact_annot(fitz.Rect(*rect), fill=False)
    p.apply_redactions(images=R.PDF_REDACT_IMAGE_REMOVE if grafis else R.PDF_REDACT_IMAGE_NONE,
                       graphics=R.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if grafis else R.PDF_REDACT_LINE_ART_NONE,
                       text=R.PDF_REDACT_TEXT_REMOVE if teks else R.PDF_REDACT_TEXT_NONE)


out.insert_pdf(src, from_page=0, to_page=0)
redact(out[0], (0, 168, 540, 761), grafis=True)        # contoh isi
redact(out[0], (395, 140, 532, 157))                    # tanggal
out.insert_pdf(src, from_page=1, to_page=1)
for a in list(out[1].links()):
    out[1].delete_link(a)
redact(out[1], (0, 110, 540, 760), grafis=True)        # teks disclaimer -> halaman lanjutan kosong
redact(out[1], (500, 765, 540, 779))                    # nomor halaman
out.insert_pdf(src, from_page=1, to_page=1)
redact(out[2], (500, 765, 540, 779))                    # nomor halaman saja
out.save(sys.argv[2], garbage=4, deflate=True)
