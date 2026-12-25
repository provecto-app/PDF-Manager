# -*- coding: utf-8 -*-
"""
backend — Toda la lógica de manipulación de PDF, sin dependencias de UI.
Usada por la interfaz PySide6 (pdf_qt.py). Pensada para reutilizarse igual
desde cualquier otra interfaz futura.
"""
from .common import (  # noqa: F401
    DOWNLOADS, FILE_COLORS, HAS_FITZ, get_page_thumbnail_png, label_for, resource_path, safe_page_count,
)
from .organize import (  # noqa: F401
    MAX_URL_PDF_BYTES, download_pdf_from_url, extract_pages_as_files, merge_pdfs, organize_pdf,
    save_outputs_to_folder, save_outputs_to_zip,
)
from .redact import (  # noqa: F401
    censor_area_in_doc, censor_rect_in_doc, censor_text_in_pdf,
)
from .session import (  # noqa: F401
    doc_from_bytes, open_edit_session, render_doc_page_png, rotate_pages, save_edit_session, snapshot_doc_bytes,
)
from .paragraphs import (  # noqa: F401
    get_page_paragraphs, get_page_text_spans, recolor_text_in_boxes,
)
from .geometry import (  # noqa: F401
    DEFAULT_HF, _doc_geometry, auto_header_footer,
)
from .reflow import (  # noqa: F401
    find_page_numbers,
)
from .replace import (  # noqa: F401
    find_replace_in_pdf, paragraph_edit_adds_pages, render_text_free_clip, replace_paragraph_in_doc,
    replace_text_in_doc,
)
from .lists import (  # noqa: F401
    add_text_box, insert_item_below,
)
from .pages import (  # noqa: F401
    BLANK_HF, delete_pages, has_header_footer, insert_page, insert_pdf_pages, page_background,
    preview_inserted_page,
)
from .metadata import (  # noqa: F401
    clear_metadata, format_pdf_date, read_metadata, write_metadata,
)
from .adjust import (  # noqa: F401
    apply_adjustment_to_pdf, get_adjusted_page_image,
)
from .page_size import (  # noqa: F401
    MM_TO_PT, PAGE_SIZES_MM, adjust_margins_pdf, auto_gap_mm, n_up_pdf, nup_resolved_orientation,
    preview_margins_png, preview_nup_png, preview_resize_png, resize_pdf,
)
