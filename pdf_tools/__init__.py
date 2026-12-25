# -*- coding: utf-8 -*-
"""
pdf_tools — Herramientas de archivo completo: comprimir, bloquear y desbloquear con contraseña, marca de agua,
aplanar, reparar, convertir a PDF (imágenes, texto, Markdown, HTML, Word/Excel/PowerPoint si hay Office o
LibreOffice) y OCR. Sin dependencias de interfaz. Cada función recibe rutas y devuelve un resultado simple;
los errores esperables (contraseña incorrecta, falta un motor…) llegan como ToolError con un mensaje claro.
"""
from .common import (  # noqa: F401
    ToolError, _open, is_locked, out_path,
)
from .optimize import (  # noqa: F401
    COMPRESS_LEVELS, compress, flatten, repair,
)
from .security import (  # noqa: F401
    PERM_LABELS, inspect_pdf, lock, unlock, verify_signatures,
)
from .stamps import (  # noqa: F401
    PN_FORMATS, PN_POSITIONS, WM_COLORS, _apply_page_numbers, _apply_watermark, _wm_font, number_pages,
    parse_pages, watermark,
)
from .dark_mode import (  # noqa: F401
    INVERT_BACKGROUNDS, _apply_invert, invert_colors,
)
from .compare import (  # noqa: F401
    compare_pdfs,
)
from .office import (  # noqa: F401
    LIBREOFFICE_SIGNER, OFFICE_COM_ENABLED, download_libreoffice_installer, libreoffice_installer_info,
    office_engines, office_to_pdf, run_installer, verify_libreoffice_installer,
)
from .to_pdf import (  # noqa: F401
    HTML_EXT, IMAGE_EXT, MAX_TEXT_PAGES, NATIVE_EXT, OFFICE_EXT, PAGE_SIZES, TEXT_EXT, accepted_extensions,
    convert_one, convert_to_pdf, images_to_pdf, native_to_pdf, supported_extensions, text_to_pdf,
)
from .from_pdf import (  # noqa: F401
    PDF_EXPORT_FORMATS, convert_from_pdf, pdf_to_html, pdf_to_images, pdf_to_text, pdf_to_word,
)
from .ocr_langs import (  # noqa: F401
    DEFAULT_LANGS, LANG_NAMES, TESSDATA_BEST_URL, TESSDATA_FAST_URL, available_languages, best_available,
    best_tessdata_dir, download_language, tessdata_dirs, user_tessdata_dir,
)
from .ocr_image import (  # noqa: F401
    _deskew_scan, _otsu, prepare_image,
)
from .ocr import (  # noqa: F401
    _line_words, _write_invisible_text, align_lines, edited_lines, from_analysis_rect, native_dpi, ocr, ocr_apply,
    ocr_needed_pages, ocr_page_words, page_layout, rapid_available, render_dpi_for, review_text, to_analysis_rect,
)
from .tables import (  # noqa: F401
    _to_cell, tables_to_xlsx,
)
