import json
import logging
from datetime import timedelta

from config import Config
from services.storage import hamming_hex
from util import BULAN, dumps, norm_text, now, rupiah

log = logging.getLogger("pvs.rules")

LEVELS = {"ok": 0, "info": 1, "warn": 2, "block": 3}

BASE = (
    "FROM receipts r JOIN claims c ON c.id=r.claim_id JOIN users u ON u.id=c.user_id "
    "WHERE r.deleted=0 AND r.id<>%s AND r.kasir_status<>'rejected' AND c.status<>'ditolak' "
    "AND (c.status<>'draft' OR c.id=%s) "
)
PICK = "SELECT r.id, r.claim_id, r.amount, c.claim_no, c.submitted_at, c.status AS claim_status, c.user_id, u.name "


def _hm(dt):
    return f"{dt.hour:02d}.{dt.minute:02d}" if dt else "-"


def _label(row):
    when = row.get("submitted_at")
    return f"klaim {when.day} {BULAN[when.month - 1]} {when.year}" if when else "klaim lain"


def _where(row, r):
    if row["claim_id"] == r["claim_id"]:
        return "di klaim ini"
    who = "" if row["user_id"] == r["user_id"] else f" milik {row['name']}"
    return f"di {_label(row)}{who}"


def _ocr(r):
    if not r.get("ocr_json"):
        return {}
    try:
        return json.loads(r["ocr_json"])
    except ValueError:
        return {}


def _duplicates(d, r, add):
    args = (r["id"], r["claim_id"])
    row = d.one(PICK + BASE + "AND r.sha256=%s LIMIT 1", args + (r["sha256"],))
    if row:
        add("dup_file", "block", f"Foto ini sudah diunggah {_where(row, r)}.")
        return
    since = now() - timedelta(days=Config.DUP_WINDOW_DAYS)
    cands = d.all(
        PICK + ", r.phash, BIT_COUNT(r.dhash ^ %s) AS dist " + BASE + "AND r.created_at >= %s HAVING dist <= 14 ORDER BY dist LIMIT 25",
        (r["dhash"],) + args + (since,),
    )
    best, best_d = None, 999
    for c in cands:
        dist = hamming_hex(r["phash"], c["phash"])
        if dist < best_d:
            best, best_d = c, dist
    if best and best_d <= 36:
        same_amount = r["amount"] is not None and best["amount"] is not None and abs(float(best["amount"]) - float(r["amount"])) < 1
        level = "block" if best_d <= 12 or (same_amount and best_d <= 28) else "warn"
        add("dup_image", level, f"Foto sangat mirip dengan struk {_where(best, r)}.")

    if r["receipt_no_norm"] and len(r["receipt_no_norm"]) >= 4:
        row = d.one(
            PICK + BASE + "AND r.receipt_no_norm=%s AND (r.merchant_norm=%s OR r.amount=%s OR DATE(r.trx_datetime)=DATE(%s)) LIMIT 1",
            args + (r["receipt_no_norm"], r["merchant_norm"] or "-", r["amount"], r["trx_datetime"]),
        )
        if row:
            add("dup_no", "block", f"No. struk {r['receipt_no']} sudah diklaim {_where(row, r)}.")

    if r["trx_code"] and len(r["trx_code"]) >= 6:
        row = d.one(PICK + BASE + "AND r.trx_code=%s LIMIT 1", args + (r["trx_code"],))
        if row:
            add("dup_code", "block", f"Kode transaksi {r['trx_code']} sudah diklaim {_where(row, r)}.")

    rej = d.one(
        "SELECT c.claim_no, c.submitted_at, r.kasir_note FROM receipts r JOIN claims c ON c.id=r.claim_id WHERE r.deleted=0 AND r.id<>%s AND r.kasir_status='rejected' "
        "AND (r.sha256=%s OR (r.receipt_no_norm IS NOT NULL AND r.receipt_no_norm=%s AND r.merchant_norm<=>%s) "
        "OR (r.trx_datetime=%s AND r.amount=%s AND r.merchant_norm<=>%s)) ORDER BY r.kasir_at DESC LIMIT 1",
        (r["id"], r["sha256"], r["receipt_no_norm"], r["merchant_norm"], r["trx_datetime"], r["amount"], r["merchant_norm"]),
    )
    if rej:
        add("was_rejected", "warn", f"Struk ini pernah ditolak kasir di {_label(rej)}" + (f": {rej['kasir_note']}" if rej["kasir_note"] else "."))

    dt, amt = r["trx_datetime"], r["amount"]
    if dt and amt is not None and float(amt) > 0:
        if dt.hour or dt.minute:
            start = dt.replace(second=0)
            row = d.one(
                PICK + ", r.merchant_norm AS mn " + BASE + "AND r.trx_datetime BETWEEN %s AND %s AND r.amount=%s LIMIT 1",
                args + (start, start + timedelta(seconds=59), amt),
            )
            if row:
                if r["merchant_norm"] and row["mn"] == r["merchant_norm"]:
                    add("dup_trx", "block", f"Transaksi {rupiah(amt)} jam {_hm(dt)} sudah diklaim {_where(row, r)}.")
                else:
                    add("dup_trx_like", "warn", f"Ada struk lain dengan nominal & jam sama {_where(row, r)}.")
        elif r["merchant_norm"]:
            row = d.one(
                PICK + BASE + "AND DATE(r.trx_datetime)=%s AND r.amount=%s AND r.merchant_norm=%s LIMIT 1",
                args + (dt.date(), amt, r["merchant_norm"]),
            )
            if row:
                add("dup_trx_like", "warn", f"Merchant, tanggal & nominal sama dengan struk {_where(row, r)}.")


def _etoll(d, r, ocr, add):
    rows = d.all(
        "SELECT * FROM etoll_rows WHERE receipt_id=%s ORDER BY trx_datetime IS NULL, trx_datetime, id", (r["id"],)
    )
    if not rows:
        add("etoll_rows", "info", "Rincian gerbang tol tidak terbaca, cek foto manual.")
        return

    dup = d.one(
        "SELECT e2.gate, e2.trx_datetime, c.claim_no, c.submitted_at, c.id AS claim_id, c.user_id, u.name "
        "FROM etoll_rows e1 JOIN etoll_rows e2 ON e2.trx_datetime=e1.trx_datetime AND e2.gate_norm=e1.gate_norm AND e2.receipt_id<>e1.receipt_id "
        "JOIN receipts r2 ON r2.id=e2.receipt_id JOIN claims c ON c.id=r2.claim_id JOIN users u ON u.id=c.user_id "
        "WHERE e1.receipt_id=%s AND e1.trx_datetime IS NOT NULL AND r2.deleted=0 AND r2.kasir_status<>'rejected' "
        "AND c.status<>'ditolak' AND (c.status<>'draft' OR c.id=%s) "
        "AND (e1.card_no IS NULL OR e2.card_no IS NULL OR e1.card_no='' OR e2.card_no='' OR e1.card_no=e2.card_no) LIMIT 1",
        (r["id"], r["claim_id"]),
    )
    if dup:
        add("dup_etoll", "block", f"Transaksi tol {dup['gate']} {_hm(dup['trx_datetime'])} sudah diklaim {_where(dup, r)}.")

    seg = {}
    for s in (ocr.get("etoll") or {}).get("segments") or []:
        if s.get("min_minutes"):
            seg[(norm_text(s.get("from_gate")), norm_text(s.get("to_gate")))] = float(s["min_minutes"])
            seg.setdefault((norm_text(s.get("to_gate")), norm_text(s.get("from_gate"))), float(s["min_minutes"]))

    trips = [x for x in rows if x["kind"] != "topup" and x["trx_datetime"]]
    balance_flagged = False
    for a, b in zip(trips, trips[1:]):
        mins = (b["trx_datetime"] - a["trx_datetime"]).total_seconds() / 60
        diff_gate = a["gate_norm"] and b["gate_norm"] and a["gate_norm"] != b["gate_norm"]
        label = f"{a['gate']} ({_hm(a['trx_datetime'])}) → {b['gate']} ({_hm(b['trx_datetime'])})"
        if diff_gate and mins <= 0:
            add("etoll_same_time", "warn", f"Dua gerbang berbeda di waktu sama: {label}.")
        elif diff_gate and mins < 2:
            add("etoll_too_fast", "warn", f"{label} cuma {int(mins)} menit, tidak wajar.")
        elif diff_gate:
            est = seg.get((a["gate_norm"], b["gate_norm"]))
            if est and mins < est * 0.6:
                add("etoll_too_fast", "warn", f"{label} ditempuh {int(mins)} menit, perkiraan minimal ±{int(est)} menit.")
        if a["kind"] == "masuk" and b["kind"] == "keluar":
            if not diff_gate and a["gate_norm"]:
                add("etoll_same_gate", "warn", f"Masuk & keluar di gerbang sama: {a['gate']}.")
            if mins > 600:
                add("etoll_long", "info", f"{label}: perjalanan {int(mins // 60)} jam di dalam tol.")
        if not balance_flagged and a["balance"] is not None and b["balance"] is not None and b["amount"] is not None:
            expected = float(a["balance"]) - float(b["amount"])
            if abs(expected - float(b["balance"])) > 1 and float(b["balance"]) < float(a["balance"]):
                add("etoll_balance", "warn", f"Saldo kartu tidak nyambung di {b['gate']} ({_hm(b['trx_datetime'])}).")
                balance_flagged = True

    total = sum(float(x["amount"] or 0) for x in rows if x["kind"] != "topup")
    if total and r["amount"] is not None and abs(total - float(r["amount"])) > 1:
        add("etoll_sum", "info", f"Jumlah tarif per gerbang {rupiah(total)}, nominal klaim {rupiah(r['amount'])}.")


def _fields(d, r, ocr, add):
    t = now()
    if r["amount"] is None or float(r["amount"]) <= 0:
        add("no_amount", "block", "Nominal belum diisi.")
    dt = r["trx_datetime"]
    if not dt:
        add("no_date", "block", "Tanggal transaksi belum diisi.")
    else:
        if dt > t + timedelta(hours=1):
            add("future", "block", "Tanggal transaksi di masa depan.")
        age = (t.date() - dt.date()).days
        if age > Config.MAX_RECEIPT_AGE_DAYS:
            add("old", "warn", f"Struk sudah {age} hari.")
        if (dt.hour or dt.minute) and dt.hour < 4 and r["category"] not in ("hotel", "etoll"):
            add("night", "info", f"Transaksi jam {_hm(dt)}.")
        if r["category"] == "makan":
            n = d.one(
                "SELECT COUNT(*) AS n FROM receipts r JOIN claims c ON c.id=r.claim_id WHERE r.user_id=%s AND r.deleted=0 "
                "AND r.category='makan' AND DATE(r.trx_datetime)=%s AND c.status<>'ditolak' AND (c.status<>'draft' OR c.id=%s)",
                (r["user_id"], dt.date(), r["claim_id"]),
            )["n"]
            if n > 3:
                add("many_meals", "info", f"{n} struk makan di tanggal yang sama.")

    if r["ocr_status"] == "failed":
        add("manual", "info", "Diisi manual, tidak terbaca otomatis.")
    if not ocr:
        return
    if ocr.get("is_receipt") is False:
        add("not_receipt", "warn", "Foto tidak terlihat seperti struk.")
    if (ocr.get("quality") or 1) < 0.5:
        add("blur", "warn", "Foto kurang jelas.")
    if ocr.get("handwritten"):
        add("handwritten", "warn", "Nota tulisan tangan.")
    if ocr.get("edited_suspect"):
        add("edited_photo", "warn", "Ada tanda foto/angka diedit.")
    if ocr.get("notes"):
        add("ai_note", "info", ocr["notes"][:200])

    fuel = ocr.get("fuel") or {}
    if r["category"] == "bbm" and fuel.get("liters") and fuel.get("price_per_liter") and r["amount"]:
        exp = float(fuel["liters"]) * float(fuel["price_per_liter"])
        if exp and abs(exp - float(r["amount"])) / float(r["amount"]) > 0.03:
            add("fuel_math", "warn", f"Liter × harga = {rupiah(exp)}, tidak sama dengan nominal.")

    if r["ocr_amount"] is not None and r["amount"] is not None and abs(float(r["ocr_amount"]) - float(r["amount"])) >= 1:
        add("edited_amount", "info", f"Nominal diubah dari {rupiah(r['ocr_amount'])}.")
    if r["ocr_datetime"] and r["trx_datetime"] and r["ocr_datetime"].date() != r["trx_datetime"].date():
        add("edited_date", "info", f"Tanggal diubah dari {r['ocr_datetime']:%d/%m/%Y}.")
    if (r["ocr_receipt_no"] or "") and (r["ocr_receipt_no"] or "") != (r["receipt_no"] or ""):
        add("edited_no", "info", f"No. struk diubah dari {r['ocr_receipt_no']}.")


def evaluate(d, rid):
    r = d.one("SELECT * FROM receipts WHERE id=%s", (rid,))
    if not r or r["deleted"]:
        return []
    flags = []
    seen = set()

    def add(code, level, msg):
        key = (code, msg)
        if key not in seen:
            seen.add(key)
            flags.append({"code": code, "level": level, "msg": msg})

    try:
        _duplicates(d, r, add)
        if r["ocr_status"] in ("done", "failed"):
            ocr = _ocr(r)
            _fields(d, r, ocr, add)
            if r["category"] == "etoll":
                _etoll(d, r, ocr, add)
    except Exception:
        log.exception("rules failed for receipt %s", rid)
        add("rules_error", "warn", "Pengecekan otomatis gagal, cek manual.")

    flags.sort(key=lambda f: -LEVELS[f["level"]])
    level = flags[0]["level"] if flags else "ok"
    d.run("UPDATE receipts SET flags=%s, flag_level=%s WHERE id=%s", (dumps(flags), level, rid))
    return flags


def evaluate_claim(d, claim_id):
    ids = [x["id"] for x in d.all("SELECT id FROM receipts WHERE claim_id=%s AND deleted=0", (claim_id,))]
    for rid in ids:
        evaluate(d, rid)
    return len(ids)