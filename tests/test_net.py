# -*- coding: utf-8 -*-
"""Pruebas de la puerta a internet (net.py) y del aviso de versiones (updates.py), sin conexión real:
las respuestas de los servidores se simulan."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import net        # noqa: E402
import theme      # noqa: E402
import updates    # noqa: E402


@pytest.fixture(autouse=True)
def _config(tmp_path, monkeypatch):
    monkeypatch.setattr(theme, "CONFIG_PATH", tmp_path / "config.json")


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, location=None):
        self.status_code = status
        self._body = body
        self.headers = dict(headers or {})
        if location:
            self.headers["location"] = location
        self.is_redirect = location is not None

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.exceptions.HTTPError(response=self)

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def close(self):
        pass


def serve(monkeypatch, routes):
    """routes: {url: FakeResponse}. Apunta las URL pedidas en `asked`."""
    asked = []

    def request(self, method, url, **kw):
        assert kw.get("verify") is True and kw.get("allow_redirects") is False
        asked.append(url)
        if url not in routes:
            raise AssertionError(f"no debería conectarse a {url}")
        return routes[url]
    monkeypatch.setattr(net.requests.Session, "request", request)
    return asked


# ── qué direcciones se permiten ──
@pytest.mark.parametrize("url,purpose", [
    ("https://github.com/tesseract-ocr/tessdata_fast/raw/main/spa.traineddata", "github"),
    ("https://api.github.com/repos/provecto-app/PDF-Manager/releases/latest", "github"),
    ("https://fonts.gstatic.com/s/roboto/v1/x.ttf", "google_fonts"),
    ("https://download.documentfoundation.org/libreoffice/stable/", "libreoffice_index"),
    ("https://ejemplo.com/manual.pdf", "user"),
])
def test_allowed(url, purpose):
    net.check_url(url, purpose)


@pytest.mark.parametrize("url,purpose", [
    ("http://github.com/x", "github"),                       # sin https
    ("https://evil.example/x.ttf", "google_fonts"),           # fuera de Google
    ("https://github.com.evil.example/x", "github"),          # parecido, pero no
    ("https://mirror.example/lo.msi", "libreoffice_download"),  # el primer salto ha de ser de TDF
    ("http://ejemplo.com/a.pdf", "user"),
    ("https://localhost/a.pdf", "user"),
    ("https://192.168.1.10/a.pdf", "user"),
    ("https://127.0.0.1/a.pdf", "user"),
    ("https://usuario:clave@ejemplo.com/a.pdf", "user"),
    ("file:///C:/Windows/win.ini", "user"),
])
def test_blocked(url, purpose):
    with pytest.raises(net.NetError):
        net.check_url(url, purpose)


def test_redirect_to_other_host_is_blocked(monkeypatch):
    asked = serve(monkeypatch, {
        "https://fonts.gstatic.com/a.ttf": FakeResponse(302, location="https://evil.example/a.ttf")})
    with pytest.raises(net.NetError, match="evil.example"):
        net.get_bytes("https://fonts.gstatic.com/a.ttf", "google_fonts", max_bytes=1000)
    assert asked == ["https://fonts.gstatic.com/a.ttf"]           # nunca llegó a conectarse al otro


def test_libreoffice_mirror_redirect_is_followed(monkeypatch):
    serve(monkeypatch, {
        "https://download.documentfoundation.org/lo.msi": FakeResponse(302, location="http://mirror.example/lo.msi"),
        "http://mirror.example/lo.msi": FakeResponse(200, b"MSI"),
    })
    assert net.get_bytes("https://download.documentfoundation.org/lo.msi", "libreoffice_download",
                         max_bytes=10) == b"MSI"


def test_size_limit(monkeypatch):
    serve(monkeypatch, {"https://ejemplo.com/a.pdf": FakeResponse(200, b"x" * 5000)})
    with pytest.raises(net.NetError):
        net.get_bytes("https://ejemplo.com/a.pdf", "user", max_bytes=1000)


def test_download_to_leaves_nothing_on_failure(monkeypatch, tmp_path):
    serve(monkeypatch, {"https://ejemplo.com/a.pdf": FakeResponse(200, b"x" * 5000)})
    dest = tmp_path / "a.pdf"
    with pytest.raises(net.NetError):
        net.download_to("https://ejemplo.com/a.pdf", "user", dest, max_bytes=1000)
    assert list(tmp_path.glob("a.pdf*")) == []


def test_offline_mode_blocks_everything(monkeypatch):
    asked = serve(monkeypatch, {})
    net.set_offline(True)
    assert net.is_offline()
    with pytest.raises(net.OfflineError):
        net.get_bytes("https://github.com/x", "github", max_bytes=10)
    assert asked == []
    net.set_offline(False)
    assert not net.is_offline()


def test_pasted_link_must_be_a_pdf(monkeypatch):
    import backend
    serve(monkeypatch, {"https://ejemplo.com/a.pdf": FakeResponse(200, b"<html>no</html>"),
                        "https://ejemplo.com/b.pdf": FakeResponse(200, b"%PDF-1.7\n...")})
    with pytest.raises(net.NetError):
        backend.download_pdf_from_url("https://ejemplo.com/a.pdf")
    path = backend.download_pdf_from_url("ejemplo.com/b.pdf")      # sin https:// delante: se añade
    assert Path(path).read_bytes().startswith(b"%PDF-")
    Path(path).unlink()


# ── aviso de versión nueva ──
def test_parse_version():
    assert updates.parse_version("v1.2.10") == (1, 2, 10)
    assert updates.parse_version("1.2") == (1, 2, 0)
    assert updates.parse_version("v1.10.0") > updates.parse_version("v1.9.9")


def _release(monkeypatch, tag, url=None, **extra):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(updates.appinfo, "APP_VERSION", "1.0.0")
    data = {"tag_name": tag, "html_url": url or f"{updates.appinfo.REPO_URL}/releases/tag/{tag}", **extra}
    monkeypatch.setattr(updates.net, "get_json", lambda url, purpose, **kw: data)


def test_update_found_and_skip(monkeypatch):
    _release(monkeypatch, "v1.1.0")
    info = updates.check()
    assert info and info["version"] == "1.1.0"
    assert updates.check() is None                                  # como mucho una vez al día
    updates.skip("v1.1.0")
    assert updates.check(force=True) is None                        # el usuario la saltó


def test_no_update_when_same_or_older_or_prerelease(monkeypatch):
    _release(monkeypatch, "v1.0.0")
    assert updates.check(force=True) is None
    _release(monkeypatch, "v2.0.0", prerelease=True)
    assert updates.check(force=True) is None


def test_update_link_must_point_to_our_releases(monkeypatch):
    _release(monkeypatch, "v9.0.0", url="https://evil.example/descarga")
    assert updates.check(force=True) is None


def test_no_update_check_offline_or_from_store(monkeypatch):
    _release(monkeypatch, "v1.1.0")
    net.set_offline(True)
    assert updates.check(force=True) is None
    net.set_offline(False)
    monkeypatch.setattr(sys, "executable", r"C:\Program Files\WindowsApps\Provecto.PDFManager\PDFManager.exe")
    assert updates.check(force=True) is None
