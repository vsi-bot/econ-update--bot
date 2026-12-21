"""Sementara: cetak data rekap minggu lalu (event + riwayat) ke log. Tidak mengirim apa pun."""
import base64, datetime as dt, gzip, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calendar_bot as cb  # noqa: E402
now = dt.datetime.now(dt.timezone.utc)
senin, minggu = cb._minggu_lalu(now)
events = cb.fetch_events(now, back_days=(now.astimezone(cb.WIB).date() - senin).days + 1, fwd_days=40)
evs = [e for e in events if e.get("actual") is not None and cb.layak_kirim(e)
       and senin <= cb.parse_dt(e["date"]).astimezone(cb.WIB).date() <= minggu]
paket = [{"event": e, "riwayat": cb.series_history(e, now), "berikut": cb.next_release(e, events, now)}
         for e in sorted(evs, key=lambda e: e["date"])]
raw = base64.b64encode(gzip.compress(json.dumps({"paket": {"rekap": paket}}, default=str).encode())).decode()
for i in range(0, len(raw), 4000):
    print(f"B64|{i // 4000:05d}|{raw[i:i + 4000]}")
