# -*- coding: utf-8 -*-
"""Tablas a Excel."""
import re

from i18n import tr

from .common import ToolError


def tables_to_xlsx(tables: list, dest: str) -> str:
    """Guarda cada tabla en una hoja de Excel. Los números con formato español (3.600,00 €) pasan a ser números y los
    porcentajes, porcentajes; los códigos (08001, cuentas largas) se quedan como texto para no perder cifras."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    if not tables:
        raise ToolError("No hay tablas que guardar.")
    wb = Workbook()
    wb.remove(wb.active)
    for n, rows in enumerate(tables, 1):
        ws = wb.create_sheet(tr("Tabla {n}", n=n))
        for i, r in enumerate(rows, 1):
            for j, text in enumerate(r, 1):
                value = _to_cell(ILLEGAL_CHARACTERS_RE.sub("", str(text or "")))
                if value == "":
                    continue
                cell = ws.cell(row=i, column=j)
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"              # «=…» en un PDF es texto, nunca una fórmula que Excel ejecute
                elif str(text).strip().endswith("%"):
                    cell.number_format = "0.00%" if "," in str(text) else "0%"
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    wb.save(dest)
    return dest


def _to_cell(text: str):
    """Número (int o float; los porcentajes, en tanto por uno) si lo es sin perder nada; si no, el mismo texto."""
    s = (text or "").strip()
    m = re.fullmatch(r"([-+]?)\s?([€$£]?)\s?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?\s?([€$£%]?)", s)
    if not m:
        return s
    whole, dec = m.group(3).replace(".", ""), m.group(4)
    if (len(whole) > 1 and whole[0] == "0") or len(whole) > 15 or m.group(1) == "+":
        return s                                      # código postal, cuenta, teléfono con prefijo: no son cantidades
    num = float(whole + ("." + dec if dec else ""))
    if m.group(1) == "-":
        num = -num
    if m.group(5) == "%":
        return round(num / 100, 10)
    return int(num) if num == int(num) and not dec else num
