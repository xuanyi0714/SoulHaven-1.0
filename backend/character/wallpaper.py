"""单会话手机壁纸校验与原子保存（PNG/JPEG/WebP 静态图转 PNG）。"""

from __future__ import annotations

import hashlib
import os
import tempfile
import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from backend.chat.session import read_info, session_path

MAX_WALLPAPER_BYTES = 10 * 1024 * 1024
MAX_WALLPAPER_PIXELS = 25_000_000
ALLOWED_WALLPAPER_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})


def wallpaper_path(english_name: str, session_id: str = "default") -> Path:
    from backend.llms.llms_main import CHARACTERS_DIR

    directory = session_path(CHARACTERS_DIR, english_name, session_id)
    read_info(directory / "info.json")
    path = directory / "phone" / "wallpaper.png"
    if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("手机壁纸路径无效")
    return path


def prepare_wallpaper(raw_bytes: bytes) -> bytes:
    """解码并验证静态 PNG/JPEG/WebP，转为去元数据的 PNG 字节。"""
    if not raw_bytes:
        raise ValueError("壁纸文件不能为空")
    if len(raw_bytes) > MAX_WALLPAPER_BYTES:
        raise ValueError("手机壁纸不能超过 10MB")
    if raw_bytes[:6] in (b"GIF87a", b"GIF89a"):
        raise ValueError("手机壁纸仅支持 PNG / JPEG / WebP 静态图")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw_bytes)) as source:
                if source.format not in ALLOWED_WALLPAPER_FORMATS:
                    raise ValueError("手机壁纸仅支持 PNG / JPEG / WebP 静态图")
                if getattr(source, "is_animated", False) or getattr(source, "n_frames", 1) > 1:
                    raise ValueError("手机壁纸仅支持静态图，不支持动图")
                if source.width <= 0 or source.height <= 0 or source.width * source.height > MAX_WALLPAPER_PIXELS:
                    raise ValueError("手机壁纸像素超过 2500 万限制，请缩小后重试")
                source.verify()
            with Image.open(BytesIO(raw_bytes)) as source:
                source.load()
                if getattr(source, "is_animated", False) or getattr(source, "n_frames", 1) > 1:
                    raise ValueError("手机壁纸仅支持静态图，不支持动图")
                with ImageOps.exif_transpose(source) as oriented:
                    mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
                    pixels = oriented.convert(mode)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("手机壁纸像素过多，请缩小后重试") from exc
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, EOFError) as exc:
        raise ValueError("手机壁纸损坏或无法解码，请选择有效的 PNG / JPEG / WebP 静态图") from exc

    with pixels:
        pixels.info.clear()
        output = BytesIO()
        pixels.save(output, format="PNG")
        return output.getvalue()


def save_wallpaper(session, raw_bytes: bytes) -> str:
    """先完整验证与转码，再原子替换本会话 phone/wallpaper.png。"""
    png_bytes = prepare_wallpaper(raw_bytes)
    version = hashlib.sha256(png_bytes).hexdigest()[:16]
    with session.operation_lock:
        path = wallpaper_path(session.english_name, session.session_id)
        path.parent.mkdir(exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=".wallpaper-", suffix=".tmp", delete=False
            ) as tmp:
                temp_path = Path(tmp.name)
                tmp.write(png_bytes)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    return version


def delete_wallpaper(session) -> None:
    with session.operation_lock:
        path = wallpaper_path(session.english_name, session.session_id)
        path.unlink(missing_ok=True)
