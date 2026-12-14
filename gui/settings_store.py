from __future__ import annotations

import json
import tempfile
from pathlib import Path

_DEFAULTS = {
    "output_mode": "beside",
    "unified_dir": "",
    "default_quality": 90,
    "default_gif_fps": 15,
    "auto_check_update": True,
    "window_geometry": "",
    "active_page": 0,
    "last_image_format": "JPG",
    "last_video_format": "MP4",
    "last_dir": "",
}


def settings_dir() -> Path:
    base = Path.home() / "AppData" / "Roaming" / "WallpaperConverter"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _settings_path() -> Path:
    return settings_dir() / "settings.json"


def _read_settings(path: Path) -> tuple[dict, bytes | None]:
    """Return usable values and, only after recovery, the exact bytes at risk."""
    data: dict = dict(_DEFAULTS)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return data, None
    try:
        loaded = json.loads(raw.decode("utf-8"))
    except ValueError:
        return data, raw
    if not isinstance(loaded, dict):
        return data, raw
    data.update({k: loaded[k] for k in _DEFAULTS if k in loaded})

    # Keep usable legacy values intact; bound large integers before Qt converts them.
    recovered = False
    for key, maximum in (("default_quality", 100), ("default_gif_fps", 50)):
        try:
            value = int(data[key])
        except (TypeError, ValueError, OverflowError):
            data[key] = _DEFAULTS[key]
            recovered = True
        else:
            if not 1 <= value <= maximum:
                data[key] = max(1, min(maximum, value))
                recovered = True
    return data, raw if recovered else None


def load_settings() -> dict:
    try:
        return _read_settings(_settings_path())[0]
    except OSError:
        return dict(_DEFAULTS)


def save_settings(settings: dict, *, explicit: bool = False) -> Path | None:
    try:
        path = _settings_path()
        data, original = _read_settings(path)
    except OSError:
        if explicit:
            raise
        return None
    backup = None
    if original is not None:
        # Navigation and window geometry must not replace a damaged file.
        if not explicit:
            return None
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f"{path.name}.", suffix=".bak", delete=False
        ) as f:
            f.write(original)
        backup = Path(f.name)
        if backup.read_bytes() != original or path.read_bytes() != original:
            raise OSError("备份校验失败或原设置已变化，未覆盖原文件。")
    data.update({k: settings[k] for k in _DEFAULTS if k in settings})
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        if backup is None:
            raise
        raise OSError(f"{exc}\n原设置备份：{backup}") from exc
    return backup
