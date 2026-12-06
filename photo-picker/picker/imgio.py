"""讀取照片 (JPG / HEIC / RAW) 與影片影格。對來源檔案只做唯讀, 不會寫入 NAS。

索引層禁止解碼影片; 本模組的影片讀取僅供 prep／analyze。
"""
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
DEFAULT_VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi"}

# 內嵌預覽長邊低於此值才退回全幅解碼 (對齊 RAW 既有門檻)
_PREVIEW_MIN_LONG = 1000
# SMB／大檔: 先讀約 1MB 嘗試抽內嵌 JPEG；失敗或太小再全檔讀
_PREFIX_READ_BYTES = 1 * 1024 * 1024


def video_exts(cfg: dict | None = None) -> set[str]:
    if not cfg:
        return set(DEFAULT_VIDEO_EXT)
    raw = (cfg.get("media") or {}).get("video_ext") or list(DEFAULT_VIDEO_EXT)
    return {str(x).lower() if str(x).startswith(".") else f".{str(x).lower()}" for x in raw}


def is_photo(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in PHOTO_EXT


def is_video(name: str, cfg: dict | None = None) -> bool:
    return os.path.splitext(name)[1].lower() in video_exts(cfg)


def is_media(name: str, cfg: dict | None = None) -> bool:
    """照片永遠納入; 影片僅在 media.include_video 時納入。"""
    if is_photo(name):
        return True
    include = bool((cfg or {}).get("media", {}).get("include_video", False))
    return include and is_video(name, cfg)


def is_raw(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in RAW_EXT


def media_kind(path: str, cfg: dict | None = None) -> str:
    return "video" if is_video(path, cfg) else "photo"


def is_hidden_dir(name: str) -> bool:
    # 跳過 Synology 的 @eaDir (系統縮圖)、#recycle (資源回收筒) 與隱藏資料夾
    return name.startswith((".", "@", "#", "$"))


_NAME_TS = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[-_. T]?(\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)"
)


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


def _heic_embedded_preview(data: bytes, max_edge: int) -> tuple[Image.Image | None, int | None]:
    """優先抽取 HEIC 內嵌縮圖。成功且長邊足夠 → (img, full_long); 否則 (None, full_long|None)。"""
    try:
        heif = pillow_heif.open_heif(io.BytesIO(data))
    except Exception:
        return None, None
    try:
        primary = heif[0] if getattr(heif, "__len__", None) and len(heif) else heif
        full_long = max(primary.size) if getattr(primary, "size", None) else None
        thumbs = list((getattr(primary, "info", None) or {}).get("thumbnails") or [])
        best = None
        best_long = -1
        for i in range(len(thumbs)):
            try:
                th = primary.get_thumbnail(i)
                long = max(th.size)
                if long > best_long:
                    best, best_long = th, long
            except Exception:
                continue
        min_long = min(_PREVIEW_MIN_LONG, max(max_edge, 1))
        if best is not None and best_long >= min_long:
            return best.to_pillow(), full_long
        return None, full_long
    except Exception:
        return None, None


def _read_prefix(path: str, n: int = _PREFIX_READ_BYTES) -> tuple[bytes, bool]:
    """先讀約 n bytes。回傳 (data, complete)；complete=True 表示已是整檔。"""
    with open(path, "rb") as f:
        data = f.read(n)
        if len(data) < n:
            return data, True
        # 再 peek 1 byte 判斷是否還有後續（避免對 SMB 再 stat）
        if f.read(1):
            return data, False
        return data, True


def _read_full(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _raw_extract_thumb(raw) -> tuple[Image.Image | None, bool]:
    """既有 extract_thumb 路徑。回傳 (img|None, too_small)。"""
    try:
        t = raw.extract_thumb()
        if t.format == rawpy.ThumbFormat.JPEG:
            img = Image.open(io.BytesIO(t.data))
        else:
            img = Image.fromarray(t.data)
        return img, max(img.size) < _PREVIEW_MIN_LONG
    except Exception:
        return None, True


def load_for_analysis(path: str, max_edge: int, cfg: dict | None = None) -> dict:
    """回傳 {'img': RGB PIL 縮圖, 'orig_long_edge': int, 'ts': float|None, 'decode': 'preview'|'full'}

    RAW／HEIC（prefer_embedded_preview）: 先讀約 1MB 抽內嵌預覽；失敗或太小才全檔讀。
    JPG 等其餘路徑維持整檔讀（不變）。
    """
    ext = os.path.splitext(path)[1].lower()
    prefer_preview = True if cfg is None else bool((cfg.get("media") or {}).get("prefer_embedded_preview", True))
    decode = "full"
    img = None
    orig_long = 0

    if ext in RAW_EXT:
        if rawpy is None:
            raise RuntimeError("未安裝 rawpy, 無法讀取 RAW")
        full_long = None
        data = None
        if prefer_preview:
            prefix, complete = _read_prefix(path)
            try:
                with rawpy.imread(io.BytesIO(prefix)) as raw:
                    full_long = max(raw.sizes.raw_width, raw.sizes.raw_height)
                    thumb, small = _raw_extract_thumb(raw)
                    if thumb is not None and not small:
                        img = thumb
                        decode = "preview"
            except Exception:
                pass
            if decode != "preview":
                data = prefix if complete else _read_full(path)
        else:
            data = _read_full(path)

        if decode != "preview":
            with rawpy.imread(io.BytesIO(data)) as raw:
                if full_long is None:
                    full_long = max(raw.sizes.raw_width, raw.sizes.raw_height)
                small = True
                if prefer_preview:
                    thumb, small = _raw_extract_thumb(raw)
                    if thumb is not None and not small:
                        img = thumb
                        decode = "preview"
                        small = False
                if small:  # 內嵌預覽太小或缺, 改用半尺寸解碼
                    rgb = raw.postprocess(use_camera_wb=True, half_size=True)
                    img = Image.fromarray(rgb)
                    decode = "full"
        orig_long = full_long
    elif ext in HEIC_EXT and prefer_preview:
        prefix, complete = _read_prefix(path)
        preview, full_long = _heic_embedded_preview(prefix, max_edge)
        if preview is not None:
            img = preview
            orig_long = full_long if full_long is not None else max(img.size)
            decode = "preview"
        else:
            data = prefix if complete else _read_full(path)
            if not complete:
                preview, full_long2 = _heic_embedded_preview(data, max_edge)
                if full_long2 is not None:
                    full_long = full_long2
                if preview is not None:
                    img = preview
                    orig_long = full_long if full_long is not None else max(img.size)
                    decode = "preview"
            if img is None:
                img = Image.open(io.BytesIO(data))
                orig_long = full_long if full_long is not None else max(img.size)
                decode = "full"
    else:
        # JPG／JPEG，或 HEIC 且關閉 prefer_embedded_preview：維持整檔讀
        data = _read_full(path)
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
    return {"img": img, "orig_long_edge": orig_long, "ts": ts, "decode": decode}


def load_video_for_analysis(path: str, max_edge: int, cfg: dict | None = None) -> dict:
    """Prep-only 影片取樣。固定 10%/50%/90%（可設）, 硬上限 video_prep_frames。

    回傳與 load_for_analysis 對齊的欄位, 另含 sampled_frames。
    **禁止**在 indexer 呼叫此函式。
    """
    import cv2  # 延遲載入: 索引路徑永不 import OpenCV 解碼
    from PIL import Image as _Image

    media = (cfg or {}).get("media") or {}
    positions = list(media.get("video_sample_positions") or [0.1, 0.5, 0.9])
    max_frames = max(1, int(media.get("video_prep_frames") or 3))
    thumb_at = float(media.get("video_thumb_at") if media.get("video_thumb_at") is not None else 0.5)
    positions = positions[:max_frames]

    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("無法開啟影片")
    try:
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        orig_long = max(width, height) if width and height else 0

        sampled: list[tuple[float, _Image.Image]] = []
        for pos in positions:
            pos = max(0.0, min(1.0, float(pos)))
            ok = False
            frame = None
            if n_frames > 0:
                idx = min(n_frames - 1, max(0, int(round((n_frames - 1) * pos))))
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
            if (not ok or frame is None) and fps > 0:
                # frame count 不可靠時改用時間軸
                duration = (n_frames / fps) if n_frames > 0 and fps > 0 else 0.0
                if duration <= 0:
                    # 未知長度: 略過時間軸, 改順序讀
                    pass
                else:
                    cap.set(cv2.CAP_PROP_POS_MSEC, duration * pos * 1000.0)
                    ok, frame = cap.read()
            if not ok or frame is None:
                continue
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            pil = _Image.fromarray(rgb)
            if not orig_long:
                orig_long = max(pil.size)
            sampled.append((pos, pil))

        if not sampled:
            # 最後手段: 從頭讀最多 max_frames 幀
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            for i in range(max_frames):
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                pil = _Image.fromarray(rgb)
                if not orig_long:
                    orig_long = max(pil.size)
                sampled.append((i / max(1, max_frames - 1), pil))

        if not sampled:
            raise RuntimeError("無法抽取影片影格")

        # 代表縮圖: 最接近 video_thumb_at 的影格
        thumb_pos, thumb_img = min(sampled, key=lambda x: abs(x[0] - thumb_at))
        img = thumb_img.copy()
        img.thumbnail((max_edge, max_edge), _Image.LANCZOS)
        ts = time_from_filename(path)
        return {
            "img": img,
            "orig_long_edge": orig_long or max(img.size),
            "ts": ts,
            "decode": "video_frames",
            "sampled_frames": len(sampled),
            "thumb_pos": thumb_pos,
        }
    finally:
        cap.release()
