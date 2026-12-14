import json
from pathlib import Path

import pytest

from gui.settings_store import _DEFAULTS, load_settings, save_settings


def test_defaults_include_quality_and_fps():
    assert _DEFAULTS["default_quality"] == 90
    assert _DEFAULTS["default_gif_fps"] == 15


def test_defaults_include_persistence_keys():
    assert _DEFAULTS["window_geometry"] == ""
    assert _DEFAULTS["active_page"] == 0
    assert _DEFAULTS["last_image_format"] == "JPG"
    assert _DEFAULTS["last_video_format"] == "MP4"
    assert _DEFAULTS["last_dir"] == ""


def test_load_settings_returns_defaults():
    s = load_settings()
    assert isinstance(s.get("default_quality"), int)
    assert isinstance(s.get("default_gif_fps"), int)
    assert s.get("last_image_format") == "JPG"
    assert s.get("active_page") == 0
    assert s.get("window_geometry") == ""


def test_old_schema_file_loads_with_new_defaults(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"output_mode": "unified", "default_quality": 80}),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    s = load_settings()

    assert s["output_mode"] == "unified"
    assert s["default_quality"] == 80
    assert s["last_image_format"] == "JPG"
    assert s["last_video_format"] == "MP4"
    assert s["active_page"] == 0
    assert s["window_geometry"] == ""
    assert s["last_dir"] == ""


def test_save_load_round_trip_and_partial_save_preserves(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    save_settings(
        {
            "last_image_format": "WebP",
            "active_page": 3,
            "window_geometry": "abc",
            "last_dir": str(tmp_path),
        }
    )
    s = load_settings()
    assert s["last_image_format"] == "WebP"
    assert s["active_page"] == 3
    assert s["window_geometry"] == "abc"
    assert s["last_dir"] == str(tmp_path)

    save_settings({"output_mode": "unified"})
    s2 = load_settings()
    assert s2["output_mode"] == "unified"
    assert s2["last_image_format"] == "WebP"
    assert s2["active_page"] == 3
    assert s2["window_geometry"] == "abc"


def test_save_filters_unknown_keys(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    save_settings({"overwrite": True, "output_mode": "beside"})

    s = load_settings()
    assert "overwrite" not in s
    assert s["output_mode"] == "beside"


def test_corrupt_settings_json_falls_back_to_defaults(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    s = load_settings()
    assert s["default_quality"] == 90
    assert s["output_mode"] == "beside"


def test_non_dict_settings_json_falls_back_to_defaults(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    settings_path.write_text("[1,2,3]", encoding="utf-8")
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    s = load_settings()
    assert s["last_image_format"] == "JPG"


def test_auto_check_update_default_true():
    assert _DEFAULTS["auto_check_update"] is True
    assert _DEFAULTS["unified_dir"] == ""


def test_settings_dir_is_under_roaming_and_creatable(tmp_path, monkeypatch):
    from gui import settings_store

    monkeypatch.setattr(settings_store.Path, "home", staticmethod(lambda: tmp_path))
    # settings_dir uses Path.home() / "AppData" / ...
    d = settings_store.settings_dir()
    assert d == tmp_path / "AppData" / "Roaming" / "WallpaperConverter"
    assert d.is_dir()


def test_save_settings_ignores_unknown_and_partial_keys(tmp_path, monkeypatch):
    from gui import settings_store

    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_store, "_settings_path", lambda: settings_path)

    save_settings({"default_quality": 70, "bogus": 1, "output_mode": "unified"})
    s = load_settings()
    assert s["default_quality"] == 70
    assert s["output_mode"] == "unified"
    assert "bogus" not in s


def test_unreadable_settings_skip_autosave_and_report_save_failure(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.mkdir()
    monkeypatch.setattr("gui.settings_store._settings_path", lambda: path)
    assert load_settings() == _DEFAULTS
    save_settings({"active_page": 3})
    with pytest.raises(OSError):
        save_settings({"default_quality": 76}, explicit=True)
    assert path.is_dir()


def test_explicit_save_stops_if_input_changed_during_backup(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_bytes(b"broken")
    monkeypatch.setattr("gui.settings_store._settings_path", lambda: path)
    read = Path.read_bytes

    def changed(file):
        if file.suffix == ".bak":
            path.write_bytes(b"newer")
        return read(file)

    monkeypatch.setattr(Path, "read_bytes", changed)
    with pytest.raises(OSError, match="未覆盖"):
        save_settings({"default_quality": 76}, explicit=True)
    assert path.read_bytes() == b"newer"


@pytest.mark.parametrize("raw", [b"{}", b"broken"])
def test_save_failure_identifies_recovery_copy_only_when_needed(tmp_path, monkeypatch, raw):
    path = tmp_path / "settings.json"
    path.write_bytes(raw)
    monkeypatch.setattr("gui.settings_store._settings_path", lambda: path)

    def fail(*args, **kwargs):
        raise OSError("write failed")

    monkeypatch.setattr(Path, "write_text", fail)
    with pytest.raises(OSError, match="write failed") as error:
        save_settings({"default_quality": 76}, explicit=True)
    if raw == b"broken":
        (backup,) = tmp_path.glob("*.bak")
        assert backup.read_bytes() == raw
        assert str(backup) in str(error.value)
    else:
        assert not list(tmp_path.glob("*.bak"))
