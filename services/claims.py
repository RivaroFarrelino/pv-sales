import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from flask import g

from config import Config
from db import standalone
from services import ocr as ocr_mod
from services import rules
from services.storage import path_for
from util import CATEGORIES, EDITABLE, norm_no, norm_text, now, parse_amount, parse_dt, plain

log = logging.getLogger("pvs.claims")

_pool = ThreadPoolExecutor(max_workers=Config.OCR_WORKERS, thread_name_prefix="ocr")


def resolve_rekening(d, user):
    if user.get("bank_account"):
        return {"bank_name": user["bank_name"], "bank_account": user["bank_account"], "bank_holder": user["bank_holder"] or user["name"]}
    if user.get("sales_code"):
        r = d.one("SELECT bank_name, bank_account, bank_holder FROM master_rekening WHERE sales_code=%s", (user["sales_code"],))
        if r and r["bank_account"]:
            return {"bank_name": r["bank_name"], "bank_account": r["bank_account"], "bank_holder": r["bank_holder"] or user["name"]}
    return None


def can_view(claim, user):
    if not claim or not user:
        return False
    if user["role"] in ("super", "kasir"):
        return True
    if claim["user_id"] == user["id"]:
        return True
    return user["role"] == "atasan" and claim["atasan_id"] == user["id"]


def get_claim(d, cid):
    return d.one(
        "SELECT c.*, u.name AS sales_name, u.username AS sales_username, u.sales_code, a.name AS atasan_name, k.name AS kasir_name, "
        "b.name AS brand_name, dp.name AS dept_name "
        "FROM claims c JOIN users u ON u.id=c.user_id LEFT JOIN users a ON a.id=c.atasan_id LEFT JOIN users k ON k.id=c.kasir_id "
        "LEFT JOIN master_brand b ON b.code=c.brand_code LEFT JOIN master_dept dp ON dp.code=c.dept_code WHERE c.id=%s",
        (cid,),
    )


HIDDEN_FLAGS = {"ai_note", "night", "manual", "etoll_long"}


def receipt_out(r, etoll=None):
    flags = []
    if r.get("flags"):
        try:
            flags = [f for f in json.loads(r["flags"]) if f.get("code") not in HIDDEN_FLAGS]
        except ValueError:
            flags = []
    o = {
        "id": r["id"],
        "claim_id": r["claim_id"],
        "thumb": f"/f/{r['id']}?t=1",
        "full": f"/f/{r['id']}",
        "ocr_status": r["ocr_status"],
        "ocr_error": r["ocr_error"],
        "category": r["category"],
        "category_label": CATEGORIES.get(r["category"] or "", ""),
        "title": r["title"],
        "merchant": r["merchant"],
        "receipt_no": r["receipt_no"],
        "trx_code": r["trx_code"],
        "trx_datetime": r["trx_datetime"],
        "amount": r["amount"],
        "ocr_amount": r["ocr_amount"],
        "note": r["note"],
        "flags": flags,
        "flag_level": r["flag_level"],
        "kasir_status": r["kasir_status"],
        "kasir_note": r["kasir_note"],
        "kasir_at": r["kasir_at"],
    }
    if etoll is not None:
        o["etoll"] = [
            {"datetime": e["trx_datetime"], "gate": e["gate"], "kind": e["kind"], "amount": e["amount"], "balance": e["balance"], "card_no": e["card_no"]}
            for e in etoll
        ]
    return plain(o)


def list_receipts(d, cid, order="created"):
    order_sql = "r.trx_datetime IS NULL, r.trx_datetime, r.id" if order == "date" else "r.id"
    rows = d.all(f"SELECT r.* FROM receipts r WHERE r.claim_id=%s AND r.deleted=0 ORDER BY {order_sql}", (cid,))
    et = {}
    if any(r["category"] == "etoll" for r in rows):
        for e in d.all("SELECT * FROM etoll_rows WHERE claim_id=%s ORDER BY trx_datetime, id", (cid,)):
            et.setdefault(e["receipt_id"], []).append(e)
    return [receipt_out(r, et.get(r["id"], [])) for r in rows]


def recalc(d, cid):
    s = d.one(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total, "
        "COALESCE(SUM(CASE WHEN kasir_status='confirmed' THEN amount ELSE 0 END),0) AS approved "
        "FROM receipts WHERE claim_id=%s AND deleted=0",
        (cid,),
    )
    d.run("UPDATE claims SET receipt_count=%s, total_amount=%s, approved_amount=%s WHERE id=%s", (s["n"], s["total"], s["approved"], cid))
    return s


def next_claim_no(d):
    key = "PVS" + now().strftime("%y%m")
    d.run("INSERT INTO counters (name, val) VALUES (%s, LAST_INSERT_ID(1)) ON DUPLICATE KEY UPDATE val=LAST_INSERT_ID(val+1)", (key,))
    n = d.one("SELECT LAST_INSERT_ID() AS n")["n"]
    return f"PVS-{key[3:]}-{n:04d}"


def enqueue_ocr(rid):
    _pool.submit(_run_ocr, rid)


def requeue_stale(d, cid):
    rows = d.all(
        "SELECT id FROM receipts WHERE claim_id=%s AND deleted=0 AND ("
        "(ocr_status='pending' AND created_at < NOW() - INTERVAL 20 SECOND) OR "
        "(ocr_status='processing' AND ocr_started_at < NOW() - INTERVAL 120 SECOND))",
        (cid,),
    )
    for r in rows:
        log.info("requeue stale ocr receipt=%s", r["id"])
        enqueue_ocr(r["id"])
    return len(rows)


_STATION = re.compile(r"^\d{2}[.\-\s]?\d{3}[.\-\s]?\d{2,3}$")
_NOT_ID = re.compile(r"^(npwp|telp|tel|hp|kasir|shift|pompa|nozzle|meja)\b", re.I)


def _clean_txn_no(value, merchant=None):
    v = (value or "").strip()[:80]
    if not v:
        return None
    if _STATION.match(v) or _NOT_ID.match(v):
        log.info("drop non-unique number %r", v)
        return None
    digits = re.sub(r"\D", "", v)
    if merchant and digits and len(digits) >= 6 and digits in re.sub(r"\D", "", merchant):
        log.info("drop number that matches merchant/station %r", v)
        return None
    if len(re.sub(r"[^A-Za-z0-9]", "", v)) < 3:
        return None
    return v


def _apply_ocr(d, r, data, ms):
    cat = data.get("category") if data.get("category") in CATEGORIES else "lainnya"
    amount = parse_amount(data.get("amount"))
    dt = parse_dt(data.get("trx_datetime"))
    et = data.get("etoll") or {}
    rows = (et.get("rows") or []) if cat == "etoll" else []
    parsed = []
    for x in rows:
        xdt = parse_dt(x.get("datetime"))
        parsed.append((xdt, x))
    if cat == "etoll" and not dt:
        dts = [p[0] for p in parsed if p[0]]
        dt = min(dts) if dts else None
    if cat == "etoll" and amount is None:
        s = sum(float(x.get("amount") or 0) for _, x in parsed if x.get("kind") != "topup")
        amount = parse_amount(s) if s else None
    receipt_no = _clean_txn_no(data.get("receipt_no"), data.get("merchant")) if data.get("receipt_no_sure", True) else None
    trx_code = _clean_txn_no(data.get("trx_code"), data.get("merchant"))
    merchant = (data.get("merchant") or "").strip()[:150] or None
    title = (data.get("title") or "").strip()[:150] or (merchant or CATEGORIES[cat])
    d.run(
        "UPDATE receipts SET ocr_status='done', ocr_error=NULL, ocr_json=%s, ocr_ms=%s, category=%s, title=%s, merchant=%s, merchant_norm=%s, "
        "receipt_no=%s, receipt_no_norm=%s, trx_code=%s, trx_datetime=%s, amount=%s, ocr_amount=%s, ocr_datetime=%s, ocr_receipt_no=%s WHERE id=%s",
        (
            json.dumps(data, ensure_ascii=False), ms, cat, title, merchant, norm_text(merchant) or None,
            receipt_no, norm_no(receipt_no), norm_no(trx_code), dt, amount, amount, dt, receipt_no, r["id"],
        ),
    )
    d.run("DELETE FROM etoll_rows WHERE receipt_id=%s", (r["id"],))
    card = (et.get("card_no") or "").strip()[:40] or None
    d.many(
        "INSERT INTO etoll_rows (receipt_id, claim_id, card_no, trx_datetime, gate, gate_norm, kind, amount, balance) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        [
            (r["id"], r["claim_id"], card, xdt, (x.get("gate") or "")[:120] or None, norm_text(x.get("gate")) or None,
             x.get("kind"), parse_amount(x.get("amount")), parse_amount(x.get("balance")))
            for xdt, x in parsed
        ],
    )


def _run_ocr(rid):
    try:
        with standalone() as d:
            n = d.run(
                "UPDATE receipts SET ocr_status='processing', ocr_started_at=NOW() WHERE id=%s AND deleted=0 AND "
                "(ocr_status='pending' OR (ocr_status='processing' AND ocr_started_at < NOW() - INTERVAL 110 SECOND))",
                (rid,),
            )
            if not n:
                return
            r = d.one("SELECT * FROM receipts WHERE id=%s", (rid,))
            try:
                data, ms = ocr_mod.extract(path_for(r["file_name"]))
                with d.tx():
                    _apply_ocr(d, r, data, ms)
                    flags = rules.evaluate(d, rid)
                    if any(f["code"].startswith("dup") and "klaim ini" in f["msg"] for f in flags):
                        rules.evaluate_claim(d, r["claim_id"])
                    recalc(d, r["claim_id"])
                log.info("ocr done receipt=%s ms=%s cat=%s amount=%s", rid, ms, data.get("category"), data.get("amount"))
            except ocr_mod.OcrError as e:
                with d.tx():
                    d.run("UPDATE receipts SET ocr_status='failed', ocr_error=%s, category=COALESCE(category,'lainnya') WHERE id=%s", (str(e)[:300], rid))
                    rules.evaluate(d, rid)
                log.warning("ocr failed receipt=%s: %s", rid, e)
    except Exception:
        log.exception("ocr job crashed receipt=%s", rid)
        try:
            with standalone() as d:
                d.run("UPDATE receipts SET ocr_status='failed', ocr_error=%s WHERE id=%s AND ocr_status='processing'", ("Gagal membaca struk. Isi manual.", rid))
                rules.evaluate(d, rid)
        except Exception:
            log.exception("ocr fallback failed receipt=%s", rid)


EDIT_FIELDS = ("title", "category", "trx_datetime", "amount", "receipt_no", "note", "merchant")


def apply_edit(d, r, body):
    sets, args = [], []
    if "title" in body:
        sets.append("title=%s")
        args.append((body.get("title") or "").strip()[:150] or None)
    if "merchant" in body:
        m = (body.get("merchant") or "").strip()[:150] or None
        sets += ["merchant=%s", "merchant_norm=%s"]
        args += [m, norm_text(m) or None]
    if "category" in body:
        c = body.get("category")
        if c not in CATEGORIES:
            raise ValueError("Kategori tidak valid.")
        sets.append("category=%s")
        args.append(c)
    if "trx_datetime" in body:
        raw = body.get("trx_datetime")
        dt = parse_dt(raw) if raw else None
        if raw and not dt:
            raise ValueError("Format tanggal tidak valid.")
        sets.append("trx_datetime=%s")
        args.append(dt)
    if "amount" in body:
        raw = body.get("amount")
        a = parse_amount(raw) if raw not in (None, "") else None
        if raw not in (None, "") and a is None:
            raise ValueError("Nominal tidak valid.")
        if a is not None and (a < 0 or a > 1_000_000_000):
            raise ValueError("Nominal di luar batas wajar.")
        sets.append("amount=%s")
        args.append(a)
    if "receipt_no" in body:
        no = (body.get("receipt_no") or "").strip()[:80] or None
        sets += ["receipt_no=%s", "receipt_no_norm=%s"]
        args += [no, norm_no(no)]
    if "note" in body:
        sets.append("note=%s")
        args.append((body.get("note") or "").strip()[:300] or None)
    if not sets:
        return False
    d.run(f"UPDATE receipts SET {', '.join(sets)} WHERE id=%s", args + [r["id"]])
    return True


def claim_out(c):
    from util import STATUS_SALES, STATUS_STAFF, STATUS_TONE

    o = {k: c.get(k) for k in (
        "id", "claim_no", "user_id", "brand_code", "project_code", "project_name", "dept_code", "bank_name", "bank_account",
        "bank_holder", "status", "total_amount", "approved_amount", "receipt_count", "atasan_note", "atasan_at", "kasir_at",
        "sent_at", "submitted_at", "created_at", "updated_at", "sales_name", "atasan_name", "kasir_name", "brand_name", "dept_name", "send_error",
    )}
    o["status_label"] = STATUS_SALES.get(c["status"]) if g.get("user") and g.user["id"] == c["user_id"] and g.user["role"] == "sales" else STATUS_STAFF.get(c["status"])
    o["tone"] = STATUS_TONE.get(c["status"], "muted")
    o["editable"] = c["status"] in EDITABLE
    return plain(o)