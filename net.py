# -*- coding: utf-8 -*-
"""net.py — Única puerta de la aplicación a internet.

Todas las descargas pasan por aquí, y cada una dice para qué es (`purpose`). Eso decide a qué servidores puede
ir. Además:
  · solo HTTPS, con el certificado del servidor comprobado (nunca se desactiva);
  · las redirecciones se siguen a mano y cada salto se vuelve a comprobar;
  · todo tiene un tamaño máximo y un tiempo máximo;
  · no se envían datos personales ni cookies: solo «PDFManager/<versión>» como identificación;
  · con el «modo sin conexión» activado, no sale nada.

Lo que se descarga se comprueba después en quien lo usa (que un PDF empiece por %PDF, que una fuente sea una
fuente, que el instalador de LibreOffice esté firmado por The Document Foundation…)."""
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlsplit, urljoin

import requests

import appinfo
import theme
from i18n import tr

USER_AGENT = f"PDFManager/{appinfo.APP_VERSION} (+{appinfo.REPO_URL})"
MAX_REDIRECTS = 5

GITHUB = frozenset({"github.com", "api.github.com", "codeload.github.com", "raw.githubusercontent.com",
                    "objects.githubusercontent.com", "release-assets.githubusercontent.com"})

# Para qué se conecta la aplicación y a dónde puede ir en cada caso. `hosts=None`: cualquier servidor HTTPS.
PURPOSES = {
    "github": dict(hosts=GITHUB),                                   # actualizaciones e idiomas del OCR
    "google_fonts": dict(hosts=frozenset({"fonts.google.com", "fonts.gstatic.com"})),
    "libreoffice_index": dict(hosts=frozenset({"download.documentfoundation.org"})),
    # El .msi se sirve desde los espejos de The Document Foundation (cientos, cambian solos). Lo que lo protege es
    # que, antes de abrirlo, se comprueba su firma digital (pdf_tools.verify_libreoffice_installer).
    "libreoffice_download": dict(hosts=None, first_host="download.documentfoundation.org", http_redirects=True),
    "user": dict(hosts=None),                                       # enlace a un PDF que pega el propio usuario
}


class NetError(OSError):
    """Fallo de red con un mensaje listo para enseñar al usuario."""


class OfflineError(NetError):
    pass


# ── Modo sin conexión (en el mismo config.json que el idioma y el tema) ──
def _config() -> dict:
    try:
        return json.loads(theme.CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def is_offline() -> bool:
    return bool(_config().get("offline"))


def set_offline(value: bool) -> None:
    data = _config()
    data["offline"] = bool(value)
    try:
        theme.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        theme.CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


# ── Comprobación de cada dirección ────────────────────────────────────────
def check_url(url: str, purpose: str, *, first: bool = True) -> str:
    """Devuelve el nombre del servidor si `url` está permitida para `purpose`; si no, NetError."""
    rule = PURPOSES[purpose]
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        raise NetError(tr("La dirección no es válida.")) from None
    https_only = first or not rule.get("http_redirects")
    if parts.scheme != "https" and not (parts.scheme == "http" and not https_only):
        raise NetError(tr("Solo se permiten direcciones seguras (https://)."))
    if not host or parts.username or parts.password:
        raise NetError(tr("La dirección no es válida."))
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise NetError(tr("No se permiten direcciones de la red local."))
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        if not ip.is_global:
            raise NetError(tr("No se permiten direcciones de la red local."))
    except ValueError:
        pass                                    # es un nombre, no una IP
    allowed = rule["hosts"]
    if first and rule.get("first_host"):
        allowed = frozenset({rule["first_host"]})
    if allowed is not None and host not in allowed:
        raise NetError(tr("Conexión bloqueada: {host} no está entre los servidores permitidos.", host=host))
    return host


def _open(url: str, purpose: str, *, method: str = "GET", params=None, timeout: float = 30) -> requests.Response:
    if is_offline():
        raise OfflineError(tr("El modo sin conexión está activado. Desactívalo para descargar."))
    session = requests.Session()
    session.trust_env = True                    # respeta el proxy del sistema, si lo hay
    headers = {"User-Agent": USER_AGENT}
    check_url(url, purpose, first=True)
    try:
        for hop in range(MAX_REDIRECTS + 1):
            r = session.request(method, url, params=params if hop == 0 else None, headers=headers,
                                timeout=timeout, stream=True, allow_redirects=False, verify=True)
            if r.is_redirect and "location" in r.headers:
                url = urljoin(url, r.headers["location"])
                r.close()
                check_url(url, purpose, first=False)
                continue
            r.raise_for_status()
            return r
    except NetError:
        raise
    except requests.exceptions.SSLError as e:
        raise NetError(tr("La conexión no es segura (certificado no válido). No se ha descargado nada.")) from e
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        err = NetError(tr("El servidor respondió con un error ({code}).", code=code))
        err.status = code
        raise err from e
    except requests.RequestException as e:
        raise NetError(tr("No se ha podido conectar. Comprueba tu conexión a internet.")) from e
    raise NetError(tr("Demasiadas redirecciones."))


def _read(r: requests.Response, max_bytes: int, sink, progress=None) -> int:
    total = int(r.headers.get("Content-Length") or 0)
    if total and total > max_bytes:
        r.close()
        raise NetError(tr("El archivo es demasiado grande ({mb:.0f} MB).", mb=total / 1024 / 1024))
    done = 0
    try:
        for chunk in r.iter_content(256 * 1024):
            if not chunk:
                continue
            done += len(chunk)
            if done > max_bytes:
                raise NetError(tr("El archivo es demasiado grande ({mb:.0f} MB).", mb=done / 1024 / 1024))
            sink(chunk)
            if progress:
                progress(done, total)
    except requests.RequestException as e:
        raise NetError(tr("Se cortó la descarga. Comprueba tu conexión a internet.")) from e
    finally:
        r.close()
    return done


# ── Lo que usa el resto de la aplicación ──────────────────────────────────
def get_bytes(url: str, purpose: str, *, max_bytes: int, params=None, timeout: float = 30, progress=None) -> bytes:
    buf = bytearray()
    _read(_open(url, purpose, params=params, timeout=timeout), max_bytes, buf.extend, progress)
    return bytes(buf)


def get_text(url: str, purpose: str, *, max_bytes: int = 2 * 1024 * 1024, params=None, timeout: float = 20) -> str:
    return get_bytes(url, purpose, max_bytes=max_bytes, params=params, timeout=timeout).decode("utf-8", "replace")


def get_json(url: str, purpose: str, *, max_bytes: int = 2 * 1024 * 1024, timeout: float = 20):
    try:
        return json.loads(get_text(url, purpose, max_bytes=max_bytes, timeout=timeout))
    except ValueError as e:
        raise NetError(tr("La respuesta del servidor no es válida.")) from e


def download_to(url: str, purpose: str, dest: Path, *, max_bytes: int, timeout: float = 60, progress=None) -> Path:
    """Descarga a `dest` (primero a un .part; si algo falla, no queda nada a medias)."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    r = _open(url, purpose, timeout=timeout)
    try:
        with open(part, "wb") as fh:
            _read(r, max_bytes, fh.write, progress)
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return dest


def content_length(url: str, purpose: str, timeout: float = 15) -> int | None:
    """Tamaño anunciado por el servidor (sin descargar el archivo), o None."""
    try:
        r = _open(url, purpose, method="HEAD", timeout=timeout)
    except NetError:
        return None
    r.close()
    return int(r.headers.get("Content-Length") or 0) or None
