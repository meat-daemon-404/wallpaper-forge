import pytest
from PIL import Image

from core.gif_ops import GifOpError, merge_gif, split_gif
from core.safeio import part_path


def test_split_two_frames(gif_2f, tmp_path):
    frames = split_gif(gif_2f, tmp_path / "f")
    assert len(frames) == 2
    assert frames[0].name == "frame_0001.png"


def test_split_step(gif_2f, tmp_path):
    assert len(split_gif(gif_2f, tmp_path / "f", step=2)) == 1


def test_split_step_below_one_raises(gif_2f, tmp_path):
    try:
        split_gif(gif_2f, tmp_path / "f", step=0)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "抽稀步长至少为 1" in str(exc)


def test_split_unreadable_raises(tmp_path):
    bad = tmp_path / "bad.gif"
    bad.write_bytes(b"not-a-gif")
    try:
        split_gif(bad, tmp_path / "f")
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "无法读取 GIF" in str(exc)


def test_split_clean_existing_removes_stale_frames(gif_2f, tmp_path):
    out = tmp_path / "f"
    out.mkdir()
    (out / "frame_0009.png").write_bytes(b"stale")
    (out / "keepme.txt").write_bytes(b"keep")
    frames = split_gif(gif_2f, out, clean_existing=True)
    assert len(frames) == 2
    assert not (out / "frame_0009.png").exists()
    assert (out / "keepme.txt").exists()


def test_split_clean_only_canonical_frame_names(gif_2f, tmp_path):
    out = tmp_path / "frames"
    first, second = split_gif(gif_2f, out)
    foreign = [
        "frame_cover.png",
        "frame_0000.png",
        "frame_123.png",
        "frame_00001.png",
        "frame_01000.png",
        "frame_１２３４.png",
        "frame_0001_copy.png",
    ]
    saved = second.read_bytes()
    for name in [*foreign, "frame_9999.png", "frame_10000.png", "frame_100001.png"]:
        (out / name).write_bytes(saved)
    assert split_gif(gif_2f, out, step=2, clean_existing=True) == [first]
    assert {p.name for p in out.iterdir()} == {first.name, *foreign}
    assert all((out / name).read_bytes() == saved for name in foreign)


def test_split_clean_cancelled_keeps_previous_frames(gif_2f, tmp_path):
    import threading

    out = tmp_path / "frames"
    frames = split_gif(gif_2f, out)
    saved = [p.read_bytes() for p in frames]
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GifOpError, match="已取消"):
        split_gif(gif_2f, out, cancel_event=cancel, clean_existing=True)
    assert [p.read_bytes() for p in frames] == saved


def test_split_clean_does_not_replace_late_arrival(gif_2f, tmp_path, monkeypatch):
    from core import gif_ops

    out = tmp_path / "frames"
    late = out / "frame_0001.png"
    original = gif_ops.ImageSequence.Iterator

    def arrive_after_cleanup(image):
        late.write_bytes(b"other file")
        return original(image)

    monkeypatch.setattr(gif_ops.ImageSequence, "Iterator", arrive_after_cleanup)
    with pytest.raises(GifOpError, match="已存在"):
        split_gif(gif_2f, out, clean_existing=True)
    assert late.read_bytes() == b"other file"


def test_split_clean_does_not_follow_output_link(gif_2f, tmp_path):
    target = tmp_path / "other"
    target.mkdir()
    other = target / "frame_0005.png"
    other.write_bytes(b"keep")
    link = tmp_path / "frames"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(GifOpError, match="链接"):
        split_gif(gif_2f, link, clean_existing=True)
    assert list(target.iterdir()) == [other]
    assert other.read_bytes() == b"keep"


def test_split_clean_rechecks_changed_frame(gif_2f, tmp_path, monkeypatch):
    from pathlib import Path

    out = tmp_path / "frames"
    out.mkdir()
    changed = out / "frame_0003.png"
    changed.write_bytes(b"old")
    original = Path.glob

    def change_after_scan(self, pattern):
        yield from original(self, pattern)
        if self == out:
            changed.write_bytes(b"replacement")

    monkeypatch.setattr(Path, "glob", change_after_scan)
    with pytest.raises(GifOpError, match="已变更"):
        split_gif(gif_2f, out, clean_existing=True)
    assert changed.read_bytes() == b"replacement"


def test_split_clean_failed_write_removes_partial_frame(gif_2f, tmp_path, monkeypatch):
    out = tmp_path / "frames"

    def fail(_image, stream, _name):
        stream.write(b"partial")
        raise OSError("save failed")

    Image.init()
    monkeypatch.setitem(Image.SAVE, "PNG", fail)
    with pytest.raises(OSError, match="save failed"):
        split_gif(gif_2f, out, clean_existing=True)
    assert not (out / "frame_0001.png").exists()


def test_split_without_clean_keeps_stale_frames(gif_2f, tmp_path):
    out = tmp_path / "f"
    out.mkdir()
    (out / "frame_0009.png").write_bytes(b"stale")
    split_gif(gif_2f, out)
    assert (out / "frame_0009.png").exists()


def test_split_without_clean_refuses_existing_frame(gif_2f, tmp_path):
    out = tmp_path / "frames"
    out.mkdir()
    existing = out / "frame_0001.png"
    existing.write_bytes(b"keep")
    with pytest.raises(GifOpError, match="已存在"):
        split_gif(gif_2f, out)
    assert existing.read_bytes() == b"keep"


def test_merge_roundtrip(gif_2f, tmp_path):
    frames = split_gif(gif_2f, tmp_path / "f")
    out = merge_gif(frames, tmp_path / "m.gif", duration_ms=50)
    im = Image.open(out)
    n = 0
    try:
        while True:
            im.seek(n)
            n += 1
    except EOFError:
        pass
    assert n == 2


def test_merge_reverse(gif_2f, tmp_path):
    frames = split_gif(gif_2f, tmp_path / "f")
    out = merge_gif(frames, tmp_path / "r.gif", reverse=True)
    assert out.exists()


def test_merge_inplace_same_path(gif_2f, tmp_path):
    # 把源 GIF 也作为合并输入且输出路径相同（unified 指向源目录的场景）
    out_path = gif_2f  # a.gif
    frames = split_gif(gif_2f, tmp_path / "f")
    # 用 frames[0] 之外再塞一个同名目标：直接 merge 到 gif_2f
    out = merge_gif([*frames, gif_2f], out_path, duration_ms=50)
    assert out == gif_2f
    assert out.exists()
    assert not part_path(gif_2f).exists()


def test_merge_empty_sources_raises(tmp_path):
    try:
        merge_gif([], tmp_path / "m.gif")
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "没有可合并的图片" in str(exc)


def test_merge_duration_too_small_raises(gif_2f, tmp_path):
    frames = split_gif(gif_2f, tmp_path / "f")
    try:
        merge_gif(frames, tmp_path / "m.gif", duration_ms=5)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "帧间隔至少 10 毫秒" in str(exc)


def test_merge_unreadable_frame_raises(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not-a-png")
    try:
        merge_gif([bad], tmp_path / "m.gif")
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "无法读取图片" in str(exc)


def test_split_cancel_before_each_frame(gif_2f, tmp_path):
    import threading

    ev = threading.Event()
    ev.set()
    try:
        split_gif(gif_2f, tmp_path / "f", cancel_event=ev)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "已取消" in str(exc)


def test_merge_cancel_before_load(gif_2f, tmp_path):
    import threading

    frames = split_gif(gif_2f, tmp_path / "f")
    ev = threading.Event()
    ev.set()
    try:
        merge_gif(frames, tmp_path / "m.gif", cancel_event=ev)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "已取消" in str(exc)


def test_split_step_negative_raises(gif_2f, tmp_path):
    try:
        split_gif(gif_2f, tmp_path / "f", step=-2)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "抽稀步长至少为 1" in str(exc)


def test_split_no_kept_frames_raises(gif_2f, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from core import gif_ops

    monkeypatch.setattr(gif_ops, "ImageSequence", SimpleNamespace(Iterator=lambda im: iter(())))
    try:
        split_gif(gif_2f, tmp_path / "empty")
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "没有可导出的帧" in str(exc)


def test_merge_inplace_save_error_cleans_part(gif_2f, tmp_path, monkeypatch):
    from PIL import Image

    before = gif_2f.read_bytes()

    def boom(self, *a, **k):
        raise OSError("cannot save")

    monkeypatch.setattr(Image.Image, "save", boom)
    try:
        merge_gif([gif_2f], gif_2f, duration_ms=50)
        raise AssertionError("should raise")
    except OSError as exc:
        assert "cannot save" in str(exc)
    assert not part_path(gif_2f).exists()
    assert gif_2f.read_bytes() == before
