"""Public watermark entry points, including in-place JPEG saves."""

from io import BytesIO
from struct import pack

import pytest
from PIL import Image, ImageChops, ImageCms

from core.annotate import add_image_watermark, add_text_watermark
from core.image_ops import ImageOpError


def _srgb():
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _linear_gray():
    # Synthetic ICC with two tags: D50 media white and a linear gray tone curve.
    header = bytearray(_srgb()[:128])
    header[16:20] = b"GRAY"
    tags = pack(">I4sII4sII", 2, b"wtpt", 156, 20, b"kTRC", 176, 12)
    white = pack(">4s4xiii", b"XYZ ", 63190, 65536, 54061)
    data = header + tags + white + b"curv" + bytes(8)
    data[:4] = len(data).to_bytes(4)
    return bytes(data)


@pytest.mark.parametrize("kind", ["text", "image"])
def test_jpeg_layout_uses_display_orientation_and_only_copies_color(tmp_path, kind):
    src, logo = tmp_path / "photo.jpg", tmp_path / "logo.jpeg"
    exif = Image.Exif()
    exif[274], exif[315] = 6, "private-artist"
    profile = _srgb()
    photo = Image.new("RGB", (192, 128), "black")
    photo.paste("lime", (0, 0, 32, 32))
    photo.save(src, exif=exif, icc_profile=profile, comment=b"private-comment")
    if kind == "text":
        add_text_watermark(src, src, text="ABC", position="top_left")
    else:
        Image.new("RGB", (48, 24), "red").save(logo, exif=exif, icc_profile=profile)
        add_image_watermark(src, src, mark=logo, position="top_left", scale=0.25, opacity=1)

    with Image.open(src) as out:
        assert out.size == (128, 192)
        assert out.getpixel((112, 16))[1] > 240
        assert not out.getexif() and "comment" not in out.info
        assert out.info["icc_profile"] == profile
        assert out.crop((16, 16, 88, 64)).getbbox() is not None
        if kind == "image":  # 32 x 64 after rotating the logo, not 32 x 16
            assert out.getpixel((32, 68))[0] > 240


@pytest.mark.parametrize(("alpha", "opacity", "red"), [(128, 1.0, 128), (255, 0.5, 127)])
@pytest.mark.parametrize("suffix", ["jpg", "png"])
def test_red_watermark_uses_alpha_once(tmp_path, alpha, opacity, red, suffix):
    src, mark = tmp_path / "base.jpg", tmp_path / "red.png"
    Image.new("RGB", (128, 96), "black").save(src)
    Image.new("RGBA", (64, 32), (255, 0, 0, alpha)).save(mark)
    dst = add_image_watermark(
        src, tmp_path / f"out.{suffix}", mark=mark, opacity=opacity, position="center", scale=0.5
    )
    expected = Image.new("RGB", (128, 96), "black")
    expected.paste((red, 0, 0), (32, 32, 96, 64))
    with Image.open(dst) as out:
        if suffix == "png":
            assert (
                ImageChops.difference(out, expected.convert("RGBA")).getbbox(alpha_only=False)
                is None
            )
        else:
            encoded = BytesIO()
            expected.save(encoded, "JPEG")
            with Image.open(encoded) as ref:
                assert ImageChops.difference(out, ref).getbbox() is None
            assert abs(out.getpixel((64, 48))[0] - red) <= 3


@pytest.mark.parametrize("gray_logo", [False, True])
def test_linear_gray_profile_is_converted_before_blending(tmp_path, gray_logo):
    src, mark = tmp_path / "photo.jpg", tmp_path / "mark.jpg"
    gray = _linear_gray()
    Image.new("L", (128, 96), 128).save(src, icc_profile=gray)
    if gray_logo:
        Image.new("L", (64, 32), 64).save(mark, icc_profile=gray)
        add_image_watermark(src, src, mark=mark, scale=0.5, opacity=1, position="center")
    else:
        add_text_watermark(src, src, text="sample")
    with Image.open(src) as out:
        assert out.mode == "RGB"
        assert (
            ImageCms.ImageCmsProfile(BytesIO(out.info["icc_profile"])).profile.xcolor_space
            == "RGB "
        )
        assert abs(out.getpixel((8, 8))[0] - 188) <= 2
        if gray_logo:
            assert abs(out.getpixel((64, 48))[0] - 137) <= 2


@pytest.mark.parametrize("mode", ["RGB", "CMYK", "L"])
@pytest.mark.parametrize("bad_logo", [True, False])
def test_unusable_icc_fails_before_in_place_save(tmp_path, mode, bad_logo):
    src, mark = tmp_path / "base.jpg", tmp_path / "mark.jpg"
    Image.new("RGB", (96, 64)).save(src)
    Image.new(mode, (64, 48)).save(
        mark if bad_logo else src, icc_profile=b"broken" if mode == "RGB" else _srgb()
    )
    before = src.read_bytes()
    with pytest.raises(ImageOpError, match="ICC"):
        if bad_logo:
            add_image_watermark(src, src, mark=mark)
        else:
            add_text_watermark(src, src, text="sample")
    assert src.read_bytes() == before
    assert not list(tmp_path.glob("*.part"))


def test_direct_watermark_protects_logo_and_multiframe_original(tmp_path, gif_2f):
    logo = tmp_path / "mark.jpg"
    Image.new("RGB", (32, 24), "red").save(logo)
    before = gif_2f.read_bytes(), logo.read_bytes()
    with pytest.raises(ImageOpError, match="水印图片"):
        add_image_watermark(gif_2f, logo, mark=logo)
    with pytest.raises(ImageOpError, match="多帧"):
        add_text_watermark(gif_2f, gif_2f, text="sample")
    assert before == (gif_2f.read_bytes(), logo.read_bytes())


@pytest.mark.parametrize("mode", ["RGB", "I;16"])
def test_unsupported_icc_class_or_mode_keeps_old_result(tmp_path, mode):
    src, dst = tmp_path / "canvas.png", tmp_path / "out.jpg"
    abstract = ImageCms.ImageCmsProfile(ImageCms.createProfile("XYZ")).tobytes()
    profile = abstract if mode == "RGB" else _linear_gray()
    Image.new(mode, (80, 48)).save(src, icc_profile=profile)
    dst.write_bytes(b"previous")
    with pytest.raises(ImageOpError, match="ICC"):
        add_text_watermark(src, dst, text="sample")
    assert dst.read_bytes() == b"previous"


def test_palette_logo_keeps_per_entry_alpha_during_profile_conversion(tmp_path):
    src, mark = tmp_path / "base.jpg", tmp_path / "indexed.png"
    Image.new("RGB", (128, 96), "black").save(src)
    logo = Image.new("P", (64, 32))
    logo.putpalette([255, 0, 0, 0, 255, 0])
    logo.paste(1, (32, 0, 64, 32))
    logo.save(mark, transparency=bytes([128, 0]), icc_profile=_srgb())
    dst = add_image_watermark(
        src, tmp_path / "out.png", mark=mark, scale=0.5, position="center", opacity=1
    )
    with Image.open(dst) as out:
        assert out.getpixel((48, 48)) == (128, 0, 0, 255)
        assert out.getpixel((80, 48)) == (0, 0, 0, 255)
