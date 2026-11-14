"""讀取照片 (JPG / HEIC / RAW)。對來源檔案只做唯讀 'rb' 一次性讀取, 不會寫入 NAS。"""
import io
import os
import re
from datetime import datetime

import pillow_heif
from PIL import Image, ImageOps

try:
    import rawpy
except ImportError:  # pragma: no cover
    rawpy = None

pillow_heif.register_heif_opener()

JPG_EXT = {".jpg", ".jpeg"}
HEIC_EXT = {".heic", ".heif"}
RAW_EXT = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf", ".pef", ".srw"}
PHOTO_EXT = JPG_EXT | HEIC_EXT | RAW_EXT


def is_photo(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in PHOTO_EXT


def is_raw(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in RAW_EXT


def is_hidden_dir(name: str) -> bool:
    # 跳過 Synology 的 @eaDir (系統縮圖)、#recycle (資源回收筒) 與隱藏資料夾
    return name.startswith((".", "@", "#", "$"))


_NAME_TS = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[-_. T]?(\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")


def _to_ts(val) -> float | None:
    try:
        s = str(val).strip()[:19]
        if not s or s.startswith("0000"):
            return None
        return datetime.strptime(s, "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:
        return None


def time_from_filename(path: str) -> float | None:
    """從檔名取得拍攝時間, 例如 IMG_20141224_181122.jpg / 2014-12-24 18.11.22.jpg"""
    m = _NAME_TS.search(os.path.basename(path))
    if not m:
        return None
    try:
        y, mo, d, h, mi, s = (int(x) for x in m.groups())
        return datetime(y, mo, d, h, mi, s).timestamp()
    except ValueError:
        return None


def _parse_exif_time(exif, path: str) -> float | None:
    """拍攝時間優先順序: EXIF 原始拍攝 > EXIF 數位化 > 檔名 > EXIF 修改時間。
    (EXIF 修改時間 306 常被編輯軟體改成處理當天, 不可靠, 所以放最後)"""
    try:
        sub = exif.get_ifd(0x8769)
        for tag in (36867, 36868):
            t = _to_ts(sub.get(tag))
            if t:
                return t
    except Exception:
        pass
    t = time_from_filename(path)
    if t:
        return t
    return _to_ts(exif.get(306))


def load_for_analysis(path: str, max_edge: int) -> dict:
    """回傳 {'img': RGB PIL 縮圖, 'orig_long_edge': int, 'ts': float|None}"""
    with open(path, "rb") as f:  # 唯讀, 一次順序讀完 (對 NAS 最友善)
        data = f.read()
    ext = os.path.splitext(path)[1].lower()

    if ext in RAW_EXT:
        if rawpy is None:
            raise RuntimeError("未安裝 rawpy, 無法讀取 RAW")
        with rawpy.imread(io.BytesIO(data)) as raw:
            full_long = max(raw.sizes.raw_width, raw.sizes.raw_height)
            try:
                t = raw.extract_thumb()
                if t.format == rawpy.ThumbFormat.JPEG:
                    img = Image.open(io.BytesIO(t.data))
                else:
                    img = Image.fromarray(t.data)
                small = max(img.size) < 1000
            except Exception:
                img, small = None, True
            if small:  # 內嵌預覽太小, 改用半尺寸解碼
                rgb = raw.postprocess(use_camera_wb=True, half_size=True)
                img = Image.fromarray(rgb)
        orig_long = full_long
    else:
        img = Image.open(io.BytesIO(data))
        orig_long = max(img.size)

    try:
        ts = _parse_exif_time(img.getexif(), path)
    except Exception:
        ts = time_from_filename(path)

    if img.format == "JPEG":
        img.draft("RGB", (max_edge * 2, max_edge * 2))  # JPEG 縮小解碼, 很快
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    img.thumbnail((max_edge, max_edge), Image.LANCZOS)
    return {"img": img, "orig_long_edge": orig_long, "ts": ts}
