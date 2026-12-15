from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

from core.image_ops import ImageOpError, _open_rgba, _save_image

_POSITIONS = {
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "center",
}


def _paste_pos(
    canvas_w: int,
    canvas_h: int,
    mark_w: int,
    mark_h: int,
    position: str,
    margin: int,
) -> tuple[int, int]:
    if position not in _POSITIONS:
        raise ImageOpError(f"未知水印位置: {position}")
    if position == "top_left":
        return margin, margin
    if position == "top_right":
        return canvas_w - mark_w - margin, margin
    if position == "bottom_left":
        return margin, canvas_h - mark_h - margin
    if position == "bottom_right":
        return canvas_w - mark_w - margin, canvas_h - mark_h - margin
    return (canvas_w - mark_w) // 2, (canvas_h - mark_h) // 2


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for name in ("arial.ttf", "msyh.ttc", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def crop_image(
    src: Path, dst: Path, box: tuple[int, int, int, int], *, exclusive: bool = False
) -> Path:
    im = _open_rgba(src)
    left, top, right, bottom = box
    if not (0 <= left < right <= im.width and 0 <= top < bottom <= im.height):
        raise ImageOpError(f"裁剪区域无效: 必须在 0..{im.width} × 0..{im.height} 范围内")
    out = im.crop((left, top, right, bottom))
    dst.parent.mkdir(parents=True, exist_ok=True)
    fmt = Image.registered_extensions().get(dst.suffix.lower())
    _save_image(out, src, dst, exclusive=exclusive, format=fmt)
    return dst


def _uses_jpeg(*paths: Path) -> bool:
    formats = Image.registered_extensions()
    return any(formats.get(p.suffix.lower()) == "JPEG" for p in paths)


def _profile_rgba(im: Image.Image, base: Image.Image | None = None) -> Image.Image:
    """Keep a tagged RGB canvas in its own space. Otherwise work in sRGB."""
    target = base.info.get("icc_profile") if base is not None else None
    if "icc_profile" not in im.info and target is None:
        return im.convert("RGBA")

    try:
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        source = srgb
        mode = "RGB"
        if "icc_profile" in im.info:
            data = im.info["icc_profile"]
            if not data or int.from_bytes(data[:4]) != len(data):
                raise ValueError("incomplete ICC profile")
            source = ImageCms.ImageCmsProfile(BytesIO(data))
            if source.profile.device_class not in {"scnr", "mntr", "prtr", "spac"}:
                raise ValueError("not an image profile")
            if im.mode in {"L", "LA", "1"}:
                mode = "L"
            elif im.mode == "CMYK":
                mode = "CMYK"
            elif im.mode not in {"RGB", "RGBA", "P"}:
                raise ValueError("unsupported image mode")
            if mode == "RGB" and (base is None or data == target):
                # Check it can actually describe RGB pixels, but avoid a lossy round trip.
                ImageCms.buildTransform(source, srgb, "RGB", "RGB")
                return im.convert("RGBA")

        # Keep gray/CMYK samples in their native mode until LittleCMS has read them.
        # Untagged inputs use Pillow's usual RGB conversion and are treated as sRGB.
        dest = ImageCms.ImageCmsProfile(BytesIO(target)) if target else srgb
        if im.mode == "P":
            im = im.convert("RGBA")  # expand palette transparency before color conversion
        pixels = im if im.mode == mode else im.convert(mode)
        rgb = ImageCms.buildTransform(source, dest, mode, "RGB").apply(pixels)
        if "A" in im.getbands() or "transparency" in im.info:
            rgb.putalpha(im.convert("RGBA").getchannel("A"))
            return rgb
        return rgb.convert("RGBA")
    except (ImportError, OSError, TypeError, ValueError, ImageCms.PyCMSError) as exc:
        raise ImageOpError("无法应用图片的 ICC 色彩配置，请先转换为 sRGB 再添加水印") from exc


def _watermark_input(
    path: Path, dst: Path, *, jpeg: bool, base: Image.Image | None = None
) -> Image.Image:
    with _open_rgba(path) as im:
        if dst.exists() and path.samefile(dst):
            if base is not None:
                raise ImageOpError("水印输出会覆盖水印图片，请选择不同的输出目录")
            if getattr(im, "is_animated", False):
                raise ImageOpError("水印只导出静态图，未覆盖多帧原件，请选择不同的输出目录")
        # Layout and scaling use the displayed dimensions of both canvas and logo.
        ImageOps.exif_transpose(im, in_place=True)
        return _profile_rgba(im, base) if jpeg else im.convert("RGBA")


def _save_watermark(out: Image.Image, src: Path, dst: Path, *, exclusive: bool) -> Path:
    fmt = Image.registered_extensions().get(dst.suffix.lower())
    options = {}
    if fmt == "JPEG":
        # Only discard alpha after blending, and never flatten a transparent result.
        if out.getchannel("A").getextrema() != (255, 255):
            raise ImageOpError("JPEG 不支持透明背景，请使用 PNG 保存水印图片")
        out = out.convert("RGB")
        # Never copy EXIF, GPS, XMP or comments from the original.
        options["icc_profile"] = out.info.get("icc_profile")
        out.info.clear()
    dst.parent.mkdir(parents=True, exist_ok=True)
    _save_image(out, src, dst, exclusive=exclusive, format=fmt, **options)
    return dst


def add_text_watermark(
    src: Path,
    dst: Path,
    *,
    text: str,
    exclusive: bool = False,
    font_size: int = 32,
    color: tuple[int, int, int, int] = (255, 255, 255, 180),
    position: str = "bottom_right",
    margin: int = 16,
) -> Path:
    if not text:
        raise ImageOpError("水印文字不能为空")
    jpeg = _uses_jpeg(src, dst)
    base = _watermark_input(src, dst, jpeg=jpeg)
    if jpeg and "icc_profile" in base.info:
        swatch = _profile_rgba(Image.new("RGBA", (1, 1), color), base)
        r, g, b, a = swatch.tobytes()
        color = r, g, b, a
    font = _load_font(font_size)
    bbox = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), text, font=font)
    tw, th = int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    x, y = _paste_pos(base.width, base.height, tw, th, position, margin)
    draw = ImageDraw.Draw(layer)
    draw.text((x - bbox[0], y - bbox[1]), text, font=font, fill=color)
    out = Image.alpha_composite(base, layer)
    return _save_watermark(out, src, dst, exclusive=exclusive)


def add_image_watermark(
    src: Path,
    dst: Path,
    *,
    mark: Path,
    exclusive: bool = False,
    scale: float = 0.2,
    position: str = "bottom_right",
    margin: int = 16,
    opacity: float = 0.8,
) -> Path:
    if not 0.05 <= scale <= 1.0:
        raise ImageOpError("水印缩放比例需在 0.05–1.0 之间")
    if not 0.0 <= opacity <= 1.0:
        raise ImageOpError("透明度需在 0–1 之间")
    jpeg = _uses_jpeg(src, dst, mark)
    base = _watermark_input(src, dst, jpeg=jpeg)
    mark_im = _watermark_input(mark, dst, jpeg=jpeg, base=base)
    mw = max(1, round(base.width * scale))
    mh = max(1, round(mark_im.height * (mw / mark_im.width)))
    mark_im = mark_im.resize((mw, mh), Image.Resampling.LANCZOS)
    if opacity < 1.0:
        alpha = mark_im.getchannel("A").point(lambda a: int(a * opacity))
        mark_im.putalpha(alpha)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    x, y = _paste_pos(base.width, base.height, mw, mh, position, margin)
    # The adjusted alpha is already in mark_im; using it as a paste mask applies it twice.
    layer.paste(mark_im, (x, y))
    out = Image.alpha_composite(base, layer)
    return _save_watermark(out, src, dst, exclusive=exclusive)
