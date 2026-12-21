"""Ambil data asli untuk contoh PDF: rilis + riwayat 2 tahun + jadwal berikutnya. Tidak mengirim apa pun."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calendar_bot as cb  # noqa: E402

now = dt.datetime.now(dt.timezone.utc)
evs = cb.fetch_events(now, back_days=40, fwd_days=60)
min_rank = cb.LEVEL_RANK.get("SEDANG", 1)


def kirim(e):
    return cb.LEVEL_RANK[cb.classify(e)[0]] >= min_rank and not cb.beku(e)


def terakhir(country, title):
    c = [e for e in evs if e.get("country") == country and e.get("title") == title and e.get("actual") is not None]
    return max(c, key=lambda e: e["date"]) if c else None


paket = {}
for nama, (c, t) in {"bi_rate": ("ID", "Interest Rate Decision"), "nfp": ("US", "Non Farm Payrolls"),
                     "cpi": ("US", "Inflation Rate YoY"), "boj": ("JP", "Interest Rate"),
                     "cadev": ("ID", "Foreign Exchange Reserves")}.items():
    ev = terakhir(c, t)
    if not ev:
        print("tidak ketemu", nama)
        continue
    grup = [e for e in evs if e["date"] == ev["date"] and e.get("country") == ev.get("country") and e.get("actual") is not None and kirim(e)]
    out = []
    for e in grup:
        hist = cb.series_history(e, now, days=800)
        out.append({"event": e, "level": cb.classify(e)[0], "riwayat": hist,
                    "berikut": cb.next_release(e, evs, now)})
        print(nama, e["country"], e["title"], e["date"], "riwayat", len(hist))
    paket[nama] = out
os.makedirs("out", exist_ok=True)
json.dump({"dibuat": now.isoformat(), "paket": paket}, open("out/contoh.json", "w"), default=str, ensure_ascii=False)

# Cetak ke log (artifact tidak bisa diunduh dari lingkungan uji)
import base64, gzip  # noqa: E402
raw = base64.b64encode(gzip.compress(open("out/contoh.json", "rb").read())).decode()
for i in range(0, len(raw), 4000):
    print(f"B64|{i // 4000:05d}|{raw[i:i + 4000]}")
