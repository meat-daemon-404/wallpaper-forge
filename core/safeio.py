from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def part_path(dst: Path) -> Path:
    return dst.with_suffix(dst.suffix + ".part")


def needs_part(src: Path, dst: Path) -> bool:
    try:
        return dst.resolve() == src.resolve()
    except OSError:
        return False


def replace_part(part: Path, dst: Path) -> None:
    os.replace(part, dst)


def cleanup_part(part: Path) -> None:
    try:
        if part.is_file():
            part.unlink()
    except OSError:
        pass


@contextmanager
def staged_dst(src: Path, dst: Path) -> Iterator[Path]:
    """Write new outputs directly, but commit overwrites only after a successful save."""
    existing = dst.is_file()
    if not needs_part(src, dst):
        if not existing:
            yield dst
            return
        # A direct save through a link updates its target, not the link itself.
        dst = dst.resolve(strict=True)
    part = part_path(dst)
    part.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the sibling before cleanup can run; never take over another job's .part.
    mode = dst.stat().st_mode & 0o777 if existing else 0o666
    part.touch(mode=mode, exist_ok=False)
    try:
        yield part
        replace_part(part, dst)
    except BaseException:
        cleanup_part(part)
        raise
