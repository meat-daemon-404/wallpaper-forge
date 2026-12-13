from __future__ import annotations

import io
import os
from contextlib import nullcontext, suppress
from pathlib import Path

from PIL import Image

from core.safeio import staged_dst

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
_QUALITY_EXTS = {".jpg", ".jpeg", ".webp"}


class ImageOpError(Exception):
    pass


class _CheckedWriter(io.BufferedWriter):
    def fileno(self) -> int:
        # Pillow's native fd path can silently accept a short write (JPEG/BMP).
        # Keep it on the buffered write path, which retries or raises on flush.
        raise io.UnsupportedOperation("use buffered writes")


def _save_image(
    im: Image.Image, src: Path, dst: Path, *, exclusive: bool = False, **options
) -> None:
    # A planned output can be claimed while the task is queued. Never infer
    # overwrite permission from the destination's existence at worker time.
    with nullcontext(dst) if exclusive else staged_dst(src, dst) as target:
        if target != dst:
            with _CheckedWriter(io.FileIO(target, "wb")) as stream:
                im.save(stream, **options)
            return

        try:
            raw = io.FileIO(dst, "xb")
        except FileExistsError as exc:
            raise ImageOpError(
                f"目标文件已存在，未覆盖：{dst.name}。请重新提交以分配新名称。"
            ) from exc
        with raw:
            owned = os.fstat(raw.fileno())
            try:
                with _CheckedWriter(raw) as stream:
                    im.save(stream, **options)
            except BaseException:
                # A different job may already have replaced our failed output.
                with suppress(OSError):
                    if os.path.samestat(owned, dst.lstat()):
                        dst.unlink()
                raise


def _open_rgba(src: Path) -> Image.Image:
    try:
        im = Image.open(src)
        im.load()
    except Exception as e:
        raise ImageOpError(f"无法读取图片: {src.name}（{e}）") from e
    return im


def convert_image(
    src: Path,
    dst: Path,
    *,
    max_width: int | None = None,
    quality: int = 90,
    exclusive: bool = False,
) -> Path:
    ext = dst.suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in IMAGE_EXTS:
        raise ImageOpError(f"不支持的输出格式: {dst.suffix}")
    im = _open_rgba(src)
    if max_width and max_width > 0 and im.width > max_width:
        ratio = max_width / im.width
        im = im.resize((max_width, max(1, round(im.height * ratio))), Image.Resampling.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_kw: dict = {}
    if ext in _QUALITY_EXTS:
        save_kw["quality"] = max(1, min(100, quality))
        save_kw["optimize"] = True
    if ext in {".jpg", ".jpeg"} and im.mode in {"RGBA", "P", "LA"}:
        im = im.convert("RGB")
    fmt = Image.registered_extensions().get(ext)
    try:
        _save_image(im, src, dst, exclusive=exclusive, format=fmt, **save_kw)
    except ImageOpError:
        raise
    except Exception as e:
        raise ImageOpError(f"保存失败: {dst.name}（{e}）") from e
    return dst
