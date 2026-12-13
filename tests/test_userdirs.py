"""Carpetas del usuario en Windows, macOS y Linux (userdirs.py)."""
import sys
from pathlib import Path

import userdirs


def test_windows_uses_appdata(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert userdirs.data_dir() == tmp_path / "PDFManager"
    assert userdirs.downloads_dir() == Path.home() / "Downloads"


def test_macos_uses_application_support(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert userdirs.data_dir() == Path.home() / "Library" / "Application Support" / "PDFManager"
    assert userdirs.downloads_dir() == Path.home() / "Downloads"


def test_linux_uses_xdg_config(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert userdirs.data_dir() == tmp_path / "PDFManager"


def test_linux_localized_downloads(monkeypatch, tmp_path):
    """En un Linux en español la carpeta es ~/Descargas: se lee de user-dirs.dirs."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "user-dirs.dirs").write_text('# comentario\nXDG_DOWNLOAD_DIR="$HOME/Descargas"\n', encoding="utf-8")
    assert userdirs.downloads_dir() == Path.home() / "Descargas"


def test_linux_downloads_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))          # sin user-dirs.dirs
    assert userdirs.downloads_dir() == Path.home() / "Downloads"
    (tmp_path / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/"\n', encoding="utf-8")
    assert userdirs.downloads_dir() == Path.home() / "Downloads"   # «$HOME» a secas no vale


def test_font_dirs(monkeypatch, tmp_path):
    import winfonts
    monkeypatch.setattr(sys, "platform", "darwin")
    assert Path.home() / "Library" / "Fonts" in winfonts.system_font_dirs()
    assert winfonts.user_system_fonts_dir() == Path.home() / "Library" / "Fonts"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert Path("/usr/share/fonts") in winfonts.system_font_dirs()
    assert winfonts.user_system_fonts_dir() == tmp_path / "fonts"


def test_scan_font_dirs_finds_fonts(tmp_path):
    """La búsqueda de fuentes de macOS/Linux encuentra un .ttf en una subcarpeta."""
    import shutil
    import winfonts
    src = next(Path(r"C:\Windows\Fonts").glob("arial.ttf"), None) if sys.platform == "win32" else None
    if src is None:
        import pytest
        pytest.skip("sin una fuente de ejemplo a mano")
    (tmp_path / "sub").mkdir()
    shutil.copy(src, tmp_path / "sub" / "arial.ttf")
    found = winfonts._scan_font_dirs([tmp_path])
    assert "arial" in found and found["arial"].endswith("arial.ttf")
