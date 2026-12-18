import logging

from flask import Blueprint, abort, g, jsonify, render_template, request, url_for

from auth import roles_required
from db import db
from services import dingtalk, rules
from services.claims import apply_edit, claim_out, get_claim, list_receipts, recalc, receipt_out
from util import CATEGORIES, audit, now, plain

log = logging.getLogger("pvs.review")
atasan_bp = Blueprint("atasan", __name__)
kasir_bp = Blueprint("kasir", __name__)

KASIR_OPEN = ("menunggu_kasir", "siap_kirim", "gagal_kirim", "ditolak")


@atasan_bp.route("/persetujuan")
@roles_required("atasan")
def index():
    d = db()
    tab = request.args.get("tab", "menunggu")
    mine = "" if g.user["role"] == "super" else " AND c.atasan_id=%s"
    args = [] if g.user["role"] == "super" else [g.user["id"]]
    if tab == "riwayat":
        rows = d.all(
            "SELECT c.*, u.name AS sales_name FROM claims c JOIN users u ON u.id=c.user_id WHERE c.atasan_at IS NOT NULL" + mine + " ORDER BY c.atasan_at DESC LIMIT 60",
            args,
        )
    else:
        rows = d.all(
            "SELECT c.*, u.name AS sales_name FROM claims c JOIN users u ON u.id=c.user_id WHERE c.status='menunggu_atasan'" + mine + " ORDER BY c.submitted_at LIMIT 200",
            args,
        )
    counts = d.one(
        "SELECT COUNT(*) AS n FROM claims c WHERE c.status='menunggu_atasan'" + mine, args
    )
    flags = {}
    if rows:
        ids = [r["id"] for r in rows]
        ph = ",".join(["%s"] * len(ids))
        for f in d.all(
            f"SELECT claim_id, SUM(flag_level='block') AS b, SUM(flag_level='warn') AS w FROM receipts WHERE claim_id IN ({ph}) AND deleted=0 GROUP BY claim_id",
            ids,
        ):
            flags[f["claim_id"]] = {"block": int(f["b"] or 0), "warn": int(f["w"] or 0)}
    items = []
    for r in rows:
        o = claim_out(r)
        o["flags"] = flags.get(r["id"], {"block": 0, "warn": 0})
        items.append(o)
    return render_template("atasan/index_atasan.html", items=items, tab=tab, waiting=counts["n"])


@atasan_bp.route("/persetujuan/<int:cid>")
@roles_required("atasan")
def detail(cid):
    d = db()
    c = get_claim(d, cid)
    if not c or (g.user["role"] != "super" and c["atasan_id"] != g.user["id"]):
        abort(404)
    return render_template("review.html", mode="atasan", claim=claim_out(c), receipts=list_receipts(d, cid, "date"), categories=CATEGORIES)


def _atasan_decide(cid, action):
    d = db()
    c = d.one("SELECT * FROM claims WHERE id=%s", (cid,))
    if not c or (g.user["role"] != "super" and c["atasan_id"] != g.user["id"]):
        return jsonify(error="Klaim tidak ditemukan."), 404
    note = ((request.get_json(silent=True) or {}).get("note") or "").strip()[:500]
    if action == "return" and not note:
        return jsonify(error="Tulis alasan revisi."), 400
    new = "menunggu_kasir" if action == "approve" else "revisi"
    n = d.run(
        "UPDATE claims SET status=%s, atasan_note=%s, atasan_at=%s, atasan_id=COALESCE(atasan_id,%s) WHERE id=%s AND status='menunggu_atasan'",
        (new, note or None, now(), g.user["id"], cid),
    )
    if not n:
        return jsonify(error="Klaim sudah diproses."), 409
    audit(d, g.user["id"], f"atasan_{action}", "claim", cid, {"note": note})
    log.info("atasan %s claim=%s by=%s", action, cid, g.user["id"])
    return jsonify(ok=True, redirect=url_for("atasan.index"))


@atasan_bp.post("/api/atasan/<int:cid>/approve")
@roles_required("atasan")
def approve(cid):
    return _atasan_decide(cid, "approve")


@atasan_bp.post("/api/atasan/<int:cid>/return")
@roles_required("atasan")
def give_back(cid):
    return _atasan_decide(cid, "return")


@kasir_bp.route("/kasir")
@roles_required("kasir")
def index():
    d = db()
    tab = request.args.get("tab", "cek")
    q = (request.args.get("q") or "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    status = {"cek": ("menunggu_kasir",), "kirim": ("siap_kirim", "gagal_kirim", "mengirim"), "selesai": ("terkirim", "ditolak")}.get(tab, ("menunggu_kasir",))
    ph = ",".join(["%s"] * len(status))
    sql = f"SELECT c.*, u.name AS sales_name FROM claims c JOIN users u ON u.id=c.user_id WHERE c.status IN ({ph})"
    args = list(status)
    if q:
        sql += " AND (c.claim_no LIKE %s OR u.name LIKE %s OR c.project_code LIKE %s OR c.project_name LIKE %s)"
        args += [f"%{q}%"] * 4
    order = "c.updated_at DESC" if tab == "selesai" else "c.submitted_at"
    rows = d.all(sql + f" ORDER BY {order} LIMIT 51 OFFSET %s", args + [(page - 1) * 50])
    more = len(rows) > 50
    rows = rows[:50]
    prog = {}
    if rows:
        ids = [r["id"] for r in rows]
        p2 = ",".join(["%s"] * len(ids))
        for f in d.all(
            f"SELECT claim_id, SUM(kasir_status<>'pending') AS done, COUNT(*) AS n, SUM(flag_level IN ('warn','block')) AS w "
            f"FROM receipts WHERE claim_id IN ({p2}) AND deleted=0 GROUP BY claim_id",
            ids,
        ):
            prog[f["claim_id"]] = {"done": int(f["done"] or 0), "n": int(f["n"] or 0), "warn": int(f["w"] or 0)}
    items = []
    for r in rows:
        o = claim_out(r)
        o["progress"] = prog.get(r["id"], {"done": 0, "n": 0, "warn": 0})
        items.append(o)
    counts = d.one(
        "SELECT SUM(status='menunggu_kasir') AS cek, SUM(status IN ('siap_kirim','gagal_kirim','mengirim')) AS kirim FROM claims"
    )
    return render_template("kasir/index_kasir.html", items=items, tab=tab, q=q, page=page, more=more, counts=plain(counts))


@kasir_bp.route("/kasir/<int:cid>")
@roles_required("kasir")
def detail(cid):
    d = db()
    c = get_claim(d, cid)
    if not c or c["status"] in ("draft", "revisi"):
        abort(404)
    return render_template("review.html", mode="kasir", claim=claim_out(c), receipts=list_receipts(d, cid, "date"), categories=CATEGORIES)


@kasir_bp.route("/kasir/struk")
@roles_required("kasir")
def search_page():
    return render_template("kasir/search_kasir.html", categories=CATEGORIES)


def _sync_status(d, cid, uid):
    s = d.one(
        "SELECT COUNT(*) AS n, SUM(kasir_status='pending') AS p, SUM(kasir_status='confirmed') AS ok FROM receipts WHERE claim_id=%s AND deleted=0",
        (cid,),
    )
    pending, ok = int(s["p"] or 0), int(s["ok"] or 0)
    if pending:
        new = "menunggu_kasir"
    elif ok:
        new = "siap_kirim"
    else:
        new = "ditolak"
    d.run(
        "UPDATE claims SET status=%s, kasir_id=%s, kasir_at=%s WHERE id=%s AND status IN ('menunggu_kasir','siap_kirim','gagal_kirim','ditolak')",
        (new, uid, now(), cid),
    )
    recalc(d, cid)
    return new


def _kasir_receipt(rid):
    d = db()
    r = d.one("SELECT r.*, c.status AS claim_status FROM receipts r JOIN claims c ON c.id=r.claim_id WHERE r.id=%s AND r.deleted=0", (rid,))
    if not r:
        return None, (jsonify(error="Struk tidak ditemukan."), 404)
    if r["claim_status"] not in KASIR_OPEN:
        return None, (jsonify(error="Klaim sudah terkirim, tidak bisa diubah."), 409)
    return r, None


def _claim_state(d, cid):
    c = get_claim(d, cid)
    return claim_out(c)


@kasir_bp.post("/api/kasir/receipts/<int:rid>/decide")
@roles_required("kasir")
def decide(rid):
    r, err = _kasir_receipt(rid)
    if err:
        return err
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    note = (body.get("note") or "").strip()[:300] or None
    if status not in ("confirmed", "rejected", "pending"):
        return jsonify(error="Aksi tidak valid."), 400
    if status == "rejected" and not note:
        return jsonify(error="Tulis alasan penolakan."), 400
    d = db()
    if status == "confirmed" and r["flag_level"] == "block" and not body.get("force"):
        return jsonify(error="Struk ini punya masalah berat. Yakin konfirmasi?", need_force=True), 409
    if status == "confirmed" and (r["amount"] is None or float(r["amount"]) <= 0):
        return jsonify(error="Isi nominal dulu."), 400
    d.run(
        "UPDATE receipts SET kasir_status=%s, kasir_note=%s, kasir_by=%s, kasir_at=%s WHERE id=%s",
        (status, note if status == "rejected" else None, g.user["id"] if status != "pending" else None, now() if status != "pending" else None, rid),
    )
    if status == "rejected" or r["kasir_status"] == "rejected":
        others = d.all("SELECT id FROM receipts WHERE sha256=%s AND id<>%s AND deleted=0 LIMIT 20", (r["sha256"], rid))
        for o in others:
            rules.evaluate(d, o["id"])
    _sync_status(d, r["claim_id"], g.user["id"])
    audit(d, g.user["id"], f"kasir_{status}", "receipt", rid, {"note": note, "force": bool(body.get("force"))})
    out = receipt_out(d.one("SELECT * FROM receipts WHERE id=%s", (rid,)))
    return jsonify(receipt=out, claim=_claim_state(d, r["claim_id"]))


@kasir_bp.patch("/api/kasir/receipts/<int:rid>")
@roles_required("kasir")
def kasir_edit(rid):
    r, err = _kasir_receipt(rid)
    if err:
        return err
    d = db()
    body = request.get_json(silent=True) or {}
    try:
        apply_edit(d, r, body)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    rules.evaluate(d, rid)
    recalc(d, r["claim_id"])
    audit(d, g.user["id"], "kasir_edit", "receipt", rid, body)
    et = d.all("SELECT * FROM etoll_rows WHERE receipt_id=%s ORDER BY trx_datetime, id", (rid,))
    return jsonify(receipt=receipt_out(d.one("SELECT * FROM receipts WHERE id=%s", (rid,)), et), claim=_claim_state(d, r["claim_id"]))


@kasir_bp.post("/api/kasir/claims/<int:cid>/confirm-safe")
@roles_required("kasir")
def confirm_safe(cid):
    d = db()
    c = d.one("SELECT status FROM claims WHERE id=%s", (cid,))
    if not c or c["status"] not in KASIR_OPEN:
        return jsonify(error="Klaim tidak bisa diubah."), 409
    n = d.run(
        "UPDATE receipts SET kasir_status='confirmed', kasir_by=%s, kasir_at=%s WHERE claim_id=%s AND deleted=0 AND kasir_status='pending' "
        "AND flag_level IN ('ok','info') AND amount > 0",
        (g.user["id"], now(), cid),
    )
    _sync_status(d, cid, g.user["id"])
    audit(d, g.user["id"], "kasir_confirm_safe", "claim", cid, {"count": n})
    return jsonify(count=n, receipts=list_receipts(d, cid, "date"), claim=_claim_state(d, cid))


@kasir_bp.post("/api/kasir/claims/<int:cid>/send")
@roles_required("kasir")
def send(cid):
    d = db()
    n = d.run("UPDATE claims SET status='mengirim', send_attempts=send_attempts+1 WHERE id=%s AND status IN ('siap_kirim','gagal_kirim')", (cid,))
    if not n:
        return jsonify(error="Klaim belum siap atau sedang dikirim."), 409
    c = get_claim(d, cid)
    receipts = d.all(
        "SELECT * FROM receipts WHERE claim_id=%s AND deleted=0 AND kasir_status='confirmed' ORDER BY trx_datetime IS NULL, trx_datetime, id",
        (cid,),
    )
    try:
        ref = dingtalk.send(dingtalk.build_payload(c, receipts))
    except dingtalk.SendError as e:
        d.run("UPDATE claims SET status='gagal_kirim', send_error=%s WHERE id=%s", (str(e)[:500], cid))
        audit(d, g.user["id"], "send_failed", "claim", cid, {"error": str(e)})
        return jsonify(error=str(e), claim=_claim_state(d, cid)), 502
    except Exception:
        log.exception("send crashed claim=%s", cid)
        d.run("UPDATE claims SET status='gagal_kirim', send_error=%s WHERE id=%s", ("Terjadi kendala saat mengirim.", cid))
        return jsonify(error="Terjadi kendala saat mengirim. Coba lagi.", claim=_claim_state(d, cid)), 500
    d.run("UPDATE claims SET status='terkirim', sent_at=%s, dingtalk_ref=%s, send_error=NULL WHERE id=%s", (now(), ref, cid))
    audit(d, g.user["id"], "sent", "claim", cid, {"ref": ref})
    return jsonify(ok=True, claim=_claim_state(d, cid))


@kasir_bp.get("/api/kasir/receipts/search")
@roles_required("kasir")
def search():
    d = db()
    q = (request.args.get("q") or "").strip()
    dfrom = request.args.get("from") or None
    dto = request.args.get("to") or None
    cat = request.args.get("cat") or None
    st = request.args.get("status") or None
    page = max(1, request.args.get("page", 1, type=int))
    sql = (
        "SELECT r.*, c.claim_no, c.submitted_at, c.status AS claim_status, u.name AS sales_name FROM receipts r "
        "JOIN claims c ON c.id=r.claim_id JOIN users u ON u.id=c.user_id WHERE r.deleted=0 AND c.status NOT IN ('draft','revisi')"
    )
    args = []
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = ["r.title LIKE %s", "r.merchant LIKE %s", "r.receipt_no LIKE %s", "r.trx_code LIKE %s", "c.claim_no LIKE %s", "u.name LIKE %s"]
        args += [f"%{q}%"] * 6
        if digits and len(digits) == len(q.replace(".", "").replace(",", "").replace("Rp", "").replace(" ", "")):
            conds.append("r.amount=%s")
            args.append(int(digits))
        sql += " AND (" + " OR ".join(conds) + ")"
    if dfrom:
        sql += " AND r.trx_datetime >= %s"
        args.append(dfrom)
    if dto:
        sql += " AND r.trx_datetime < DATE_ADD(%s, INTERVAL 1 DAY)"
        args.append(dto)
    if cat in CATEGORIES:
        sql += " AND r.category=%s"
        args.append(cat)
    if st in ("pending", "confirmed", "rejected"):
        sql += " AND r.kasir_status=%s"
        args.append(st)
    rows = d.all(sql + " ORDER BY r.trx_datetime DESC, r.id DESC LIMIT 41 OFFSET %s", args + [(page - 1) * 40])
    more = len(rows) > 40
    items = []
    for r in rows[:40]:
        o = receipt_out(r)
        o.update(claim_status=r["claim_status"], sales_name=r["sales_name"], submitted_at=r["submitted_at"].strftime("%Y-%m-%d %H:%M") if r["submitted_at"] else None)
        items.append(o)
    return jsonify(items=items, more=more)