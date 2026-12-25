# -*- coding: utf-8 -*-
"""Word, Excel y PowerPoint a PDF con LibreOffice, y su instalador."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .common import ToolError, out_path

# La conversión con el propio Word/Excel/PowerPoint (automatización COM) está DESACTIVADA hasta verificarla: en las
# primeras pruebas fallaba y dejaba procesos de Office abiertos. LibreOffice (línea de comandos) sí está activa.
OFFICE_COM_ENABLED = False


def office_engines() -> dict:
    """Qué programas hay en este equipo para convertir Word/Excel/PowerPoint."""
    found = {"word": False, "excel": False, "powerpoint": False, "libreoffice": None}
    if os.name == "nt":
        for key, prog in (("word", "Word.Application"), ("excel", "Excel.Application"),
                          ("powerpoint", "PowerPoint.Application")):
            try:
                r = subprocess.run(["reg", "query", rf"HKCR\{prog}\CLSID"], capture_output=True, timeout=5,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                found[key] = r.returncode == 0
            except Exception:
                pass
    for cand in (shutil.which("soffice"), shutil.which("libreoffice"),
                 r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                 "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                 str(Path.home() / "Applications" / "LibreOffice.app" / "Contents" / "MacOS" / "soffice")):
        if cand and os.path.exists(cand):
            found["libreoffice"] = cand
            break
    return found


_LO_STABLE_INDEX = "https://download.documentfoundation.org/libreoffice/stable/"


def libreoffice_installer_info() -> dict:
    """Resuelve la última versión estable de LibreOffice para Windows de 64 bits y el tamaño del instalador oficial
    (sin descargar nada). {"version", "url", "filename", "size"}. ToolError si no se puede comprobar (sin internet,
    la página ha cambiado de formato…)."""
    import net
    try:
        index = net.get_text(_LO_STABLE_INDEX, "libreoffice_index", timeout=15)
    except net.NetError as e:
        raise ToolError("No se ha podido comprobar la última versión de LibreOffice: {e}", e=e) from e
    versions = re.findall(r'href="(\d+\.\d+\.\d+)/"', index)
    if not versions:
        raise ToolError("No se ha podido determinar la última versión de LibreOffice.")
    version = max(versions, key=lambda v: tuple(int(x) for x in v.split(".")))
    filename = f"LibreOffice_{version}_Win_x86-64.msi"
    url = f"{_LO_STABLE_INDEX}{version}/win/x86_64/{filename}"
    size = net.content_length(url, "libreoffice_download")
    return {"version": version, "url": url, "filename": filename, "size": size}


def download_libreoffice_installer(info: dict, progress=None) -> str:
    """Descarga el instalador oficial de LibreOffice (el .msi que da `libreoffice_installer_info`) a una carpeta
    temporal. `progress(bytes_recibidos, bytes_totales)` si se da. Devuelve la ruta local del .msi descargado."""
    import net
    dest_dir = Path(tempfile.mkdtemp(prefix="pdfm_lodl_"))
    dest = dest_dir / info["filename"]
    try:
        net.download_to(info["url"], "libreoffice_download", dest, max_bytes=1024 * 1024 * 1024, timeout=60,
                        progress=(lambda done, total: progress(done, total or info.get("size") or 0)) if progress else None)
    except net.NetError as e:
        raise ToolError("No se ha podido descargar el instalador de LibreOffice: {e}", e=e) from e
    try:
        if dest.stat().st_size < 50 * 1024 * 1024:
            raise ToolError("El archivo descargado no parece el instalador de LibreOffice.")
        verify_libreoffice_installer(str(dest))
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return str(dest)


LIBREOFFICE_SIGNER = "The Document Foundation"


def verify_libreoffice_installer(path: str) -> None:
    """Antes de abrir el instalador descargado: comprueba con Windows (Authenticode) que tiene una firma digital
    válida de The Document Foundation. Si no se puede comprobar o no es suya, ToolError y no se abre."""
    if os.name != "nt":
        return
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:PDFM_FILE; "
              "Write-Output ([string]$s.Status); Write-Output ([string]$s.SignerCertificate.Subject)")
    env = dict(os.environ, PDFM_FILE=path)        # la ruta va por variable de entorno, no pegada en el script
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", script], capture_output=True, text=True, timeout=60, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = (r.stdout or "").splitlines()
    except Exception as e:
        raise ToolError("No se ha podido comprobar la firma del instalador de LibreOffice, así que no se abrirá. "
                        "Puedes descargarlo tú desde libreoffice.org.") from e
    status = lines[0].strip() if lines else ""
    subject = lines[1] if len(lines) > 1 else ""
    signed_by_tdf = f"O={LIBREOFFICE_SIGNER}" in subject or f"CN={LIBREOFFICE_SIGNER}" in subject
    if status != "Valid" or not signed_by_tdf:
        raise ToolError("El instalador descargado no tiene una firma válida de The Document Foundation, así que se "
                        "ha borrado sin abrirlo. Puedes descargar LibreOffice tú desde libreoffice.org.")


def run_installer(path: str):
    """Abre el instalador descargado con su propia ventana (como si se hiciera doble clic): el usuario completa la
    instalación él mismo (Siguiente, Instalar, Finalizar), con el control de cuentas de usuario de Windows si hace
    falta. No instala nada en silencio."""
    if os.name == "nt":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


_PS_WORD = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject Word.Application
  $app.Visible = $false; $app.DisplayAlerts = 0
  try { $app.AutomationSecurity = 3 } catch {}
  $doc = $app.Documents.Open($src, $false, $true)
  $doc.ExportAsFixedFormat($dst, 17)
  $doc.Close($false)
} finally { if ($app) { $app.Quit() } }
'''
_PS_EXCEL = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject Excel.Application
  $app.Visible = $false; $app.DisplayAlerts = $false
  try { $app.AutomationSecurity = 3 } catch {}
  $wb = $app.Workbooks.Open($src, 0, $true)
  $wb.ExportAsFixedFormat(0, $dst)
  $wb.Close($false)
} finally { if ($app) { $app.Quit() } }
'''
_PS_PPT = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject PowerPoint.Application
  $p = $app.Presentations.Open($src, -1, 0, 0)
  $p.SaveAs($dst, 32)
  $p.Close()
} finally { if ($app) { $app.Quit() } }
'''


def _kill_office(kind: str):
    exe = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}[kind]
    try:
        subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def office_to_pdf(path: str) -> str:
    """Word/Excel/PowerPoint con el propio Office si está instalado (sin macros, en modo solo lectura) o, si no,
    con LibreOffice. Si no hay ninguno, ToolError explicando qué instalar."""
    ext = Path(path).suffix.lower()
    eng = office_engines()
    kind = ("word" if ext in (".doc", ".docx", ".rtf", ".odt") else
            "excel" if ext in (".xls", ".xlsx", ".ods") else "powerpoint")
    dest = out_path(path, "").with_suffix(".pdf")
    names0 = {"word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint"}
    tried = []
    if eng.get(kind) and OFFICE_COM_ENABLED:
        script = {"word": _PS_WORD, "excel": _PS_EXCEL, "powerpoint": _PS_PPT}[kind]
        env = dict(os.environ, PDFM_SRC=str(Path(path).resolve()), PDFM_DST=str(dest.resolve()))
        try:
            tried.append(names0[kind])
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                "-Command", script], capture_output=True, timeout=180, env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and dest.exists():
                return str(dest)
        except subprocess.TimeoutExpired:
            _kill_office(kind)
            raise ToolError("{app} ha tardado demasiado y se ha cancelado la conversión (¿archivo muy grande o con una "
                            "ventana pendiente de confirmar?).", app=names0[kind])
        except Exception:
            pass
    if eng.get("libreoffice"):
        tmp = tempfile.mkdtemp(prefix="pdfm_lo_")
        try:
            tried.append("LibreOffice")
            subprocess.run([eng["libreoffice"], "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp,
                            str(Path(path).resolve())], capture_output=True, timeout=240,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            made = Path(tmp) / (Path(path).stem + ".pdf")
            if made.exists():
                shutil.move(str(made), str(dest))
                return str(dest)
        except Exception:
            pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if tried:
        raise ToolError("No se pudo convertir con {apps}: el archivo puede estar dañado, protegido con contraseña o ser "
                        "de un formato que ese programa no abre.", apps=" / ".join(tried))
    raise ToolError("Para convertir Word, Excel o PowerPoint hace falta tener LibreOffice (gratuito, libreoffice.org) "
                    "instalado; no lo he encontrado. Mientras tanto, abre el archivo en su programa y guárdalo como "
                    "PDF (Archivo → Guardar como → PDF).")
