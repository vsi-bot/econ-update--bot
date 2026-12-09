#!/usr/bin/env python3
"""
Pratinjau narasi ke data asli (tidak mengirim apa pun ke Discord atau Sheets).

Mengambil kalender TradingView ±400 hari, lalu untuk setiap seri yang lolos MIN_ALERT:
  - menyusun narasi untuk SEMUA rilisnya (memastikan tidak ada yang error),
  - mencetak narasi rilis terakhirnya supaya bisa dibaca manusia,
  - merangkum profil yang dipakai, seri yang jatuh ke profil umum, dan warna (kabar).

Jalankan: python tools/pratinjau_narasi.py
"""
import collections
import datetime as dt
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calendar_bot as cb  # noqa: E402
import narasi  # noqa: E402


def daftar_judul(negara, now, days):
    """Semua judul rilis negara tertentu (semua level) beserta importance TradingView dan levelnya."""
    cb.COUNTRIES = negara
    seen, cnt, info = set(), collections.Counter(), {}
    for start in range(days, 0, -20):
        try:
            evs = cb.fetch_events(now - dt.timedelta(days=start - 20), back_days=20, fwd_days=0)
        except Exception as ex:
            print(f"Potongan {start} gagal: {ex}")
            continue
        for e in evs:
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            k = (e.get("country"), e.get("title"))
            cnt[k] += 1
            info[k] = (e.get("importance"), cb.classify(e)[0], e.get("source") or "")
    for k in sorted(cnt, key=lambda k: (k[0], -(info[k][0] if info[k][0] is not None else -9), k[1])):
        imp, lv, src = info[k]
        print(f"JUDUL|{k[0]}|{k[1]}|imp={imp}|{lv}|{cnt[k]}|{src}")
    return 0


def main():
    now = dt.datetime.now(dt.timezone.utc)
    if os.getenv("JUDUL"):
        return daftar_judul(os.getenv("JUDUL"), now, int(os.getenv("PRATINJAU_HARI", "400")))
    days = int(os.getenv("PRATINJAU_HARI", "400"))
    events, seen = [], set()
    for start in range(days, 0, -20):   # potongan 20 hari: kalender TradingView dipotong 2000 event
        try:
            for e in cb.fetch_events(now - dt.timedelta(days=start - 20), back_days=20, fwd_days=0):
                if e["id"] not in seen:
                    seen.add(e["id"])
                    events.append(e)
        except Exception as ex:
            print(f"Potongan {start} hari lalu gagal: {ex}")
    min_rank = cb.LEVEL_RANK.get(cb.MIN_ALERT, 1)
    series = collections.defaultdict(list)
    for e in events:
        if e.get("actual") is None or cb.parse_dt(e["date"]) > now:
            continue
        if cb.LEVEL_RANK[cb.classify(e)[0]] < min_rank:
            continue
        series[cb.series_key(e)].append(e)
    print(f"Event diambil: {len(events)} · seri lolos {cb.MIN_ALERT}: {len(series)}\n")

    errors, total = [], 0
    profil_count = collections.Counter()
    umum, kabar_count = [], collections.Counter()
    terakhir = []
    for key, evs in sorted(series.items(), key=lambda kv: (kv[1][0].get("country"), kv[1][0].get("title"))):
        evs.sort(key=lambda e: e["date"])
        for i, ev in enumerate(evs):
            total += 1
            try:
                r = narasi.susun(ev, evs[: i + 1])
            except Exception:
                errors.append((ev.get("country"), ev.get("title"), ev.get("date"), traceback.format_exc()))
                continue
            if i == len(evs) - 1:
                profil_count[r["profil"]] += 1
                kabar_count[r["kabar"]] += 1
                if r["profil"].startswith("umum"):
                    umum.append(f"{ev.get('country')} {ev.get('title')} -> {r['profil']}")
                terakhir.append((ev, r))

    for ev, r in terakhir:
        print(f"=== {ev.get('country')} · {ev.get('title')} · {ev.get('date')[:10]} · "
              f"profil={r['profil']} · kabar={r['kabar']}")
        print(f"    {r['banding']}")
        print(f"    {r['teks']}\n")

    print("=" * 100)
    print("DAFTAR SERI (negara|judul|level|alasan|jumlah rilis|rilis terakhir|importance TV)")
    for key, evs in sorted(series.items(), key=lambda kv: (kv[1][0].get("country"), kv[1][0].get("title"))):
        ev = evs[-1]
        lv, why = cb.classify(ev)
        print(f"SERI|{ev.get('country')}|{ev.get('title')}|{lv}|{why}|{len(evs)}|{ev['date'][:10]}|"
              f"{ev.get('importance')}")
    print("=" * 100)
    print(f"Rilis diuji: {total} · error: {len(errors)}")
    print(f"Warna rilis terakhir per seri: {dict(kabar_count)}")
    print(f"Profil dipakai: {dict(profil_count.most_common())}")
    print(f"Seri yang memakai profil umum ({len(umum)}):")
    for u in umum:
        print(f"  - {u}")
    for c, t, d, tb in errors[:10]:
        print(f"\nERROR {c} {t} {d}\n{tb}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
