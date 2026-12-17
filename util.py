import hashlib
import hmac
import json
import re
import time
from datetime import date, datetime
from decimal import Decimal

from config import TZ, Config

CATEGORIES = {
    "etoll": "E-Toll",
    "bbm": "BBM",
    "makan": "Makan",
    "parkir": "Parkir",
    "hotel": "Hotel",
    "transport": "Transport",
    "lainnya": "Lainnya",
}

STATUS_SALES = {
    "draft": "Draft",
    "menunggu_atasan": "Menunggu atasan",
    "revisi": "Perlu revisi",
    "menunggu_kasir": "Dicek kasir",
    "siap_kirim": "Dicek kasir",
    "mengirim": "Dicek kasir",
    "gagal_kirim": "Dicek kasir",
    "terkirim": "Selesai",
    "ditolak": "Ditolak",
}

STATUS_STAFF = {
    "draft": "Draft",
    "menunggu_atasan": "Menunggu atasan",
    "revisi": "Revisi",
    "menunggu_kasir": "Perlu dicek",
    "siap_kirim": "Siap kirim",
    "mengirim": "Mengirim",
    "gagal_kirim": "Gagal kirim",
    "terkirim": "Terkirim",
    "ditolak": "Ditolak",
}

STATUS_TONE = {
    "draft": "muted",
    "menunggu_atasan": "amber",
    "revisi": "red",
    "menunggu_kasir": "blue",
    "siap_kirim": "blue",
    "mengirim": "blue",
    "gagal_kirim": "red",
    "terkirim": "green",
    "ditolak": "red",
}

EDITABLE = ("draft", "revisi")


def now():
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)


def _default(o):
    if isinstance(o, datetime):
        return o.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(o, date):
        return o.strftime("%Y-%m-%d")
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, bytes):
        return o.decode("utf-8", "ignore")
    raise TypeError(type(o))


def dumps(o):
    return json.dumps(o, default=_default, ensure_ascii=False)


def plain(o):
    return json.loads(dumps(o))


def norm_text(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())[:150]


def norm_no(s):
    v = re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    v = v.lstrip("0")
    return v[:80] or None


def parse_dt(s):
    if not s:
        return None
    if isinstance(s, datetime):
        return s
    s = str(s).strip().replace("T", " ")
    fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y %H:%M", "%d-%m-%Y")
    for cand in (s, s[:19], s[:16], s[:10]):
        for fmt in fmts:
            try:
                return datetime.strptime(cand, fmt)
            except ValueError:
                continue
    return None


def parse_amount(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(round(float(v), 2)))
    s = re.sub(r"[^0-9,.-]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.split(".")[1]) == 3):
        s = s.replace(".", "")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", "") if len(parts[-1]) == 3 else s.replace(",", ".")
    try:
        return Decimal(str(round(float(s), 2)))
    except ValueError:
        return None


def rupiah(n):
    try:
        v = int(round(float(n or 0)))
    except (TypeError, ValueError):
        v = 0
    return "Rp " + f"{v:,}".replace(",", ".")


BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def tgl(d, with_time=True):
    if not d:
        return "-"
    if isinstance(d, str):
        d = parse_dt(d)
        if not d:
            return "-"
    s = f"{d.day} {BULAN[d.month - 1]} {d.year}"
    if with_time and isinstance(d, datetime) and (d.hour or d.minute):
        s += f", {d.hour:02d}.{d.minute:02d}"
    return s


def sign_receipt(rid, days=14):
    exp = int(time.time()) + days * 86400
    sig = hmac.new(Config.SECRET_KEY.encode(), f"{rid}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{Config.PUBLIC_BASE_URL}/public/r/{rid}?e={exp}&s={sig}"


def verify_receipt_sig(rid, exp, sig):
    try:
        exp = int(exp)
    except (TypeError, ValueError):
        return False
    if exp < time.time():
        return False
    good = hmac.new(Config.SECRET_KEY.encode(), f"{rid}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(good, sig or "")


def initials(name):
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    return ((parts[0][0] if parts else "?") + (parts[1][0] if len(parts) > 1 else "")).upper()


def audit(d, user_id, action, entity, entity_id=None, detail=None):
    try:
        d.insert(
            "INSERT INTO audit_log (user_id, action, entity, entity_id, detail) VALUES (%s,%s,%s,%s,%s)",
            (user_id, action, entity, entity_id, dumps(detail) if detail is not None else None),
        )
    except Exception:
        pass