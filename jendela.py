#!/usr/bin/env python3
"""
Perencana jendela pantau untuk calendar bot
-------------------------------------------
Bot tidak lagi jalan pada jam tetap. Bot hanya jalan di "jendela pantau" di sekitar
rilis berdampak SEDANG/TINGGI (mengikuti MIN_ALERT):

    jendela = [jadwal rilis - 30 menit, jadwal rilis + 2 jam]

- Jendela yang jaraknya <= 60 menit digabung, supaya bot tidak berhenti lalu nyala lagi.
- Rilis data yang sudah lewat jadwal tapi angka actual-nya belum muncul membuat jendela
  diperpanjang (maks. 4 jam setelah jadwal). Pidato/acara tanpa angka tidak diperpanjang,
  karena memang tidak pernah punya actual.
- Ada jendela tetap tiap hari 06:55-07:15 WIB untuk kalender harian sekaligus menyegarkan rencana
  (juga rekap mingguan Senin dan bulanan tanggal 1), dan 19:55-20:20 WIB untuk PDF harian 20:00.
- Kalau TradingView gagal diambil dan rencana lama sudah habis, dipakai jendela cadangan
  jam tetap (pagi Asia, sore Eropa s/d malam AS, dini hari FOMC) supaya bot tidak buta.

Rencana ditulis ke data/windows.json. File ini dibaca oleh:
  - workflow calendar.yml (memutuskan lanjut / tunggu / selesai), dan
  - Apps Script "Pemicu Econ Bot" (membangunkan bot saat jendela dimulai).

Perintah:
  python jendela.py rencana     susun ulang data/windows.json dari kalender TradingView
  python jendela.py cek         cetak AKTIF / TUNGGU <detik> / SELESAI untuk saat ini
  python jendela.py peringatan  kirim peringatan Discord kalau bot menyala telat dari awal jendela
  python jendela.py lihat       tampilkan rencana dalam jam WIB (untuk dibaca manusia)
"""
import datetime as dt
import json
import logging
import os
import sys

import requests

import calendar_bot as cb

PLAN_FILE = cb.DATA / "windows.json"
STATE_FILE = cb.DATA / "windows_state.json"

SEBELUM = dt.timedelta(minutes=int(os.getenv("JENDELA_SEBELUM_MENIT", "30")))
SESUDAH = dt.timedelta(minutes=int(os.getenv("JENDELA_SESUDAH_MENIT", "120")))
PERPANJANG_MAKS = dt.timedelta(minutes=int(os.getenv("JENDELA_PERPANJANG_MAKS_MENIT", "240")))
PERPANJANG_LANGKAH = dt.timedelta(minutes=30)   # tiap rencana ulang, jendela rilis telat maju 30 menit
GABUNG = dt.timedelta(minutes=int(os.getenv("JENDELA_GABUNG_MENIT", "60")))
HARI_DEPAN = int(os.getenv("JENDELA_HARI_DEPAN", "7"))
TELAT = dt.timedelta(minutes=int(os.getenv("JENDELA_TELAT_MENIT", "20")))
PREVIEW_MULAI = (6, 55)    # jam WIB
PREVIEW_SELESAI = (7, 15)
HARIAN_MULAI = (19, 55)    # PDF Economic Update harian pukul 20:00 WIB
HARIAN_SELESAI = (20, 20)

# Jendela cadangan (jam WIB, hari kerja) kalau kalender tidak bisa diambil sama sekali.
CADANGAN = [((6, 20), (13, 0)), ((15, 30), (24, 0))]
CADANGAN_FOMC = ((1, 30), (4, 0))   # dini hari setelah hari kerja

log = logging.getLogger("jendela")


# ---------------------------------------------------------------- utilitas
def _iso(d):
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wib(d):
    return cb.fmt_wib(d)


def _at_wib(day, hm):
    """Tanggal WIB + (jam, menit) -> datetime UTC. (24, 0) = tengah malam hari berikutnya."""
    h, m = hm
    base = dt.datetime(day.year, day.month, day.day, tzinfo=cb.WIB)
    return (base + dt.timedelta(hours=h, minutes=m)).astimezone(dt.timezone.utc)


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path, obj):
    cb.DATA.mkdir(exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- penyusunan jendela
def _event_interval(ev, now):
    t = cb.parse_dt(ev["date"])
    start, end = t - SEBELUM, t + SESUDAH
    punya_angka = ev.get("forecast") is not None or ev.get("previous") is not None
    if ev.get("actual") is None and punya_angka and t <= now < t + PERPANJANG_MAKS:
        end = min(t + PERPANJANG_MAKS, max(end, now + PERPANJANG_LANGKAH))
    return start, end


def _label(ev):
    t = cb.parse_dt(ev["date"]).astimezone(cb.WIB)
    return f"{ev.get('country')} {ev.get('title')} {t:%a %H:%M} WIB"


def _merge(intervals):
    out = []
    for start, end, labels in sorted(intervals, key=lambda x: x[0]):
        if out and start - out[-1][1] <= GABUNG:
            out[-1][1] = max(out[-1][1], end)
            out[-1][2].extend(labels)
        else:
            out.append([start, end, list(labels)])
    return out


def build_windows(events, now):
    """events TradingView -> daftar jendela gabungan yang belum berakhir."""
    min_rank = cb.LEVEL_RANK.get(cb.MIN_ALERT, 1)
    intervals = []
    for ev in events:
        try:
            if cb.LEVEL_RANK[cb.classify(ev)[0]] < min_rank or cb.beku(ev):
                continue
            start, end = _event_interval(ev, now)
        except (KeyError, ValueError, TypeError):
            continue
        intervals.append((start, end, [_label(ev)]))
    today = now.astimezone(cb.WIB).date()
    for i in range(-1, HARI_DEPAN + 1):
        day = today + dt.timedelta(days=i)
        intervals.append((_at_wib(day, PREVIEW_MULAI), _at_wib(day, PREVIEW_SELESAI), ["kalender harian 07:00 WIB"]))
        intervals.append((_at_wib(day, HARIAN_MULAI), _at_wib(day, HARIAN_SELESAI), ["PDF harian 20:00 WIB"]))
    return [w for w in _merge(intervals) if w[1] > now]


def fallback_windows(now):
    today = now.astimezone(cb.WIB).date()
    intervals = []
    for i in range(0, 3):
        day = today + dt.timedelta(days=i)
        if day.weekday() >= 5:
            continue
        for a, b in CADANGAN:
            intervals.append((_at_wib(day, a), _at_wib(day, b), ["cadangan jam tetap"]))
        nxt = day + dt.timedelta(days=1)
        intervals.append((_at_wib(nxt, CADANGAN_FOMC[0]), _at_wib(nxt, CADANGAN_FOMC[1]), ["cadangan FOMC"]))
    return [w for w in _merge(intervals) if w[1] > now]


def _to_json(windows):
    out = []
    for start, end, labels in windows:
        uniq = list(dict.fromkeys(labels))
        out.append({
            "start": _iso(start), "end": _iso(end),
            "start_wib": _wib(start), "end_wib": _wib(end),
            "events": uniq[:15] + ([f"... dan {len(uniq) - 15} lagi"] if len(uniq) > 15 else []),
        })
    return out


def _params():
    return {
        "sebelum_menit": int(SEBELUM.total_seconds() // 60),
        "sesudah_menit": int(SESUDAH.total_seconds() // 60),
        "perpanjang_maks_menit": int(PERPANJANG_MAKS.total_seconds() // 60),
        "gabung_menit": int(GABUNG.total_seconds() // 60),
        "min_alert": cb.MIN_ALERT,
    }


def rencana(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        events = cb.fetch_events(now, back_days=1, fwd_days=HARI_DEPAN)
        windows, source = build_windows(events, now), "tradingview"
        log.info("Kalender: %d event, %d jendela", len(events), len(windows))
    except Exception as e:   # TradingView gagal: pakai rencana lama kalau masih berlaku
        log.warning("Kalender gagal diambil: %s", e)
        old = _load(PLAN_FILE, {})
        if any(cb.parse_dt(w["end"]) > now for w in old.get("windows", [])):
            log.warning("Rencana lama masih berlaku, tidak diubah")
            return old
        windows, source = fallback_windows(now), "cadangan"
    plan = {"generated_at": _iso(now), "source": source, "params": _params(), "windows": _to_json(windows)}
    _save(PLAN_FILE, plan)
    return plan


# ---------------------------------------------------------------- keputusan
def keputusan(plan, now):
    """Return ('AKTIF', jendela) / ('TUNGGU', detik) / ('SELESAI', None)."""
    nxt = None
    for w in plan.get("windows", []):
        s, e = cb.parse_dt(w["start"]), cb.parse_dt(w["end"])
        if s <= now < e:
            return "AKTIF", w
        if s > now and (nxt is None or s < nxt):
            nxt = s
    if nxt is not None and nxt - now <= GABUNG:
        return "TUNGGU", int((nxt - now).total_seconds())
    return "SELESAI", None


def cek(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    plan = _load(PLAN_FILE, None)
    if not plan:
        return "AKTIF"    # belum ada rencana: lebih aman tetap memantau
    kind, val = keputusan(plan, now)
    return f"TUNGGU {val}" if kind == "TUNGGU" else kind


def peringatan(now=None):
    """Sekali per jendela: catat kapan bot pertama menyala, kirim peringatan kalau telat."""
    now = now or dt.datetime.now(dt.timezone.utc)
    plan = _load(PLAN_FILE, {})
    kind, w = keputusan(plan, now)
    first_time = not STATE_FILE.exists()
    st = _load(STATE_FILE, {"woken": {}})
    if kind != "AKTIF":
        return
    wid = w["start"]
    if wid in st["woken"]:
        return
    telat = now - cb.parse_dt(w["start"])
    st["woken"][wid] = _iso(now)
    st["woken"] = dict(sorted(st["woken"].items())[-200:])
    _save(STATE_FILE, st)
    if first_time or telat <= TELAT:
        return
    menit = int(telat.total_seconds() // 60)
    text = (f"⚠️ Bot pemantau menyala **{menit} menit** setelah jendela dimulai "
            f"({w['start_wib']}). Rilis di awal jendela mungkin terkirim terlambat. "
            "Cek Apps Script 'Pemicu Econ Bot' (pemicu aktif? token masih berlaku?).")
    log.warning(text)
    if cb.DRY_RUN or not cb.WEBHOOK:
        print("[PERINGATAN]", text)
        return
    try:
        requests.post(cb.WEBHOOK, json={"username": "Macro Calendar Bot", "content": text}, timeout=30)
    except requests.RequestException as e:
        log.warning("Peringatan Discord gagal: %s", e)


def lihat():
    plan = _load(PLAN_FILE, {})
    print(f"Disusun: {plan.get('generated_at')} · sumber: {plan.get('source')}")
    for w in plan.get("windows", []):
        print(f"- {w['start_wib']}  ->  {w['end_wib']}")
        for e in w["events"][:6]:
            print(f"    · {e}")


def main(argv):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cmd = argv[1] if len(argv) > 1 else "lihat"
    if cmd == "rencana":
        rencana()
    elif cmd == "cek":
        print(cek())
    elif cmd == "peringatan":
        peringatan()
    elif cmd == "lihat":
        lihat()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
