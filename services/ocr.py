import base64
import json
import logging
import time

import requests

from config import Config

log = logging.getLogger("pvs.ocr")

NUM = {"type": ["number", "null"]}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "is_receipt", "category", "merchant", "title", "receipt_no", "receipt_no_sure", "trx_code",
        "trx_datetime", "amount", "handwritten", "edited_suspect", "quality", "fuel", "etoll", "notes",
    ],
    "properties": {
        "is_receipt": {"type": "boolean"},
        "category": {"type": "string", "enum": ["etoll", "bbm", "makan", "parkir", "hotel", "transport", "lainnya"]},
        "merchant": {"type": "string"},
        "title": {"type": "string"},
        "receipt_no": {"type": "string"},
        "receipt_no_sure": {"type": "boolean"},
        "trx_code": {"type": "string"},
        "trx_datetime": {"type": "string"},
        "amount": NUM,
        "handwritten": {"type": "boolean"},
        "edited_suspect": {"type": "boolean"},
        "quality": {"type": "number"},
        "fuel": {
            "type": "object",
            "additionalProperties": False,
            "required": ["liters", "price_per_liter", "product", "plate"],
            "properties": {"liters": NUM, "price_per_liter": NUM, "product": {"type": "string"}, "plate": {"type": "string"}},
        },
        "etoll": {
            "type": "object",
            "additionalProperties": False,
            "required": ["card_no", "rows", "segments"],
            "properties": {
                "card_no": {"type": "string"},
                "rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["datetime", "gate", "kind", "amount", "balance"],
                        "properties": {
                            "datetime": {"type": "string"},
                            "gate": {"type": "string"},
                            "kind": {"type": "string", "enum": ["masuk", "keluar", "transaksi", "topup"]},
                            "amount": NUM,
                            "balance": NUM,
                        },
                    },
                },
                "segments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["from_gate", "to_gate", "min_minutes"],
                        "properties": {"from_gate": {"type": "string"}, "to_gate": {"type": "string"}, "min_minutes": NUM},
                    },
                },
            },
        },
        "notes": {"type": "string"},
    },
}

PROMPT = """Kamu adalah auditor finance Indonesia yang membaca foto bukti pengeluaran perjalanan dinas sales (struk/nota/e-toll/screenshot aplikasi).
Baca SEMUA teks di foto dengan teliti lalu isi JSON sesuai schema. Jangan mengarang. Kalau tidak terbaca, isi string kosong "" atau null.

ATURAN UMUM
- is_receipt: true hanya jika foto adalah bukti transaksi (struk, nota, kuitansi, tiket, bukti e-toll, screenshot riwayat kartu/aplikasi pembayaran, invoice hotel). Foto selfie, pemandangan, dokumen lain = false.
- category: etoll (tol/e-toll/e-money/flazz/brizzi/tapcash untuk tol), bbm (SPBU, Pertamina, Shell, BP, Vivo, solar, pertalite, pertamax), makan (restoran, kafe, warung, minuman, GoFood/GrabFood), parkir, hotel (penginapan), transport (taksi, ojek online, kereta, pesawat, travel, bus, kapal), lainnya.
- merchant: nama toko/SPBU/restoran/operator tol persis seperti tertulis (contoh "SPBU 34.171.02", "Solaria Grand Indonesia", "Jasa Marga").
- title: label singkat & jelas maks 40 karakter dalam bahasa Indonesia, format "<Jenis> <Merchant/lokasi>". Contoh: "Makan Solaria", "BBM Pertamax SPBU 34.171.02", "Tol Cikunir - Cikampek", "Parkir Mall Kelapa Gading".
- receipt_no: HANYA nomor yang unik untuk TRANSAKSI INI, yaitu nomor yang akan berbeda di setiap struk dari toko yang sama. Contoh label: "No. Transaksi", "No. Trans", "Trans No", "No. Struk", "No. Nota", "Receipt No", "Bill No", "Invoice No", "Order ID", "ID Transaksi", "No. Ref". Salin apa adanya tanpa label.
  BUKAN receipt_no (jangan pernah diisi dengan ini): nomor SPBU/pom bensin (format XX.XXX.XX atau XX.XXX.XXX, contoh 34.171.02), kode/nomor toko atau cabang, NPWP, nomor telepon, ID/nama kasir, nomor pompa/nozzle, nomor shift saja, nomor meja, nomor plat kendaraan, nomor kartu, kode produk, tanggal/jam.
  Struk BBM Pertamina/Shell/BP/Vivo: nomor SPBU di bagian atas BUKAN nomor struk. Ambil "No. Trans"/"No. Transaksi"/"Trans. No" (biasanya berupa angka panjang di dekat Shift/Waktu). Kalau tidak ada nomor transaksi yang jelas, kosongkan.
  Kalau ragu sedikit pun nomor itu unik per transaksi, isi "" (kosong). Lebih baik kosong daripada salah.
- receipt_no_sure: true hanya kalau kamu yakin receipt_no adalah nomor unik transaksi sesuai aturan di atas. false kalau ragu atau receipt_no kosong.
- trx_code: kode unik transaksi lain bila ada (approval code, RRN, trace no, kode booking, ID transaksi QRIS/EDC). Aturan sama seperti receipt_no: jangan isi nomor SPBU, toko, kasir, pompa, atau kartu. Kalau ragu, kosongkan.
- trx_datetime: waktu transaksi format "YYYY-MM-DD HH:MM" (24 jam). Format tanggal Indonesia biasanya DD/MM/YYYY atau DD-MM-YY. Kalau hanya ada tanggal, isi "YYYY-MM-DD". Untuk e-toll isi waktu transaksi PERTAMA.
- amount: total yang BENAR-BENAR DIBAYAR dalam Rupiah (grand total setelah pajak, service, diskon). Bukan subtotal, bukan uang tunai yang diberikan, bukan kembalian. Format Indonesia: titik = pemisah ribuan, koma = desimal ("Rp 56.050" = 56050, "1.250.000,00" = 1250000). Untuk e-toll: jumlah semua tarif tol yang ada di foto (bukan saldo, bukan top up).
- handwritten: true bila nota tulisan tangan / kuitansi manual.
- edited_suspect: true bila ada tanda foto diedit/ditimpa (font angka beda, angka tidak sejajar, bekas coretan, screenshot terpotong aneh, angka total tidak cocok dengan rincian).
- quality: 0 sampai 1, seberapa jelas foto terbaca (1 = sangat jelas).
- notes: catatan singkat untuk kasir bila ada kejanggalan (misal "total tidak sama dengan jumlah item", "tanggal tidak terbaca", "struk terpotong"). Kosongkan bila normal.

BBM (fuel): isi liters, price_per_liter, product (Pertalite/Pertamax/Solar/Dexlite/dll), plate (nopol bila tercetak). Selain BBM isi null/"".

E-TOLL (etoll): untuk kategori etoll, isi card_no (nomor kartu, boleh sebagian/masked) dan rows = SETIAP baris transaksi yang terlihat, urut sesuai yang tertera:
- datetime "YYYY-MM-DD HH:MM" (atau "YYYY-MM-DD HH:MM:SS" bila ada detik),
- gate = nama gerbang tol persis (contoh "GT Cikunir 2", "Cikampek Utama"),
- kind = masuk / keluar / transaksi (tol sistem terbuka, satu kali bayar) / topup,
- amount = tarif baris itu (positif), balance = saldo setelah transaksi bila ada.
segments: untuk SETIAP pasangan baris berurutan dengan gerbang berbeda, isi from_gate, to_gate, dan min_minutes = perkiraan waktu tempuh MINIMAL realistis (mobil kecepatan tinggi ~100 km/jam tanpa macet) antara dua gerbang itu berdasarkan pengetahuanmu tentang jaringan tol Indonesia. Bila tidak tahu jaraknya, isi null.
Bila bukan e-toll: card_no "", rows [], segments []."""


class OcrError(Exception):
    pass


def extract(image_path):
    if not Config.OPENAI_API_KEY:
        raise OcrError("Pembacaan otomatis belum aktif. Isi manual.")
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    body = {
        "model": Config.OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Baca bukti pengeluaran ini."},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                ],
            },
        ],
        "response_format": {"type": "json_schema", "json_schema": {"name": "receipt", "strict": True, "schema": SCHEMA}},
    }
    headers = {"Authorization": f"Bearer {Config.OPENAI_API_KEY}", "Content-Type": "application/json"}
    last = None
    t0 = time.monotonic()
    for attempt in range(3):
        try:
            r = requests.post(f"{Config.OPENAI_BASE_URL}/chat/completions", json=body, headers=headers, timeout=Config.OPENAI_TIMEOUT)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                log.warning("openai retry %s: %s", attempt + 1, last)
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code != 200:
                log.error("openai error %s: %s", r.status_code, r.text[:500])
                raise OcrError("Gagal membaca struk. Isi manual.")
            msg = r.json()["choices"][0]["message"]
            if msg.get("refusal"):
                raise OcrError("Struk tidak bisa dibaca. Isi manual.")
            data = json.loads(msg["content"])
            return data, int((time.monotonic() - t0) * 1000)
        except requests.RequestException as e:
            last = str(e)
            log.warning("openai network retry %s: %s", attempt + 1, e)
            time.sleep(1.5 * (attempt + 1))
        except (KeyError, ValueError) as e:
            log.error("openai parse error: %s", e)
            raise OcrError("Gagal membaca struk. Isi manual.")
    log.error("openai failed after retries: %s", last)
    raise OcrError("Server pembaca struk sibuk. Isi manual atau coba lagi.")