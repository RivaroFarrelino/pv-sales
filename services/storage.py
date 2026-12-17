import hashlib
import io
import logging
import os
import uuid

from PIL import Image, ImageOps

from config import Config
from util import now

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:
    pass

log = logging.getLogger("pvs.storage")
Image.MAX_IMAGE_PIXELS = 80_000_000


class BadImage(Exception):
    pass


def dhash(img):
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
    return bits


def dhash256(img):
    g = img.convert("L").resize((17, 16), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for row in range(16):
        for col in range(16):
            bits = (bits << 1) | (1 if px[row * 17 + col] > px[row * 17 + col + 1] else 0)
    return f"{bits:064x}"


def hamming_hex(a, b):
    if not a or not b:
        return 256
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _to_rgb(img):
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def save_image(raw):
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as e:
        log.info("bad image: %s", e)
        raise BadImage("Format foto tidak didukung. Coba foto ulang.")
    img = _to_rgb(ImageOps.exif_transpose(img))
    if min(img.size) < 200:
        raise BadImage("Foto terlalu kecil. Coba foto lebih dekat.")
    img.thumbnail((1600, 1600), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    data = buf.getvalue()
    sub = now().strftime("%Y/%m")
    name = uuid.uuid4().hex
    folder = os.path.join(Config.UPLOAD_DIR, sub)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".jpg"), "wb") as f:
        f.write(data)
    th = img.copy()
    th.thumbnail((520, 520), Image.LANCZOS)
    th.save(os.path.join(folder, name + "_t.jpg"), "JPEG", quality=80)
    return {
        "file_name": f"{sub}/{name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "dhash": dhash(img),
        "phash": dhash256(img),
        "width": img.width,
        "height": img.height,
    }


def path_for(file_name, thumb=False):
    return os.path.join(Config.UPLOAD_DIR, file_name + ("_t.jpg" if thumb else ".jpg"))