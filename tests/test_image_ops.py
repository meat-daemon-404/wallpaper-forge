import pytest
from PIL import Image

from core.annotate import (
    ImageOpError,
    _paste_pos,
    add_image_watermark,
    add_text_watermark,
    crop_image,
)
from core.image_ops import convert_image


def test_png_to_jpg(png_64, tmp_path):
    out = convert_image(png_64, tmp_path / "o.jpg", quality=80)
    im = Image.open(out)
    assert im.format == "JPEG"
    assert im.size == (64, 48)


def test_jpeg_suffix_treated_as_jpg(tmp_path):
    src = tmp_path / "img.png"
    Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(src)
    out = convert_image(src, tmp_path / "o.jpeg")
    im = Image.open(out)
    assert im.format == "JPEG"
    assert im.mode == "RGB"


@pytest.mark.parametrize("ext", ["png", "jpg"])
@pytest.mark.parametrize("limit", [None, 48, 80])
@pytest.mark.parametrize(
    ("orientation", "corners"),
    [
        (None, "RGBY"),
        (1, "RGBY"),
        (2, "GRYB"),
        (3, "YBGR"),
        (4, "BYRG"),
        (5, "RBGY"),
        (6, "BRYG"),
        (7, "YGBR"),
        (8, "GYRB"),
    ],
)
def test_convert_applies_orientation_before_width_limit(tmp_path, ext, limit, orientation, corners):
    # Corner order: top left, top right, bottom left, bottom right.
    colors = {"R": (220, 20, 20), "G": (20, 220, 20), "B": (20, 20, 220), "Y": (220, 220, 20)}
    photo = Image.new("RGB", (96, 64))
    for i, key in enumerate("RGBY"):
        x, y = (i % 2) * 48, (i // 2) * 32
        photo.paste(colors[key], (x, y, x + 48, y + 32))
    src = tmp_path / "photo.jpg"
    if orientation is None:
        photo.save(src, quality=95)
    else:
        exif = Image.Exif()
        exif[274] = orientation
        photo.save(src, quality=95, exif=exif)

    out = convert_image(src, tmp_path / f"result.{ext}", max_width=limit)
    with Image.open(out) as result:
        if orientation and orientation >= 5:
            assert result.size == ((48, 72) if limit == 48 else (64, 96))
        else:
            assert result.size == {None: (96, 64), 48: (48, 32), 80: (80, 53)}[limit]
        assert result.getexif().get(274, 1) == 1
        for i, key in enumerate(corners):
            x = result.width * (1 + 2 * (i % 2)) // 4
            y = result.height * (1 + 2 * (i // 2)) // 4
            assert result.getpixel((x, y)) == pytest.approx(colors[key], abs=10)


def test_quality_clamped_to_1_100(tmp_path):
    src = tmp_path / "img.png"
    Image.new("RGB", (32, 32), (1, 2, 3)).save(src)
    convert_image(src, tmp_path / "lo.jpg", quality=0)
    convert_image(src, tmp_path / "hi.jpg", quality=200)
    assert Image.open(tmp_path / "lo.jpg").format == "JPEG"
    assert Image.open(tmp_path / "hi.jpg").format == "JPEG"


def test_max_width_noop_when_already_narrow(png_64, tmp_path):
    out = convert_image(png_64, tmp_path / "o.png", max_width=128)
    assert Image.open(out).size == (64, 48)


def test_max_width_zero_is_noop(png_64, tmp_path):
    out = convert_image(png_64, tmp_path / "o.png", max_width=0)
    assert Image.open(out).size == (64, 48)


def test_unreadable_source_raises_chinese(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not-a-png")
    try:
        convert_image(bad, tmp_path / "o.jpg")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "无法读取图片" in str(exc)


def test_max_width_downscale(png_64, tmp_path):
    out = convert_image(png_64, tmp_path / "o.png", max_width=32)
    assert Image.open(out).size == (32, 24)


def test_bad_suffix_raises(png_64, tmp_path):
    try:
        convert_image(png_64, tmp_path / "o.xyz")
        raise AssertionError("should raise")
    except ImageOpError:
        pass


def test_crop(png_64, tmp_path):
    out = crop_image(png_64, tmp_path / "c.png", (0, 0, 32, 24))
    assert Image.open(out).size == (32, 24)


def test_crop_out_of_bounds(png_64, tmp_path):
    try:
        crop_image(png_64, tmp_path / "c.png", (0, 0, 999, 999))
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "裁剪区域无效" in str(exc)


def test_crop_empty_box_raises(png_64, tmp_path):
    for box in ((10, 10, 10, 20), (0, 0, 0, 10), (-1, 0, 10, 10), (0, 5, 10, 5)):
        try:
            crop_image(png_64, tmp_path / "c.png", box)
            raise AssertionError(f"should raise for {box}")
        except ImageOpError as exc:
            assert "裁剪区域无效" in str(exc)


def test_crop_exact_bounds_ok(png_64, tmp_path):
    out = crop_image(png_64, tmp_path / "c.png", (0, 0, 64, 48))
    assert Image.open(out).size == (64, 48)


def test_text_watermark_empty_rejected(png_64, tmp_path):
    try:
        add_text_watermark(png_64, tmp_path / "w.png", text="")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "水印文字不能为空" in str(exc)


def test_text_watermark_unknown_position(png_64, tmp_path):
    try:
        add_text_watermark(png_64, tmp_path / "w.png", text="hi", position="bottom_middle")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "未知水印位置" in str(exc)


def test_image_watermark_scale_bounds(png_64, tmp_path):
    mark = tmp_path / "m.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 200)).save(mark)
    for scale in (0.04, 1.01):
        try:
            add_image_watermark(png_64, tmp_path / "w2.png", mark=mark, scale=scale)
            raise AssertionError(f"should raise for scale={scale}")
        except ImageOpError as exc:
            assert "水印缩放比例" in str(exc)


def test_image_watermark_opacity_bounds(png_64, tmp_path):
    mark = tmp_path / "m.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 200)).save(mark)
    for opacity in (-0.01, 1.01):
        try:
            add_image_watermark(png_64, tmp_path / "w2.png", mark=mark, scale=0.5, opacity=opacity)
            raise AssertionError(f"should raise for opacity={opacity}")
        except ImageOpError as exc:
            assert "透明度" in str(exc)


def test_text_watermark(png_64, tmp_path):
    out = add_text_watermark(png_64, tmp_path / "w.png", text="测试")
    assert Image.open(out).size == (64, 48)


def test_image_watermark(png_64, tmp_path):
    mark = tmp_path / "m.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 200)).save(mark)
    out = add_image_watermark(png_64, tmp_path / "w2.png", mark=mark, scale=0.5)
    assert Image.open(out).size == (64, 48)


def test_all_five_positions_render(png_64, tmp_path):
    mark = tmp_path / "m.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 200)).save(mark)
    for pos in (
        "top_left",
        "top_right",
        "bottom_left",
        "bottom_right",
        "center",
    ):
        out = tmp_path / f"w_{pos}.png"
        add_image_watermark(png_64, out, mark=mark, scale=0.3, position=pos)
        assert Image.open(out).size == (64, 48)


def test_paste_pos_corners_and_center():
    assert _paste_pos(100, 80, 10, 10, "top_left", 4) == (4, 4)
    assert _paste_pos(100, 80, 10, 10, "top_right", 4) == (86, 4)
    assert _paste_pos(100, 80, 10, 10, "bottom_left", 4) == (4, 66)
    assert _paste_pos(100, 80, 10, 10, "bottom_right", 4) == (86, 66)
    assert _paste_pos(100, 80, 10, 10, "center", 4) == (45, 35)


def test_paste_pos_unknown_position():
    try:
        _paste_pos(100, 80, 10, 10, "middle", 4)
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "未知水印位置" in str(exc)


def test_load_font_returns_a_font():
    from core.annotate import _load_font

    font = _load_font(24)
    assert font is not None


def test_bad_suffix_message_mentions_format(png_64, tmp_path):
    try:
        convert_image(png_64, tmp_path / "o.xyz")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "不支持的输出格式" in str(exc)
        assert ".xyz" in str(exc)


def test_save_imageoperror_passthrough(png_64, tmp_path, monkeypatch):
    def boom(self, *a, **k):
        raise ImageOpError("内部保存失败")

    monkeypatch.setattr(Image.Image, "save", boom)
    try:
        convert_image(png_64, tmp_path / "out.png")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "内部保存失败" in str(exc)


def test_save_generic_error_wrapped(png_64, tmp_path, monkeypatch):
    def boom(self, *a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(Image.Image, "save", boom)
    try:
        convert_image(png_64, tmp_path / "out.png")
        raise AssertionError("should raise")
    except ImageOpError as exc:
        assert "保存失败" in str(exc)
        assert "disk full" in str(exc)


def test_load_font_falls_back_to_default(monkeypatch):
    from PIL import ImageFont

    from core import annotate

    real_truetype = ImageFont.truetype
    candidates = ("arial.ttf", "msyh.ttc", "segoeui.ttf")

    def boom(name, *a, **k):
        if name in candidates:
            raise OSError("no font file")
        return real_truetype(name, *a, **k)

    monkeypatch.setattr(annotate.ImageFont, "truetype", boom)
    font = annotate._load_font(14)
    assert font is not None
