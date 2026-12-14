from __future__ import annotations

from pathlib import Path

from PIL import Image

from core.safeio import staged_dst

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
_QUALITY_EXTS = {".jpg", ".jpeg", ".webp"}


class ImageOpError(Exception):
    pass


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
) -> Path:
    ext = dst.suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in IMAGE_EXTS:
        raise ImageOpError(f"不支持的输出格式: {dst.suffix}")
    im = _open_rgba(src)
    # Resizing discards the frame sequence, so check the original image first.
    if getattr(im, "is_animated", False) and dst.exists() and src.samefile(dst):
        im.close()
        raise ImageOpError("图片转换只导出静态图，未覆盖动图原件。请取消勾选覆盖或另选目录")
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
        with staged_dst(src, dst) as target:
            im.save(target, format=fmt, **save_kw)
    except ImageOpError:
        raise
    except Exception as e:
        raise ImageOpError(f"保存失败: {dst.name}（{e}）") from e
    return dst
