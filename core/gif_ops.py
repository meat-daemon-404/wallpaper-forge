from __future__ import annotations

import os
import re
import stat
import threading
from contextlib import suppress
from pathlib import Path

from PIL import Image, ImageSequence

from core.safeio import cleanup_part, needs_part, part_path, replace_part


class GifOpError(Exception):
    pass


def _frame_name(number: int) -> str:
    return f"frame_{number:04d}.png"


def _frame_stamp(path: Path) -> tuple[int, ...]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise GifOpError(f"帧路径不是普通文件，未清理：{path.name}")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def snapshot_frames(out_dir: Path) -> dict[str, tuple[int, ...]]:
    """Capture only exact, numbered output names. Never follow frame links."""
    if out_dir.is_symlink() or out_dir.is_junction():
        raise GifOpError("不能清理链接目录，请更换输出位置")
    previous = {}
    for old in out_dir.glob("frame_*.png"):
        match = re.fullmatch(r"frame_([0-9]{4,})\.png", old.name)
        if match:
            number = int(match[1])
            if number > 0 and old.name == _frame_name(number):
                previous[old.name] = _frame_stamp(old)
    return previous


def _save_new_frame(frame: Image.Image, path: Path) -> None:
    # Do not overwrite a file that appeared after the cleanup scan.
    try:
        stream = path.open("xb")
    except FileExistsError as exc:
        raise GifOpError(f"帧文件已存在，未覆盖：{path.name}。请改用空目录") from exc
    created = None
    try:
        with stream:
            created = os.fstat(stream.fileno())
            frame.save(stream, format="PNG")
    except BaseException:
        # Pillow no longer controls path cleanup when passed an open stream.
        with suppress(OSError):
            if created is not None and os.path.samestat(created, path.lstat()):
                path.unlink()
        raise


def split_gif(
    src: Path,
    out_dir: Path,
    *,
    step: int = 1,
    cancel_event: threading.Event | None = None,
    clean_existing: bool = False,
    expected_frames: dict[str, tuple[int, ...]] | None = None,
) -> list[Path]:
    """Split a GIF into PNG frames inside out_dir.

    clean_existing=True reserves the exact numbered output names in out_dir
    (frame_0001.png, ..., frame_10000.png, ...). Files already using those
    names cannot be distinguished from frames left by an earlier run.
    Queued callers pass the submission snapshot, or {} without permission
    to overwrite. Frame creation itself is always exclusive.
    """
    if step < 1:
        raise GifOpError("抽稀步长至少为 1")
    try:
        im = Image.open(src)
        im.load()
    except Exception as e:
        raise GifOpError(f"无法读取 GIF: {src.name}（{e}）") from e
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except FileExistsError as exc:
        raise GifOpError(f"输出目录已被占用，未覆盖：{out_dir.name}") from exc
    previous = snapshot_frames(out_dir)
    if expected_frames is not None and previous != expected_frames:
        for name in previous.keys() | expected_frames.keys():
            if previous.get(name) != expected_frames.get(name):
                raise GifOpError(f"帧文件已存在或已变更，未覆盖：{name}。请改用空目录")
    if clean_existing:
        for name, stamp in previous.items():
            if cancel_event is not None and cancel_event.is_set():
                raise GifOpError("已取消")
            old = out_dir / name
            if _frame_stamp(old) != stamp:
                raise GifOpError(f"帧文件已变更，未删除：{name}")
            old.unlink()
    outs: list[Path] = []
    kept = 0
    for idx, frame in enumerate(ImageSequence.Iterator(im)):
        if cancel_event is not None and cancel_event.is_set():
            raise GifOpError("已取消")
        if idx % step == 0:
            kept += 1
            p = out_dir / _frame_name(kept)
            _save_new_frame(frame.convert("RGBA"), p)
            outs.append(p)
    if not outs:
        raise GifOpError("GIF 中没有可导出的帧")
    return outs


def merge_gif(
    sources: list[Path],
    dst: Path,
    *,
    duration_ms: int = 100,
    loop: int = 0,
    reverse: bool = False,
    cancel_event: threading.Event | None = None,
) -> Path:
    if not sources:
        raise GifOpError("没有可合并的图片")
    if duration_ms < 10:
        raise GifOpError("帧间隔至少 10 毫秒")
    frames = []
    for i, p in enumerate(sources):
        if cancel_event is not None and cancel_event.is_set():
            raise GifOpError("已取消")
        try:
            # with 关闭源文件句柄：同路径 replace 目标时 Windows 上句柄未关会拒绝访问
            with Image.open(p) as im:
                im.load()
                frames.append(im.convert("RGBA"))
        except Exception as e:
            raise GifOpError(f"无法读取图片: {p.name}（{e}）") from e
        _ = i  # loop counter for cancel granularity
    if reverse:
        frames = list(reversed(frames))
    dst.parent.mkdir(parents=True, exist_ok=True)
    same = any(needs_part(p, dst) for p in sources)
    if not same:
        frames[0].save(
            dst,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=loop,
            optimize=False,
        )
        return dst
    part = part_path(dst)
    # .part 无已知扩展名，PIL 无法推断格式，显式指定（同 Task 2 image_ops）
    fmt = Image.registered_extensions().get(dst.suffix.lower())
    try:
        frames[0].save(
            part,
            format=fmt,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=loop,
            optimize=False,
        )
    except BaseException:
        cleanup_part(part)
        raise
    replace_part(part, dst)
    return dst
