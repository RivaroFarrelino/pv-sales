import os
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jakarta")


def env(name, default=None):
    v = os.environ.get(name)
    return default if v is None or v.strip() == "" else v.strip()


class Config:
    SECRET_KEY = env("SECRET_KEY", "dev-secret-change-me")
    DB_HOST = env("DB_HOST", "127.0.0.1")
    DB_PORT = int(env("DB_PORT", "3306"))
    DB_USER = env("DB_USER", "pvs")
    DB_PASSWORD = env("DB_PASSWORD", "")
    DB_NAME = env("DB_NAME", "pv_sales")
    UPLOAD_DIR = env("UPLOAD_DIR", "/data/uploads")
    OPENAI_API_KEY = env("OPENAI_API_KEY", "")
    OPENAI_MODEL = env("OPENAI_MODEL", "gpt-4.1-mini")
    OPENAI_BASE_URL = env("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    OPENAI_TIMEOUT = int(env("OPENAI_TIMEOUT", "60"))
    OCR_WORKERS = int(env("OCR_WORKERS", "4"))
    SYNC_TOKEN = env("SYNC_TOKEN", "")
    DINGTALK_WEBHOOK_URL = env("DINGTALK_WEBHOOK_URL", "")
    DINGTALK_WEBHOOK_TOKEN = env("DINGTALK_WEBHOOK_TOKEN", "")
    PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", "https://pvsales.automasiworkflow.com").rstrip("/")
    ADMIN_USERNAME = env("ADMIN_USERNAME", "admin")
    ADMIN_PIN = env("ADMIN_PIN", "")
    MAX_RECEIPT_AGE_DAYS = int(env("MAX_RECEIPT_AGE_DAYS", "60"))
    MAX_RECEIPTS_PER_CLAIM = int(env("MAX_RECEIPTS_PER_CLAIM", "80"))
    MAX_UPLOAD_MB = int(env("MAX_UPLOAD_MB", "15"))
    SESSION_DAYS = int(env("SESSION_DAYS", "30"))
    COOKIE_SECURE = env("COOKIE_SECURE", "1") == "1"
    USE_ATASAN = env("USE_ATASAN", "0") == "1"
    DUP_WINDOW_DAYS = int(env("DUP_WINDOW_DAYS", "400"))