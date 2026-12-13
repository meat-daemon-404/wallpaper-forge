import io
from pathlib import Path

import pytest
from PIL import Image

from core.annotate import crop_image
from core.image_ops import ImageOpError, convert_image
from core.safeio import cleanup_part, needs_part, part_path, replace_part, staged_dst


def test_part_path_appends_part(tmp_path: Path):
    assert part_path(tmp_path / "a.png") == tmp_path / "a.png.part"


def test_needs_part_missing_src_returns_false(tmp_path: Path):
    missing = tmp_path / "gone.png"
    dst = tmp_path / "b.png"
    assert needs_part(missing, dst) is False
    # same missing path still resolves equal on both sides
    assert needs_part(missing, missing) is True


def test_cleanup_part_missing_is_silent(tmp_path: Path):
    cleanup_part(tmp_path / "nope.png.part")  # must not raise


def test_cleanup_part_removes_file(tmp_path: Path):
    p = tmp_path / "x.png.part"
    p.write_bytes(b"half")
    cleanup_part(p)
    assert not p.exists()


def test_replace_part_moves_file(tmp_path: Path):
    part = tmp_path / "a.png.part"
    dst = tmp_path / "a.png"
    part.write_bytes(b"new")
    replace_part(part, dst)
    assert dst.read_bytes() == b"new"
    assert not part.exists()


def test_needs_part_same_and_different(tmp_path: Path):
    a = tmp_path / "a.png"
    a.write_bytes(b"x")
    b = tmp_path / "b.png"
    assert needs_part(a, a) is True
    assert needs_part(a, b) is False


def test_staged_dst_same_path_replaces(tmp_path: Path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"old")
    with staged_dst(src, src) as target:
        assert target == part_path(src)
        target.write_bytes(b"new")
    assert src.read_bytes() == b"new"
    assert not part_path(src).exists()


def test_staged_dst_same_path_error_cleans_part(tmp_path: Path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"old")
    try:
        with staged_dst(src, src) as target:
            target.write_bytes(b"half")
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert src.read_bytes() == b"old"
    assert not part_path(src).exists()


def test_staged_dst_different_path_direct(tmp_path: Path):
    src = tmp_path / "a.txt"
    dst = tmp_path / "b.txt"
    with staged_dst(src, dst) as target:
        assert target == dst
        target.write_bytes(b"x")
    assert dst.read_bytes() == b"x"


def test_staged_dst_existing_output_commits_only_on_success(png_64, tmp_path):
    dst = tmp_path / "out.png"
    dst.write_bytes(b"old")
    with staged_dst(png_64, dst) as target:
        target.write_bytes(b"new")
        assert dst.read_bytes() == b"old"
    assert dst.read_bytes() == b"new"
    assert not part_path(dst).exists()


def test_convert_image_failed_overwrite_keeps_previous_output(png_64, tmp_path, monkeypatch):
    dst = tmp_path / "out.jpg"
    Image.new("RGB", (16, 16)).save(dst)
    src_bytes, old = png_64.read_bytes(), dst.read_bytes()

    class LimitedFile(io.FileIO):
        def write(self, data):
            if self.tell():
                raise OSError("disk full")
            return super().write(data[:8])

    monkeypatch.setattr(io, "FileIO", LimitedFile)
    with pytest.raises(ImageOpError, match="disk full"):
        convert_image(png_64, dst)
    assert png_64.read_bytes() == src_bytes
    assert dst.read_bytes() == old
    assert not part_path(dst).exists()


def test_convert_image_failed_replace_cleans_part(png_64, tmp_path, monkeypatch):
    dst = tmp_path / "out.jpg"
    dst.write_bytes(b"old")

    def busy(part, dst):
        raise PermissionError("file busy")

    monkeypatch.setattr("core.safeio.replace_part", busy)
    with pytest.raises(ImageOpError, match="file busy"):
        convert_image(png_64, dst)
    assert dst.read_bytes() == b"old"
    assert not part_path(dst).exists()


def test_staged_dst_does_not_own_preexisting_part(png_64, tmp_path):
    dst = tmp_path / "out.png"
    dst.write_bytes(b"old")
    part_path(dst).write_bytes(b"other job")
    with pytest.raises(FileExistsError), staged_dst(png_64, dst) as target:
        target.write_bytes(b"new")
    assert dst.read_bytes() == b"old"
    assert part_path(dst).read_bytes() == b"other job"


def test_convert_image_inplace(tmp_path: Path):
    src = tmp_path / "img.png"
    Image.new("RGB", (64, 48), (1, 2, 3)).save(src)
    out = convert_image(src, src, max_width=32)
    assert out == src
    assert Image.open(src).size == (32, 24)
    assert not part_path(src).exists()


def test_crop_inplace(tmp_path: Path):
    src = tmp_path / "img.png"
    Image.new("RGB", (64, 48), (9, 9, 9)).save(src)
    out = crop_image(src, src, (0, 0, 32, 24))
    assert out == src
    assert Image.open(src).size == (32, 24)


def test_needs_part_oserror_returns_false(tmp_path: Path, monkeypatch):
    def boom(self):
        raise OSError("resolve failed")

    monkeypatch.setattr(Path, "resolve", boom)
    assert needs_part(tmp_path / "a.png", tmp_path / "b.png") is False
    assert needs_part(tmp_path / "a.png", tmp_path / "a.png") is False


def test_cleanup_part_oserror_is_silent(tmp_path: Path, monkeypatch):
    def boom(self):
        raise OSError("is_file failed")

    monkeypatch.setattr(Path, "is_file", boom)
    cleanup_part(tmp_path / "x.png.part")  # must not raise


@pytest.mark.parametrize("op", ["convert", "crop", "text", "image"])
def test_late_output_claim_is_not_overwritten(op, png_64, tmp_path):
    from core.annotate import add_image_watermark, add_text_watermark

    dst = tmp_path / "already-taken.png"
    dst.write_bytes(b"another export")
    with pytest.raises(ImageOpError, match="未覆盖"):
        if op == "convert":
            convert_image(png_64, dst, exclusive=True)
        elif op == "crop":
            crop_image(png_64, dst, (0, 0, 16, 16), exclusive=True)
        elif op == "text":
            add_text_watermark(png_64, dst, text="cover", exclusive=True)
        else:
            add_image_watermark(png_64, dst, mark=png_64, exclusive=True)
    assert dst.read_bytes() == b"another export"
    assert not part_path(dst).exists()


def test_new_image_write_failure_removes_partial_output(png_64, tmp_path, monkeypatch):
    dst = tmp_path / "out.jpg"
    before = png_64.read_bytes()

    class LimitedFile(io.FileIO):
        def write(self, data):
            if self.tell():
                raise OSError("disk full")
            return super().write(data[:8])

    monkeypatch.setattr(io, "FileIO", LimitedFile)
    with pytest.raises(ImageOpError, match="disk full"):
        convert_image(png_64, dst)
    assert not dst.exists()
    assert png_64.read_bytes() == before


def test_failed_exclusive_save_does_not_delete_replacement(png_64, tmp_path, monkeypatch):
    dst = tmp_path / "out.png"

    def fail_after_close(self, stream, **kwargs):
        stream.write(b"partial")
        stream.close()
        other = tmp_path / "other.png"
        other.write_bytes(b"new winner")
        other.replace(dst)
        raise OSError("write interrupted")

    monkeypatch.setattr(Image.Image, "save", fail_after_close)
    with pytest.raises(ImageOpError, match="write interrupted"):
        convert_image(png_64, dst, exclusive=True)
    assert dst.read_bytes() == b"new winner"
