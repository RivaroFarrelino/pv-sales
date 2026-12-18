import json
import logging

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from config import Config
from db import db
from auth import login_required
from services import rules
from services.claims import (
    apply_edit, can_view, claim_out, enqueue_ocr, get_claim, list_receipts, next_claim_no, recalc, receipt_out,
    requeue_stale, resolve_rekening,
)
from services.storage import BadImage, save_image
from util import CATEGORIES, EDITABLE, audit, now, plain

log = logging.getLogger("pvs.sales")
bp = Blueprint("sales", __name__)


def _own_editable(cid):
    c = db().one("SELECT * FROM claims WHERE id=%s", (cid,))
    if not c or c["user_id"] != g.user["id"]:
        return None, (jsonify(error="Klaim tidak ditemukan."), 404)
    if c["status"] not in EDITABLE:
        return None, (jsonify(error="Klaim sudah dikirim, tidak bisa diubah."), 409)
    return c, None


def _masters(d):
    brands = d.all("SELECT code, name FROM master_brand WHERE active=1 ORDER BY code")
    depts = d.all("SELECT code, name FROM master_dept WHERE active=1 ORDER BY code")
    has_projects = d.one("SELECT 1 AS x FROM master_project WHERE active=1 LIMIT 1") is not None
    return brands, depts, has_projects


@bp.route("/")
@login_required
def home():
    d = db()
    uid = g.user["id"]
    before = request.args.get("before", type=int)
    sql = "SELECT * FROM claims WHERE user_id=%s"
    args = [uid]
    if before:
        sql += " AND id < %s"
        args.append(before)
    claims = d.all(sql + " ORDER BY (status IN ('draft','revisi')) DESC, id DESC LIMIT 20", args)
    thumbs = {}
    if claims:
        ids = [c["id"] for c in claims]
        ph = ",".join(["%s"] * len(ids))
        for r in d.all(f"SELECT id, claim_id FROM receipts WHERE claim_id IN ({ph}) AND deleted=0 ORDER BY id", ids):
            thumbs.setdefault(r["claim_id"], []).append(r["id"])
    stats = d.one(
        "SELECT COALESCE(SUM(CASE WHEN status IN ('menunggu_atasan','menunggu_kasir','siap_kirim','mengirim','gagal_kirim') THEN total_amount END),0) AS proses, "
        "COALESCE(SUM(CASE WHEN status='terkirim' AND sent_at >= DATE_FORMAT(NOW(),'%%Y-%%m-01') THEN approved_amount END),0) AS selesai_bulan, "
        "SUM(status='revisi') AS revisi FROM claims WHERE user_id=%s",
        (uid,),
    )
    items = []
    for c in claims:
        o = claim_out(c)
        o["thumbs"] = thumbs.get(c["id"], [])
        items.append(o)
    if request.args.get("format") == "json":
        return jsonify(items=items, more=len(claims) == 20)
    return render_template("sales/home_sales.html", items=items, stats=plain(stats), more=len(claims) == 20)


def _draft_id(d):
    c = d.one(
        "SELECT c.id FROM claims c WHERE c.user_id=%s AND c.status='draft' AND NOT EXISTS "
        "(SELECT 1 FROM receipts r WHERE r.claim_id=c.id AND r.deleted=0) ORDER BY c.id DESC LIMIT 1",
        (g.user["id"],),
    )
    if c:
        return c["id"]
    last = d.one("SELECT brand_code, project_code, project_name, dept_code FROM claims WHERE user_id=%s AND status<>'draft' ORDER BY id DESC LIMIT 1", (g.user["id"],)) or {}
    cid = d.insert(
        "INSERT INTO claims (user_id, brand_code, project_code, project_name, dept_code, status) VALUES (%s,%s,%s,%s,%s,'draft')",
        (g.user["id"], g.user["default_brand"] or last.get("brand_code"), last.get("project_code"), last.get("project_name"), g.user["default_dept"] or last.get("dept_code")),
    )
    log.info("draft created claim=%s user=%s", cid, g.user["id"])
    return cid


@bp.route("/klaim/baru")
@login_required
def new_claim():
    return redirect(url_for("sales.camera"))


@bp.route("/foto")
@login_required
def camera():
    d = db()
    cid = request.args.get("claim", type=int)
    c = d.one("SELECT id, status, user_id FROM claims WHERE id=%s", (cid,)) if cid else None
    if not c or c["user_id"] != g.user["id"] or c["status"] not in EDITABLE:
        cid = _draft_id(d)
    receipts = list_receipts(d, cid)
    return render_template("sales/camera_sales.html", cid=cid, receipts=receipts, categories=CATEGORIES, max_receipts=Config.MAX_RECEIPTS_PER_CLAIM)


@bp.route("/klaim/<int:cid>/ubah")
@login_required
def edit_claim(cid):
    d = db()
    c = get_claim(d, cid)
    if not c or c["user_id"] != g.user["id"]:
        abort(404)
    if c["status"] not in EDITABLE:
        return redirect(url_for("sales.view_claim", cid=cid))
    requeue_stale(d, cid)
    brands, depts, has_projects = _masters(d)
    return render_template(
        "sales/edit_sales.html",
        claim=claim_out(c),
        receipts=list_receipts(d, cid),
        brands=brands,
        depts=depts,
        has_projects=has_projects,
        rekening=resolve_rekening(d, g.user),
        categories=CATEGORIES,
        max_receipts=Config.MAX_RECEIPTS_PER_CLAIM,
    )


@bp.route("/klaim/<int:cid>")
@login_required
def view_claim(cid):
    d = db()
    c = get_claim(d, cid)
    if not can_view(c, g.user):
        abort(404)
    if c["user_id"] == g.user["id"] and c["status"] in EDITABLE:
        return redirect(url_for("sales.edit_claim", cid=cid))
    return render_template("review.html", mode="view", claim=claim_out(c), receipts=list_receipts(d, cid, "date"), categories=CATEGORIES)


@bp.patch("/api/claims/<int:cid>")
@login_required
def api_update_claim(cid):
    c, err = _own_editable(cid)
    if err:
        return err
    body = request.get_json(silent=True) or {}
    d = db()
    sets, args = [], []
    for f, n in (("brand_code", 30), ("dept_code", 30), ("project_code", 40), ("project_name", 200)):
        if f in body:
            sets.append(f"{f}=%s")
            args.append((body.get(f) or "").strip()[:n] or None)
    if "project_code" in body and not (body.get("project_name") or "").strip():
        p = d.one("SELECT name FROM master_project WHERE code=%s", ((body.get("project_code") or "").strip(),))
        if p:
            sets.append("project_name=%s")
            args.append(p["name"])
    if sets:
        d.run(f"UPDATE claims SET {', '.join(sets)} WHERE id=%s", args + [cid])
    return jsonify(claim=claim_out(get_claim(d, cid)))


@bp.delete("/api/claims/<int:cid>")
@login_required
def api_delete_claim(cid):
    c, err = _own_editable(cid)
    if err:
        return err
    if c["status"] != "draft":
        return jsonify(error="Klaim revisi tidak bisa dihapus."), 409
    d = db()
    with d.tx():
        d.run("UPDATE receipts SET deleted=1 WHERE claim_id=%s", (cid,))
        d.run("DELETE FROM etoll_rows WHERE claim_id=%s", (cid,))
        d.run("DELETE FROM claims WHERE id=%s", (cid,))
    audit(d, g.user["id"], "delete_draft", "claim", cid)
    return jsonify(ok=True)


@bp.post("/api/claims/<int:cid>/receipts")
@login_required
def api_upload(cid):
    c, err = _own_editable(cid)
    if err:
        return err
    d = db()
    n = d.one("SELECT COUNT(*) AS n FROM receipts WHERE claim_id=%s AND deleted=0", (cid,))["n"]
    if n >= Config.MAX_RECEIPTS_PER_CLAIM:
        return jsonify(error=f"Maksimal {Config.MAX_RECEIPTS_PER_CLAIM} struk per klaim. Buat klaim baru."), 409
    f = request.files.get("photo")
    if not f:
        return jsonify(error="Foto tidak terkirim."), 400
    try:
        info = save_image(f.read())
    except BadImage as e:
        return jsonify(error=str(e)), 415
    rid = d.insert(
        "INSERT INTO receipts (claim_id, user_id, file_name, sha256, dhash, phash, width, height) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        (cid, g.user["id"], info["file_name"], info["sha256"], info["dhash"], info["phash"], info["width"], info["height"]),
    )
    rules.evaluate(d, rid)
    enqueue_ocr(rid)
    log.info("receipt uploaded claim=%s receipt=%s", cid, rid)
    return jsonify(receipt=receipt_out(d.one("SELECT * FROM receipts WHERE id=%s", (rid,)), [])), 201


@bp.get("/api/claims/<int:cid>/receipts")
@login_required
def api_list_receipts(cid):
    d = db()
    c = d.one("SELECT * FROM claims WHERE id=%s", (cid,))
    if not can_view(c, g.user):
        return jsonify(error="Klaim tidak ditemukan."), 404
    if c["status"] in EDITABLE:
        requeue_stale(d, cid)
    return jsonify(receipts=list_receipts(d, cid))


@bp.patch("/api/receipts/<int:rid>")
@login_required
def api_edit_receipt(rid):
    d = db()
    r = d.one("SELECT * FROM receipts WHERE id=%s AND deleted=0", (rid,))
    if not r:
        return jsonify(error="Struk tidak ditemukan."), 404
    c, err = _own_editable(r["claim_id"])
    if err:
        return err
    if r["ocr_status"] in ("pending", "processing"):
        return jsonify(error="Struk masih dibaca, tunggu sebentar."), 409
    try:
        apply_edit(d, r, request.get_json(silent=True) or {})
    except ValueError as e:
        return jsonify(error=str(e)), 400
    rules.evaluate(d, rid)
    recalc(d, r["claim_id"])
    et = d.all("SELECT * FROM etoll_rows WHERE receipt_id=%s ORDER BY trx_datetime, id", (rid,))
    return jsonify(receipt=receipt_out(d.one("SELECT * FROM receipts WHERE id=%s", (rid,)), et))


@bp.delete("/api/receipts/<int:rid>")
@login_required
def api_delete_receipt(rid):
    d = db()
    r = d.one("SELECT * FROM receipts WHERE id=%s AND deleted=0", (rid,))
    if not r:
        return jsonify(ok=True)
    c, err = _own_editable(r["claim_id"])
    if err:
        return err
    d.run("UPDATE receipts SET deleted=1 WHERE id=%s", (rid,))
    d.run("DELETE FROM etoll_rows WHERE receipt_id=%s", (rid,))
    rules.evaluate_claim(d, r["claim_id"])
    recalc(d, r["claim_id"])
    return jsonify(ok=True, receipts=list_receipts(d, r["claim_id"]))


@bp.post("/api/claims/<int:cid>/submit")
@login_required
def api_submit(cid):
    c, err = _own_editable(cid)
    if err:
        return err
    d = db()
    issues = []
    if not c["brand_code"]:
        issues.append("Brand belum dipilih.")
    if not c["project_code"]:
        issues.append("Project belum diisi.")
    elif d.one("SELECT 1 AS x FROM master_project WHERE active=1 LIMIT 1") and not d.one("SELECT 1 AS x FROM master_project WHERE code=%s", (c["project_code"],)):
        issues.append(f"Kode project {c['project_code']} tidak dikenal.")
    if not c["dept_code"]:
        issues.append("Dept belum dipilih.")
    rek = resolve_rekening(d, g.user)
    if not rek and g.user["role"] not in ("super", "kasir"):
        issues.append("Rekening kamu belum terdaftar. Hubungi admin.")
    pending = d.one("SELECT COUNT(*) AS n FROM receipts WHERE claim_id=%s AND deleted=0 AND ocr_status IN ('pending','processing')", (cid,))["n"]
    if pending:
        return jsonify(error="Masih ada struk yang dibaca. Tunggu sebentar.", issues=[]), 409
    try:
        with d.lock("pvs_submit", 20):
            count = rules.evaluate_claim(d, cid)
            if not count:
                issues.append("Belum ada struk.")
            blocked = d.all("SELECT id, title, flags FROM receipts WHERE claim_id=%s AND deleted=0 AND flag_level='block'", (cid,))
            for b in blocked:
                msgs = [f["msg"] for f in json.loads(b["flags"] or "[]") if f["level"] == "block"]
                issues.append(f"{b['title'] or 'Struk'}: {' '.join(msgs)}")
            if issues:
                return jsonify(error="Belum bisa dikirim.", issues=issues, blocked=[b["id"] for b in blocked]), 422
            atasan_id = g.user["atasan_id"] if Config.USE_ATASAN else None
            status = "menunggu_atasan" if atasan_id else "menunggu_kasir"
            with d.tx():
                no = c["claim_no"] or next_claim_no(d)
                d.run(
                    "UPDATE claims SET claim_no=%s, status=%s, atasan_id=%s, atasan_note=NULL, atasan_at=NULL, bank_name=%s, bank_account=%s, bank_holder=%s, submitted_at=%s WHERE id=%s",
                    (no, status, atasan_id, (rek or {}).get("bank_name"), (rek or {}).get("bank_account"), (rek or {}).get("bank_holder"), now(), cid),
                )
            recalc(d, cid)
    except TimeoutError:
        return jsonify(error="Server sedang sibuk. Coba lagi beberapa detik."), 503
    audit(d, g.user["id"], "submit", "claim", cid, {"claim_no": no, "status": status})
    log.info("claim submitted claim=%s no=%s status=%s", cid, no, status)
    return jsonify(ok=True, claim_no=no, redirect=url_for("sales.view_claim", cid=cid))


@bp.get("/api/master/projects")
@login_required
def api_projects():
    q = (request.args.get("q") or "").strip()
    brand = (request.args.get("brand") or "").strip()
    sql = "SELECT code, name FROM master_project WHERE active=1"
    args = []
    if brand:
        sql += " AND (brand_code IS NULL OR brand_code=%s)"
        args.append(brand)
    if q:
        sql += " AND (code LIKE %s OR name LIKE %s)"
        args += [q + "%", "%" + q + "%"]
    sql += " ORDER BY (code LIKE %s) DESC, code DESC LIMIT 20"
    args.append(q + "%")
    return jsonify(items=db().all(sql, args))