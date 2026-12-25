# -*- coding: utf-8 -*-
"""Contraseñas, permisos, información del PDF y verificación de firmas."""
import os

import fitz

from .common import ToolError, _open, is_locked, out_path


def lock(path: str, user_pw: str, owner_pw: str = "", allow_print: bool = True, allow_copy: bool = False,
         allow_edit: bool = False, allow_annot: bool = False, password: str = "") -> str:
    """Cifra con AES-256. user_pw: para abrirlo (puede ir vacío si solo se quieren restricciones).
    owner_pw: para quitar las restricciones. Tiene que ser distinta de la de apertura: con la misma, quien abre el
    PDF entra como propietario y las restricciones no se le aplican. Si va vacía se pone una al azar."""
    if not user_pw and not (not allow_print or not allow_copy or not allow_edit or not allow_annot):
        raise ToolError("Escribe una contraseña de apertura o quita algún permiso.")
    if user_pw and owner_pw == user_pw:
        raise ToolError("La contraseña de propietario tiene que ser distinta de la de apertura: si no, los permisos no "
                        "se aplican.")
    perm = int(fitz.PDF_PERM_ACCESSIBILITY)
    if allow_print:
        perm |= int(fitz.PDF_PERM_PRINT) | int(fitz.PDF_PERM_PRINT_HQ)
    if allow_copy:
        perm |= int(fitz.PDF_PERM_COPY)
    if allow_edit:
        perm |= int(fitz.PDF_PERM_MODIFY) | int(fitz.PDF_PERM_ASSEMBLE) | int(fitz.PDF_PERM_FORM)
    if allow_annot:
        perm |= int(fitz.PDF_PERM_ANNOTATE) | int(fitz.PDF_PERM_FORM)
    doc = _open(path, password)
    try:
        dest = out_path(path, "_protegido")
        doc.save(str(dest), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user_pw,
                 owner_pw=owner_pw or os.urandom(16).hex(), permissions=perm, garbage=3, deflate=True)
    finally:
        doc.close()
    return str(dest)


def _has_encrypt_dict(doc) -> bool:
    """El archivo declara cifrado aunque se abra sin contraseña (solo restricciones de uso)."""
    try:
        return doc.xref_get_key(-1, "Encrypt")[0] != "null"
    except Exception:
        return False


def unlock(path: str, password: str = "") -> dict:
    """Quita la protección. Si hace falta contraseña de apertura y no es correcta, ToolError. Las restricciones
    sin contraseña de apertura (no copiar, no imprimir…) se quitan sin más."""
    doc = fitz.open(path)
    try:
        was_encrypted = doc.is_encrypted or _has_encrypt_dict(doc)
        needed = doc.needs_pass
        if needed and (not password or not doc.authenticate(password)):
            raise ToolError("Contraseña incorrecta." if password else "Este PDF necesita su contraseña para abrirse.")
        if not was_encrypted:
            raise ToolError("Este PDF no tiene ninguna protección.")
        dest = out_path(path, "_desbloqueado")
        doc.save(str(dest), encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
    finally:
        doc.close()
    return {"out": str(dest), "needed_password": needed}


# ── Analizar (información del PDF) ──────────────────────────────────────────
PERM_LABELS = (
    (fitz.PDF_PERM_PRINT, "Imprimir"), (fitz.PDF_PERM_PRINT_HQ, "Imprimir en alta calidad"),
    (fitz.PDF_PERM_COPY, "Copiar texto/imágenes"), (fitz.PDF_PERM_MODIFY, "Modificar el contenido"),
    (fitz.PDF_PERM_ANNOTATE, "Anotar"), (fitz.PDF_PERM_FORM, "Rellenar formularios"),
    (fitz.PDF_PERM_ASSEMBLE, "Insertar/quitar/ordenar páginas"), (fitz.PDF_PERM_ACCESSIBILITY, "Accesibilidad"),
)


def _decode_permissions(perm: int) -> list:
    return [label for flag, label in PERM_LABELS if perm & int(flag)]


def inspect_pdf(path: str, password: str = "") -> dict:
    """Examina el PDF y devuelve sus propiedades, sin modificarlo: versión, páginas (tamaño y orientación),
    metadatos, cifrado y permisos, fuentes, imágenes, formulario y marcadores."""
    needed = is_locked(path)
    doc = fitz.open(path)
    try:
        if needed:
            if not password or not doc.authenticate(password):
                raise ToolError("Contraseña incorrecta." if password else
                                "Este PDF necesita su contraseña para abrirse.")
        meta = doc.metadata or {}
        n = len(doc)
        sizes = {}
        for i in range(n):
            r = doc[i].rect
            key = (round(r.width), round(r.height))
            sizes[key] = sizes.get(key, 0) + 1
        page_sizes = [{"width": w, "height": h, "n": c,
                      "orientation": "horizontal" if w > h else "vertical"} for (w, h), c in sizes.items()]
        fonts, images = {}, {}
        for i in range(n):
            for f in doc[i].get_fonts():
                key = (f[3], f[2])
                if key not in fonts:
                    fonts[key] = {"name": f[3], "type": f[2], "embedded": f[1] != "n/a"}
            for im in doc[i].get_images():
                key = im[0]
                if key not in images:
                    images[key] = {"width": im[2], "height": im[3], "colorspace": im[5] or "?"}
        toc = doc.get_toc(simple=True)
        n_widgets = sum(len(list(doc[i].widgets() or [])) for i in range(n)) if doc.is_form_pdf else 0
        was_encrypted = doc.is_encrypted or _has_encrypt_dict(doc)
        return {
            "path": path, "size": os.path.getsize(path), "version": meta.get("format") or "?", "pages": n,
            "page_sizes": page_sizes, "metadata": {k: v for k, v in meta.items() if k not in ("format", "encryption")},
            "needs_password": bool(needed), "encrypted": was_encrypted,
            "permissions": _decode_permissions(doc.permissions) if was_encrypted else [],
            "fonts": sorted(fonts.values(), key=lambda f: f["name"]),
            "n_images": len(images), "images": sorted(images.values(), key=lambda im: -im["width"] * im["height"])[:30],
            "is_form": bool(doc.is_form_pdf), "n_form_fields": n_widgets,
            "n_bookmarks": len(toc), "bookmarks": [t[1] for t in toc[:30]],
            "signed": _looks_signed(doc),
        }
    finally:
        doc.close()


def _looks_signed(doc) -> bool:
    """Hay al menos un campo de firma digital (no dice si es válida: para eso, «Verificar firmas»)."""
    try:
        for i in range(len(doc)):
            for w in (doc[i].widgets() or []):
                if getattr(w, "field_type_string", "") == "Signature":
                    return True
    except Exception:
        pass
    return False


def verify_signatures(path: str, password: str = "") -> dict:
    """Comprueba las firmas digitales de un PDF: quién firmó (según su certificado), cuándo, si la firma es
    íntegra y si el documento se modificó después de firmarlo. No comprueba la cadena de confianza del
    certificado (necesitaría la lista de confianza de la UE, que no está incluida): no dice si el firmante es
    de verdad quien dice ser, ni si la firma es «cualificada» en el sentido legal, solo si el documento está
    tal cual estaba cuando se firmó."""
    import logging
    for name in ("pyhanko_certvalidator", "pyhanko"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
    except ImportError:
        raise ToolError("Falta la librería «pyhanko» para comprobar firmas.")
    try:
        with open(path, "rb") as fh:
            reader = PdfFileReader(fh, strict=False)
            if reader.encrypt_dict is not None:
                res = reader.decrypt(password or "")
                if not res or getattr(res, "value", None) == 0:
                    raise ToolError("Contraseña incorrecta." if password else
                                    "Este PDF necesita su contraseña para abrirse.")
            sigs = list(reader.embedded_signatures)
            out = []
            for sig in sigs:
                try:
                    status = validate_pdf_signature(sig)
                except Exception as e:
                    out.append({"field": sig.field_name, "error": f"No se pudo comprobar: {e}"})
                    continue
                cert = status.signing_cert
                out.append({
                    "field": sig.field_name,
                    "signer": cert.subject.human_friendly if cert else "(desconocido)",
                    "issuer": cert.issuer.human_friendly if cert else "(desconocido)",
                    "signing_time": str(status.signer_reported_dt) if status.signer_reported_dt else None,
                    "intact": bool(status.intact),
                    "crypto_valid": bool(status.valid),
                    "modified_after": status.modification_level.name if status.modification_level else "UNKNOWN",
                    "entire_file": status.coverage.name == "ENTIRE_FILE" if status.coverage else False,
                })
            return {"path": path, "n": len(sigs), "signatures": out}
    except ToolError:
        raise
    except Exception as e:
        raise ToolError("No se han podido leer las firmas de este PDF: {e}", e=e)
