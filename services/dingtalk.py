import logging

import requests

from config import Config
from util import CATEGORIES, plain, sign_receipt

log = logging.getLogger("pvs.dingtalk")


class SendError(Exception):
    pass


def build_payload(c, receipts):
    items = []
    for i, r in enumerate(receipts, 1):
        items.append({
            "no": i,
            "receipt_id": r["id"],
            "category": r["category"],
            "category_label": CATEGORIES.get(r["category"] or "", ""),
            "title": r["title"],
            "merchant": r["merchant"],
            "receipt_no": r["receipt_no"],
            "trx_datetime": r["trx_datetime"],
            "amount": r["amount"],
            "note": r["note"],
            "image_url": sign_receipt(r["id"]),
        })
    return plain({
        "claim_id": c["id"],
        "claim_no": c["claim_no"],
        "submitted_at": c["submitted_at"],
        "sales": {"name": c["sales_name"], "username": c["sales_username"], "sales_code": c["sales_code"]},
        "brand_code": c["brand_code"],
        "project_code": c["project_code"],
        "project_name": c["project_name"],
        "dept_code": c["dept_code"],
        "rekening": {"bank_name": c["bank_name"], "bank_account": c["bank_account"], "bank_holder": c["bank_holder"]},
        "atasan": {"name": c["atasan_name"], "approved_at": c["atasan_at"], "note": c["atasan_note"]},
        "kasir": {"name": c["kasir_name"], "checked_at": c["kasir_at"]},
        "total_amount": sum(float(r["amount"] or 0) for r in receipts),
        "receipt_count": len(receipts),
        "receipts": items,
    })


def send(payload):
    if not Config.DINGTALK_WEBHOOK_URL:
        raise SendError("Integrasi DingTalk belum diatur.")
    headers = {"Content-Type": "application/json", "Idempotency-Key": payload["claim_no"]}
    if Config.DINGTALK_WEBHOOK_TOKEN:
        headers["X-PVS-Token"] = Config.DINGTALK_WEBHOOK_TOKEN
    try:
        r = requests.post(Config.DINGTALK_WEBHOOK_URL, json=payload, headers=headers, timeout=60)
    except requests.RequestException as e:
        log.error("dingtalk webhook network error claim=%s: %s", payload["claim_no"], e)
        raise SendError("Tidak bisa terhubung ke n8n. Coba lagi.")
    if r.status_code >= 300:
        log.error("dingtalk webhook http %s claim=%s body=%s", r.status_code, payload["claim_no"], r.text[:500])
        raise SendError("n8n menolak pengiriman. Coba lagi atau hubungi admin.")
    ref = None
    try:
        body = r.json()
        if isinstance(body, list) and body:
            body = body[0]
        if isinstance(body, dict):
            if body.get("ok") is False:
                log.error("dingtalk webhook returned error claim=%s body=%s", payload["claim_no"], body)
                raise SendError((body.get("message") or "DingTalk menolak pengiriman.")[:200])
            ref = body.get("instance_id") or body.get("process_instance_id") or body.get("ref")
    except ValueError:
        pass
    log.info("dingtalk sent claim=%s ref=%s", payload["claim_no"], ref)
    return ref