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


def test_split_without_clean_keeps_stale_frames(gif_2f, tmp_path):
    out = tmp_path / "f"
    out.mkdir()
    (out / "frame_0009.png").write_bytes(b"stale")
    split_gif(gif_2f, out)
    assert (out / "frame_0009.png").exists()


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


def test_merge_transparent_frames_clear_previous_pixels(tmp_path):
    paths = []
    for i, x in enumerate((1, 7, 13)):
        frame = Image.new("RGBA", (19, 11))
        frame.paste((246, 72, 18, 255), (x, 3, x + 4, 7))
        src = tmp_path / f"{i}.png"
        frame.save(src)
        paths.append(src)

    for reverse in (False, True):
        out = merge_gif(paths, tmp_path / f"{reverse}.gif", duration_ms=90, reverse=reverse)
        with Image.open(out) as gif:
            assert gif.n_frames == 3
            for i, src in enumerate(paths[::-1] if reverse else paths):
                gif.seek(i)
                assert gif.info["duration"] == 90
                with Image.open(src) as expected:
                    mask = expected.getchannel("A").tobytes()
                    assert gif.convert("RGBA").getchannel("A").tobytes() == mask


def test_merge_transparent_frame_after_full_palette(tmp_path):
    import random

    photo = tmp_path / "photo.png"
    Image.frombytes("RGB", (32, 32), random.Random(1727).randbytes(32 * 32 * 3)).save(photo)
    overlay = tmp_path / "overlay.png"
    frame = Image.new("RGBA", (32, 32))
    frame.paste("red", (5, 6, 10, 12))
    frame.save(overlay)

    with Image.open(merge_gif([photo, overlay], tmp_path / "mixed.gif")) as gif:
        assert gif.convert("RGBA").getchannel("A").getextrema() == (255, 255)
        gif.seek(1)
        assert gif.convert("RGBA").getchannel("A").tobytes() == frame.getchannel("A").tobytes()


def test_merge_transparent_blank_inplace(tmp_path):
    dst = tmp_path / "first.gif"
    first = Image.new("RGBA", (8, 8))
    first.paste("blue", (1, 1, 4, 4))
    first.save(dst)
    blank = tmp_path / "blank.png"
    Image.new("RGBA", (8, 8)).save(blank)
    merge_gif([dst, blank, dst], dst)
    assert not part_path(dst).exists()
    with Image.open(dst) as gif:
        assert gif.n_frames == 3
        gif.seek(1)
        assert gif.convert("RGBA").getbbox() is None
        gif.seek(2)
        assert gif.convert("RGBA").getbbox() == (1, 1, 4, 4)


def test_merge_transparent_cancel_during_preparation(tmp_path, monkeypatch):
    import threading

    event = threading.Event()
    src = tmp_path / "a.png"
    Image.new("RGBA", (8, 8)).save(src)
    dst = tmp_path / "out.gif"
    dst.write_bytes(b"previous export")
    original = Image.Image.getcolors
    calls = 0

    def cancel_on_last_frame(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            event.set()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "getcolors", cancel_on_last_frame)
    try:
        merge_gif([src, src], dst, cancel_event=event)
        raise AssertionError("should raise")
    except GifOpError as exc:
        assert "已取消" in str(exc)
    assert dst.read_bytes() == b"previous export"
