# -*- coding: utf-8 -*-
"""Recorrido guiado de la portada: oscurece la ventana, ilumina una zona cada vez y la explica en un globo.

Sale solo la primera vez que se abre la app; «Saltar» lo cierra por ahora (volverá a salir al abrirla otra vez),
«No mostrar más» y terminarlo lo dan por visto. El botón «?» de la barra lateral lo abre siempre."""
import json

from PySide6.QtCore import Qt, QEvent, QRect, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import theme
from theme import ACCENT, BORDER_STRONG, SURFACE, TEXT, TEXT_SOFT
from i18n import tr
from ui.common import add_shadow

_CONFIG_KEY = "tour_done"
_PAD = 6           # margen alrededor de la zona iluminada
_GAP = 14          # separación entre la zona iluminada y el globo
_BUBBLE_W = 340


# ── «Ya lo vio» (en el mismo config.json que el idioma y el tema) ─────────
def _read_config() -> dict:
    try:
        return json.loads(theme.CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def is_done() -> bool:
    return bool(_read_config().get(_CONFIG_KEY))


def mark_done() -> None:
    try:
        data = _read_config()
        data[_CONFIG_KEY] = True
        theme.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        theme.CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ── Pasos ─────────────────────────────────────────────────────────────────
def home_steps(home) -> list[tuple]:
    """(widgets a iluminar —función que los devuelve—, título, texto). Sin widgets: globo centrado."""
    files = lambda: [home.url_field, home.attach_btn,
                     home.drop_area if home.drop_area.isVisible() else home.file_list]
    return [
        (lambda: [], tr("¡Bienvenido a PDF Manager!"),
         tr("En un minuto te enseñamos dónde está cada cosa. Todo se hace en tu ordenador: "
            "tus PDF no se suben a internet.")),
        (files, tr("Añade tus archivos"),
         tr("Arrastra aquí tus PDF o fotos, pulsa «Añadir archivos» o pega el enlace de un PDF y pulsa Enter. "
            "En la lista puedes arrastrarlos para cambiar el orden y abrirlos con doble clic.")),
        (lambda: [home.nav_scroll], tr("Las herramientas"),
         tr("Están ordenadas por grupos. Puedes pulsar una aunque todavía no hayas añadido nada: "
            "te pedirá el PDF después.")),
        (lambda: [home.search_field], tr("¿No encuentras algo?"),
         tr("Escríbelo aquí: «firmar», «comprimir», «formulario»… También encuentra las funciones "
            "que están dentro del Editor.")),
        (lambda: [home.action_bar], tr("Guardar el resultado"),
         tr("«Guardar como…» guarda una copia de tus archivos y «Unir» los junta en un solo PDF. "
            "«Limpiar todo» vacía la lista para empezar de nuevo.")),
        (lambda: _scrolled_into_view(home.nav_scroll, home.workflows_btn), tr("Workflows"),
         tr("Cada herramienta que aplicas queda apuntada. Guarda esos pasos como workflow y repítelos "
            "con otros archivos en un clic.")),
        (lambda: [home.toolbar_box], tr("Idioma, tema, conexión y ayuda"),
         tr("Envíanos comentarios, cambia el idioma o el modo claro/oscuro, o activa el modo sin conexión "
            "con el globo. Con «?» puedes volver a ver este recorrido cuando quieras.")),
    ]


def _scrolled_into_view(scroll, widget) -> list:
    """Desplaza la lista de herramientas hasta que se vea `widget` (p. ej. «Workflows», que está al final)."""
    scroll.ensureWidgetVisible(widget, 0, 12)
    return [widget]


# ── Capa que oscurece la ventana ──────────────────────────────────────────
class TourOverlay(QWidget):
    def __init__(self, win, steps: list[tuple], on_close=None):
        super().__init__(win)
        self.win = win
        self.steps = steps
        self.on_close = on_close
        self.index = 0
        self.hole = QRect()
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.StrongFocus)

        self.bubble = QFrame(self)
        self.bubble.setObjectName("TourBubble")
        self.bubble.setFixedWidth(_BUBBLE_W)
        self.bubble.setStyleSheet(
            f"QFrame#TourBubble {{ background:{SURFACE}; border:1px solid {BORDER_STRONG}; border-radius:14px; }}"
            f"QFrame#TourBubble QLabel {{ background:transparent; border:none; }}")
        add_shadow(self.bubble, blur=30, dy=8, alpha=120)
        bl = QVBoxLayout(self.bubble)
        bl.setContentsMargins(18, 16, 18, 14)
        bl.setSpacing(8)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet(f"color:{TEXT}; font-size:15px; font-weight:700;")
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setStyleSheet(f"color:{TEXT}; font-size:13px;")
        bl.addWidget(self.title)
        bl.addWidget(self.body)
        bl.addSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.counter = QLabel()
        self.counter.setStyleSheet(f"color:{TEXT_SOFT}; font-size:12px;")
        self.never_btn = QPushButton(tr("No mostrar más"))
        self.never_btn.setObjectName("Flat")
        self.never_btn.setStyleSheet(f"color:{TEXT_SOFT}; padding:6px 4px; font-size:12px;")
        self.never_btn.setToolTip(tr("No volver a enseñar el recorrido al abrir la aplicación. "
                                     "Siempre puedes verlo con el botón «?»."))
        self.never_btn.clicked.connect(lambda: self.finish(remember=True))
        self.skip_btn = QPushButton(tr("Saltar"))
        self.skip_btn.setObjectName("Flat")
        self.skip_btn.setToolTip(tr("Cerrar por ahora; volverá a salir la próxima vez que abras la aplicación."))
        self.skip_btn.clicked.connect(lambda: self.finish(remember=False))
        self.back_btn = QPushButton(tr("Atrás"))
        self.back_btn.setObjectName("Secondary")
        self.back_btn.clicked.connect(self.back)
        self.next_btn = QPushButton()
        self.next_btn.setObjectName("Primary")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self.next)
        row.addWidget(self.counter)
        row.addStretch(1)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        bl.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(self.never_btn)
        row2.addStretch(1)
        row2.addWidget(self.skip_btn)
        bl.addLayout(row2)

        win.installEventFilter(self)
        self.setGeometry(win.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._show_step()

    # ── navegación ──
    def next(self):
        if self.index >= len(self.steps) - 1:
            self.finish(remember=True)
            return
        self.index += 1
        self._show_step()

    def back(self):
        if self.index > 0:
            self.index -= 1
            self._show_step()

    def finish(self, remember: bool):
        if remember:
            mark_done()
        self.win.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        if self.on_close:
            self.on_close()

    # ── colocación ──
    def _target_rect(self) -> QRect:
        rect = QRect()
        for w in self.steps[self.index][0]():
            if w is None or not w.isVisible():
                continue
            top_left = w.mapTo(self.win, w.rect().topLeft())
            rect = rect.united(QRect(top_left, w.size()))
        return rect.adjusted(-_PAD, -_PAD, _PAD, _PAD) if not rect.isNull() else QRect()

    def _show_step(self):
        _, title, text = self.steps[self.index]
        last = self.index == len(self.steps) - 1
        self.title.setText(title)
        self.body.setText(text)
        self.counter.setText(tr("{n} de {total}", n=self.index + 1, total=len(self.steps)))
        self.back_btn.setVisible(self.index > 0)
        self.next_btn.setText(tr("¡A trabajar!") if last else tr("Siguiente"))
        self._place()

    def _place(self):
        self.hole = self._target_rect().intersected(self.rect().adjusted(4, 4, -4, -4))
        lay = self.bubble.layout()
        lay.activate()
        bh = lay.totalHeightForWidth(_BUBBLE_W)           # con el texto ajustado al ancho fijo del globo
        self.bubble.setFixedHeight(bh if bh > 0 else self.bubble.sizeHint().height())
        bw, bh = self.bubble.width(), self.bubble.height()
        W, H = self.width(), self.height()
        h = self.hole
        if h.isNull():
            x, y = (W - bw) // 2, (H - bh) // 2
        else:
            # por orden de preferencia: a la derecha, debajo, encima, a la izquierda
            options = [
                (h.right() + _GAP, h.center().y() - bh // 2, W - h.right() - _GAP >= bw + 8),
                (h.center().x() - bw // 2, h.bottom() + _GAP, H - h.bottom() - _GAP >= bh + 8),
                (h.center().x() - bw // 2, h.top() - _GAP - bh, h.top() - _GAP >= bh + 8),
                (h.left() - _GAP - bw, h.center().y() - bh // 2, h.left() - _GAP >= bw + 8),
            ]
            fits = [(ox, oy) for ox, oy, ok in options if ok]
            # si no cabe por ningún lado (zona enorme), el globo va dentro, abajo a la derecha
            x, y = fits[0] if fits else (h.right() - bw - 16, h.bottom() - bh - 16)
        x = max(8, min(x, W - bw - 8))
        y = max(8, min(y, H - bh - 8))
        self.bubble.move(x, y)
        self.update()

    # ── eventos ──
    def eventFilter(self, obj, event):
        if obj is self.win and event.type() == QEvent.Resize:
            self.setGeometry(self.win.rect())
            QTimer.singleShot(0, self._place)        # espera a que los layouts recoloquen los widgets
        return False

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.finish(remember=False)
        elif key in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.next()
        elif key == Qt.Key_Left:
            self.back()

    def mousePressEvent(self, event):
        event.accept()       # la ventana de debajo no recibe clics mientras dura el recorrido

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        shade = QPainterPath()
        shade.setFillRule(Qt.OddEvenFill)
        shade.addRect(QRectF(self.rect()))
        if not self.hole.isNull():
            shade.addRoundedRect(QRectF(self.hole), 12, 12)
        p.fillPath(shade, QColor(0, 0, 0, 165))
        if not self.hole.isNull():
            pen = QPen(QColor(ACCENT))
            pen.setWidthF(2.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.hole), 12, 12)
        p.end()


def start(win, force: bool = False):
    """Abre el recorrido de la portada. Sin `force`, solo si el usuario no lo ha visto ni lo ha descartado."""
    if not force and is_done():
        return
    if getattr(win, "_tour", None) is not None:
        return
    if QApplication.activeModalWidget() is not None:     # p. ej. «Recuperar trabajo anterior»: esperar
        QTimer.singleShot(600, lambda: start(win, force))
        return
    home = win.home_page
    if win.stack.currentWidget() is not home:
        if not force:
            return
        win.stack.setCurrentWidget(home)
    home.search_field.clear()
    bar = home.nav_scroll.verticalScrollBar()
    scroll_before = bar.value()

    def closed():
        win._tour = None
        bar.setValue(scroll_before)                       # el paso de «Workflows» desplazó la lista
    win._tour = TourOverlay(win, home_steps(home), on_close=closed)
