"""Interfaz gráfica (PyQt6) para Numero OSINT.

Reutiliza todo el motor de análisis, enlaces, dorks, mapa aproximado, APIs
online y exportadores del paquete ``numero_osint`` y añade una ventana nativa con:
  - Entrada de uno o varios números (uno por línea o separados por comas).
  - Región, idioma, enlaces, mapa OSM y consultas online opcionales.
  - Pestañas: Resumen, Mapa, Variantes, Enlaces y redes, Dorks y Online/claves.
  - Enlaces clicables (abrir en navegador/app o copiar).
  - Mapa aproximado con coordenadas, radio y enlaces a OpenStreetMap/Google Maps.
  - Dorks ampliados con filtro por categoría y selector de motor de búsqueda.
  - Exportación a HTML, JSON, CSV, Markdown y TXT de enlaces.
  - Configuración de claves API (Numverify, Veriphone, AbstractAPI).
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from . import report as report_mod
from .cli import CONFIG_PATH, build_report, build_result, read_batch
from .links import SEARCH_ENGINES
from .online import PROVIDERS

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

REGIONS: list[tuple[str, str | None]] = [
    ("— Sin región (usar prefijo +) —", None),
    ("España (ES)", "ES"),
    ("México (MX)", "MX"),
    ("Argentina (AR)", "AR"),
    ("Colombia (CO)", "CO"),
    ("Chile (CL)", "CL"),
    ("Perú (PE)", "PE"),
    ("Venezuela (VE)", "VE"),
    ("Ecuador (EC)", "EC"),
    ("Bolivia (BO)", "BO"),
    ("Paraguay (PY)", "PY"),
    ("Uruguay (UY)", "UY"),
    ("Cuba (CU)", "CU"),
    ("República Dominicana (DO)", "DO"),
    ("Guatemala (GT)", "GT"),
    ("Honduras (HN)", "HN"),
    ("El Salvador (SV)", "SV"),
    ("Nicaragua (NI)", "NI"),
    ("Costa Rica (CR)", "CR"),
    ("Panamá (PA)", "PA"),
    ("Puerto Rico (PR)", "PR"),
    ("Estados Unidos (US)", "US"),
    ("Canadá (CA)", "CA"),
    ("Brasil (BR)", "BR"),
    ("Reino Unido (GB)", "GB"),
    ("Francia (FR)", "FR"),
    ("Alemania (DE)", "DE"),
    ("Italia (IT)", "IT"),
    ("Portugal (PT)", "PT"),
    ("Países Bajos (NL)", "NL"),
    ("Bélgica (BE)", "BE"),
    ("Suiza (CH)", "CH"),
    ("Marruecos (MA)", "MA"),
    ("Argelia (DZ)", "DZ"),
]

STATUS_COLORS = {"green": "#4ade80", "yellow": "#facc15", "red": "#f87171"}


def load_keys() -> dict[str, str]:
    """Claves API desde variables de entorno y ``config.json`` (entorno gana)."""
    config: dict[str, Any] = {}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            config = raw
    except (OSError, ValueError):
        pass

    keys: dict[str, str] = {}
    for name, meta in PROVIDERS.items():
        value: str | None = None
        nested = config.get("keys")
        if isinstance(nested, dict) and nested.get(name):
            value = str(nested[name])
        if not value:
            for candidate in (name, meta["env"]):
                if config.get(candidate):
                    value = str(config[candidate])
                    break
        env_value = os.environ.get(meta["env"])
        if env_value:
            value = env_value
        if value and value.strip():
            keys[name] = value.strip()
    return keys


def links_text(report: dict[str, Any]) -> str:
    """Genera un TXT sencillo con los enlaces de todos los números."""
    blocks: list[str] = []
    for result in report.get("results") or []:
        analysis = result.get("analysis") or {}
        raw = result.get("input") or analysis.get("input") or ""
        if not analysis.get("parsed"):
            blocks.append(
                f"{raw}\n  (entrada no válida: {analysis.get('error') or 'formato no reconocido'})"
            )
            continue
        e164 = (analysis.get("formats") or {}).get("e164") or raw
        lines = [e164]
        links = result.get("links") or {}
        for item in links.get("platforms") or []:
            kind = "directo" if item.get("kind") == "direct" else "búsqueda"
            lines.append(f"  {item.get('name', '')} ({kind}): {item.get('url', '')}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# Hilo de análisis (para no bloquear la interfaz con las APIs online)
# ---------------------------------------------------------------------------


class AnalyzeWorker(QThread):
    done = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(
        self,
        numbers: list[str],
        *,
        region: str | None,
        lang: str,
        links_enabled: bool,
        online_enabled: bool,
        geo_enabled: bool = False,
        keys: dict[str, str],
        timeout: float = 12.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.numbers = list(numbers)
        self.region = region
        self.lang = lang
        self.links_enabled = links_enabled
        self.online_enabled = online_enabled
        self.geo_enabled = geo_enabled
        self.keys = dict(keys)
        self.timeout = timeout

    def run(self) -> None:  # noqa: D401
        try:
            results: list[dict[str, Any]] = []
            for raw in self.numbers:
                results.append(
                    build_result(
                        raw,
                        region=self.region,
                        lang=self.lang,
                        links_enabled=self.links_enabled,
                        online_enabled=self.online_enabled,
                        geo_enabled=self.geo_enabled,
                        keys=self.keys,
                        online_timeout=self.timeout,
                    )
                )
            self.done.emit(results)
        except Exception as exc:  # salvaguarda defensiva
            self.failed.emit(str(exc))


# ---------------------------------------------------------------------------
# Estilo (tema oscuro similar al informe HTML)
# ---------------------------------------------------------------------------

STYLE = """
* { font-family: "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif; font-size: 13px; }
QMainWindow, QWidget#root { background-color: #0b0f17; }
QWidget { color: #e6edf3; }
QFrame#card { background-color: #111827; border: 1px solid #1f2a3a; border-radius: 12px; }
QLabel#appTitle { font-size: 25px; font-weight: 800; color: #7dd3fc; }
QLabel#appSubtitle { color: #9aa7b8; font-size: 12px; }
QLabel#hint { color: #9aa7b8; font-size: 12px; }
QLabel#sectionLabel { color: #93c5fd; font-weight: 700; font-size: 12px; }
QLabel#summaryHeader { background-color: #0d1420; border: 1px solid #1f2a3a; border-radius: 10px; padding: 12px 14px; }
QLabel#mapWarning {
    background-color: #2a2110; border: 1px solid #a16207; border-radius: 8px;
    padding: 9px 11px; color: #fde68a; font-size: 12px;
}
QPlainTextEdit, QLineEdit, QComboBox {
    background-color: #0d1420; border: 1px solid #263244; border-radius: 8px;
    padding: 7px 10px; color: #e6edf3; selection-background-color: #1d4ed8;
}
QPlainTextEdit { font-size: 14px; padding: 8px 10px; }
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus { border-color: #38bdf8; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow {
    image: none; width: 0px; height: 0px;
    border-left: 5px solid transparent; border-right: 5px solid transparent;
    border-top: 6px solid #93c5fd; margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: #111827; color: #e6edf3; border: 1px solid #263244;
    selection-background-color: #1e3a5f; selection-color: #ffffff; outline: none;
}
QPushButton, QToolButton {
    background-color: #1f2937; border: 1px solid #334155; border-radius: 8px;
    padding: 7px 14px; color: #e6edf3; font-weight: 600;
}
QPushButton:hover, QToolButton:hover { background-color: #273449; border-color: #38bdf8; }
QPushButton:pressed, QToolButton:pressed { background-color: #1e293b; }
QPushButton:disabled, QToolButton:disabled { color: #64748b; background-color: #0f1725; border-color: #1f2a3a; }
QPushButton#primary { background-color: #0369a1; border-color: #0284c7; color: #ffffff; }
QPushButton#primary:hover { background-color: #0284c7; border-color: #38bdf8; }
QPushButton#primary:disabled { background-color: #0c2a3d; color: #5b7a8c; border-color: #12354a; }
QPushButton#small { padding: 3px 9px; font-size: 11px; border-radius: 6px; }
QToolButton::menu-indicator { image: none; }
QListWidget {
    background-color: #0d1420; border: 1px solid #1f2a3a; border-radius: 8px;
    padding: 4px; outline: none;
}
QListWidget::item { padding: 8px 9px; border-radius: 6px; margin: 1px 0; }
QListWidget::item:hover { background-color: #16233a; }
QListWidget::item:selected { background-color: #1e3a5f; color: #ffffff; }
QTableWidget {
    background-color: #0d1420; alternate-background-color: #0f1725; border: 1px solid #1f2a3a;
    border-radius: 8px; gridline-color: #1b2536; selection-background-color: #1e3a5f;
    selection-color: #ffffff; outline: none;
}
QTableWidget::item { padding: 2px 8px; }
QHeaderView::section {
    background-color: #111827; color: #93c5fd; border: none; border-bottom: 1px solid #1f2a3a;
    padding: 7px 8px; font-weight: 700; font-size: 11px;
}
QTableCornerButton::section { background-color: #111827; border: none; }
QTabWidget::pane { border: 1px solid #1f2a3a; border-radius: 10px; background-color: #111827; top: -1px; }
QTabBar::tab {
    background: #0d1420; color: #93a4b8; padding: 8px 15px; border: 1px solid #1f2a3a;
    border-bottom: none; border-top-left-radius: 8px; border-top-right-radius: 8px;
    margin-right: 3px; font-weight: 600;
}
QTabBar::tab:hover { color: #cbd5e1; }
QTabBar::tab:selected { background: #111827; color: #7dd3fc; border-color: #263244; }
QCheckBox { spacing: 6px; color: #cbd5e1; }
QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px; border: 1px solid #475569; background: #0d1420;
}
QCheckBox::indicator:checked { background-color: #0ea5e9; border-color: #38bdf8; }
QStatusBar { background-color: #0d1420; color: #9aa7b8; border-top: 1px solid #1f2a3a; }
QStatusBar::item { border: none; }
QToolTip { background-color: #1f2937; color: #e6edf3; border: 1px solid #38bdf8; padding: 4px; }
QMenu { background-color: #111827; border: 1px solid #263244; padding: 4px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 4px; }
QMenu::item:selected { background-color: #1e3a5f; }
QSplitter::handle { background-color: transparent; width: 8px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #263244; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #38bdf8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #263244; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
"""


# ---------------------------------------------------------------------------
# Vista esquemática del mapa aproximado
# ---------------------------------------------------------------------------


class MapPreview(QWidget):
    """Dibuja una vista esquemática de la zona aproximada del número.

    No es un mapa real ni una ubicación exacta: representa el punto aproximado
    y el radio de incertidumbre. Los mapas reales se abren en el navegador
    mediante los enlaces a OpenStreetMap y Google Maps.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip(
            "Vista esquemática de la zona aproximada. No es la ubicación real del "
            "dispositivo ni una posición exacta."
        )
        self._data: dict[str, Any] | None = None
        self._reason = ""

    def set_data(self, data: dict[str, Any] | None) -> None:
        if data and data.get("available"):
            self._data = dict(data)
            self._reason = ""
        else:
            self._data = None
            self._reason = str((data or {}).get("reason") or "")
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#1f2a3a"), 1))
        painter.setBrush(QColor("#0d1420"))
        painter.drawRoundedRect(frame, 12, 12)

        inner = frame.adjusted(10, 10, -10, -10)
        painter.save()
        painter.setClipRect(inner)

        # Rejilla de fondo
        step = 32
        painter.setPen(QPen(QColor("#142033"), 1))
        x = inner.left() + step
        while x < inner.right():
            painter.drawLine(QPointF(x, inner.top()), QPointF(x, inner.bottom()))
            x += step
        y = inner.top() + step
        while y < inner.bottom():
            painter.drawLine(QPointF(inner.left(), y), QPointF(inner.right(), y))
            y += step

        center = QPointF(inner.center().x(), inner.center().y() + 10)
        painter.setPen(QPen(QColor("#1f3350"), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(inner.left(), center.y()), QPointF(inner.right(), center.y()))
        painter.drawLine(QPointF(center.x(), inner.top()), QPointF(center.x(), inner.bottom()))

        data = self._data
        align = Qt.AlignmentFlag
        if data is None:
            font = painter.font()
            font.setPointSize(34)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#64748b"))
            painter.drawText(
                QRectF(inner.left(), center.y() - 72, inner.width(), 70),
                int(align.AlignHCenter | align.AlignBottom),
                "?",
            )
            font.setPointSize(11)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#9aa7b8"))
            painter.drawText(
                QRectF(inner.left() + 12, center.y() + 8, inner.width() - 24, 26),
                int(align.AlignHCenter | align.AlignTop),
                "Sin coordenadas aproximadas",
            )
            if self._reason:
                font.setPointSize(9)
                font.setBold(False)
                painter.setFont(font)
                painter.setPen(QColor("#64748b"))
                painter.drawText(
                    QRectF(inner.left() + 12, center.y() + 38, inner.width() - 24, 80),
                    int(
                        align.AlignHCenter
                        | align.AlignTop
                        | Qt.TextFlag.TextWordWrap
                    ),
                    self._reason,
                )
        else:
            try:
                radius = float(data.get("radius_km") or 0)
            except (TypeError, ValueError):
                radius = 0.0
            base = min(inner.width(), inner.height()) * 0.30

            # Halo y anillos de aproximación
            halo = QColor("#0ea5e9")
            halo.setAlpha(26)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(center, base, base)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#38bdf8"), 1.4, Qt.PenStyle.DashLine))
            painter.drawEllipse(center, base, base)
            painter.setPen(QPen(QColor("#1e5f86"), 1, Qt.PenStyle.DotLine))
            painter.drawEllipse(center, base * 0.66, base * 0.66)
            painter.drawEllipse(center, base * 0.33, base * 0.33)

            # Marcador central
            glow = QColor("#38bdf8")
            glow.setAlpha(55)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(center, 14, 14)
            painter.setPen(QPen(QColor("#e0f2fe"), 2))
            painter.setBrush(QColor("#0284c7"))
            painter.drawEllipse(center, 6, 6)

            font = painter.font()
            font.setPointSize(8)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#64748b"))
            painter.drawText(
                QRectF(inner.left() + 8, inner.top() + 6, inner.width() - 92, 18),
                int(align.AlignLeft | align.AlignVCenter),
                "VISTA ESQUEMÁTICA · ZONA APROXIMADA",
            )

            # Distintivo de fuente (OSM u offline)
            online = bool(data.get("online"))
            badge_text = "OSM" if online else "OFFLINE"
            badge_rect = QRectF(inner.right() - 76, inner.top() + 5, 68, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#14532d") if online else QColor("#1e3a5f"))
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setPen(QColor("#86efac") if online else QColor("#93c5fd"))
            painter.drawText(badge_rect, int(align.AlignCenter), badge_text)

            radius_text = f"radio ~{radius:.1f} km" if radius else "radio aproximado"
            radius_rect = QRectF(inner.center().x() - 110, center.y() - base - 16, 220, 22)
            painter.setPen(QColor("#7dd3fc"))
            painter.drawText(
                radius_rect, int(align.AlignHCenter | align.AlignBottom), radius_text
            )

            try:
                lat = float(data.get("latitude"))
                lon = float(data.get("longitude"))
                coords = f"{lat:.4f}, {lon:.4f}"
            except (TypeError, ValueError):
                coords = f"{data.get('latitude')}, {data.get('longitude')}"
            font.setPointSize(11)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#7dd3fc"))
            painter.drawText(
                QRectF(inner.left() + 8, inner.bottom() - 42, inner.width() - 16, 20),
                int(align.AlignLeft | align.AlignVCenter),
                coords,
            )

            zone = str(data.get("label") or "")
            if zone:
                font.setPointSize(9)
                font.setBold(False)
                painter.setFont(font)
                painter.setPen(QColor("#9aa7b8"))
                elided = painter.fontMetrics().elidedText(
                    zone, Qt.TextElideMode.ElideRight, int(inner.width() - 20)
                )
                painter.drawText(
                    QRectF(inner.left() + 8, inner.bottom() - 22, inner.width() - 16, 18),
                    int(align.AlignLeft | align.AlignVCenter),
                    elided,
                )

        painter.restore()
        painter.end()


# ---------------------------------------------------------------------------
# Ventana principal
# ---------------------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Numero OSINT — Investigación de números")
        self.setWindowIcon(QIcon.fromTheme("utilities-terminal"))
        self.resize(1240, 880)
        self.setMinimumSize(980, 680)

        self.results: list[dict[str, Any]] = []
        self.worker: AnalyzeWorker | None = None
        self.keys: dict[str, str] = load_keys()
        self.key_fields: dict[str, QLineEdit] = {}
        self._visible_dorks: list[dict[str, Any]] = []
        self._current_map: dict[str, Any] | None = None
        self._pending_notice = ""

        self._build_ui()
        self._apply_style()
        self._reset_views()

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(self._on_analyze)
        shortcut2 = QShortcut(QKeySequence("Ctrl+Enter"), self)
        shortcut2.activated.connect(self._on_analyze)

    # ------------------------------------------------------------------
    # Construcción de la interfaz
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 16, 20, 10)
        root.setSpacing(12)

        # Cabecera
        title = QLabel("Numero OSINT")
        title.setObjectName("appTitle")
        subtitle = QLabel(
            "Investigación pasiva de números de teléfono · metadatos, mapa aproximado, "
            "enlaces directos a redes, dorks y APIs opcionales"
        )
        subtitle.setObjectName("appSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        # Tarjeta de entrada
        root.addWidget(self._build_input_card())

        # Zona central: lista de números + pestañas de detalle
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_list_panel())

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_summary_tab(), "Resumen")
        self._map_tab = self._build_map_tab()
        self.tabs.addTab(self._map_tab, "Mapa")
        self.tabs.addTab(self._build_variants_tab(), "Variantes")
        self.tabs.addTab(self._build_links_tab(), "Enlaces y redes")
        self.tabs.addTab(self._build_dorks_tab(), "Dorks")
        self.tabs.addTab(self._build_online_tab(), "Online y claves")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 900])
        root.addWidget(splitter, 1)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage(
            f"Listo · Numero OSINT v{__version__} · Introduce un número y pulsa «Analizar»."
        )

    def _build_input_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # Fila 1: número(s)
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        lbl = QLabel("Número(s)")
        lbl.setObjectName("sectionLabel")
        lbl.setFixedWidth(72)
        row1.addWidget(lbl)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText(
            "Ej.: +34 600 11 22 33   ·   Pega varios: uno por línea o separados por comas   ·   Ctrl+Enter para analizar"
        )
        self.input.setFixedHeight(78)
        self.input.setTabChangesFocus(True)
        row1.addWidget(self.input, 1)
        layout.addLayout(row1)

        # Fila 2: opciones
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        lbl_region = QLabel("Región")
        lbl_region.setObjectName("sectionLabel")
        row2.addWidget(lbl_region)
        self.region_combo = QComboBox()
        self.region_combo.setMinimumWidth(250)
        for label, code in REGIONS:
            self.region_combo.addItem(label, code)
        self.region_combo.setToolTip(
            "Región para números escritos sin prefijo internacional (ej. 600111222 → España)."
        )
        row2.addWidget(self.region_combo)

        lbl_lang = QLabel("Idioma")
        lbl_lang.setObjectName("sectionLabel")
        row2.addSpacing(6)
        row2.addWidget(lbl_lang)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Español", "es")
        self.lang_combo.addItem("English", "en")
        row2.addWidget(self.lang_combo)

        row2.addSpacing(10)
        self.chk_links = QCheckBox("Enlaces OSINT, dorks y redes")
        self.chk_links.setChecked(True)
        self.chk_links.setToolTip(
            "Genera los enlaces directos, las búsquedas en redes y los dorks ampliados."
        )
        row2.addWidget(self.chk_links)
        row2.addStretch(1)
        layout.addLayout(row2)

        # Fila 2b: opciones de red (mapa OSM y APIs online)
        row2b = QHBoxLayout()
        row2b.setSpacing(10)
        self.chk_geo = QCheckBox("Afinar mapa con OpenStreetMap (online)")
        self.chk_geo.setToolTip(
            "Sin marcar: coordenadas aproximadas del país (centroide offline). "
            "Marcado: afina la zona con OpenStreetMap Nominatim (máximo 1 petición/s)."
        )
        row2b.addWidget(self.chk_geo)
        row2b.addSpacing(10)
        self.chk_online = QCheckBox("Consultas online (requiere clave API)")
        self.chk_online.setToolTip(
            "Consulta Numverify, Veriphone y AbstractAPI usando las claves de la pestaña «Online y claves»."
        )
        row2b.addWidget(self.chk_online)
        row2b.addStretch(1)
        layout.addLayout(row2b)

        # Fila 3: botones
        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.btn_analyze = QPushButton("Analizar")
        self.btn_analyze.setObjectName("primary")
        self.btn_analyze.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_analyze.clicked.connect(self._on_analyze)
        row3.addWidget(self.btn_analyze)

        self.btn_batch = QPushButton("Cargar lote…")
        self.btn_batch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch.setToolTip("Carga un archivo .txt o .csv con números (uno por línea o extraídos de un CSV).")
        self.btn_batch.clicked.connect(self._on_load_batch)
        row3.addWidget(self.btn_batch)

        self.btn_clear = QPushButton("Limpiar")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(self._on_clear)
        row3.addWidget(self.btn_clear)
        row3.addStretch(1)

        self.btn_export = QToolButton()
        self.btn_export.setText("Exportar ▾")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_export.setEnabled(False)
        export_menu = QMenu(self.btn_export)
        for label, fmt in (
            ("Informe HTML…", "html"),
            ("JSON…", "json"),
            ("CSV…", "csv"),
            ("Markdown…", "md"),
            ("Enlaces (TXT)…", "txt"),
        ):
            action = export_menu.addAction(label)
            action.triggered.connect(lambda _checked=False, f=fmt: self._export(f))
        self.btn_export.setMenu(export_menu)
        row3.addWidget(self.btn_export)
        layout.addLayout(row3)

        return card

    def _build_list_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("card")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.list_label = QLabel("Números analizados (0)")
        self.list_label.setObjectName("sectionLabel")
        layout.addWidget(self.list_label)
        self.list = QListWidget()
        self.list.setToolTip("Selecciona un número para ver su detalle.")
        self.list.currentRowChanged.connect(self._on_select_row)
        layout.addWidget(self.list, 1)
        hint = QLabel("Los colores indican: verde válido, amarillo posible, rojo no válido.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return panel

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.horizontalHeader().setHighlightSections(False)
        table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        return table

    def _build_summary_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.summary_header = QLabel()
        self.summary_header.setObjectName("summaryHeader")
        self.summary_header.setTextFormat(Qt.TextFormat.RichText)
        self.summary_header.setWordWrap(True)
        layout.addWidget(self.summary_header)

        self.summary_table = self._make_table(["Campo", "Valor"])
        self.summary_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.summary_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.summary_table.verticalHeader().setDefaultSectionSize(30)
        self.summary_table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        layout.addWidget(self.summary_table, 1)

        hint = QLabel("Doble clic en una fila para copiar su valor. Los datos son metadatos offline (phonenumbers).")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return tab

    def _build_map_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.map_header = QLabel()
        self.map_header.setObjectName("summaryHeader")
        self.map_header.setTextFormat(Qt.TextFormat.RichText)
        self.map_header.setWordWrap(True)
        layout.addWidget(self.map_header)

        self.map_alert = QLabel()
        self.map_alert.setObjectName("mapWarning")
        self.map_alert.setWordWrap(True)
        self.map_alert.hide()
        layout.addWidget(self.map_alert)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.map_preview = MapPreview()
        body.addWidget(self.map_preview, 3)

        self.map_side = QWidget()
        side = QVBoxLayout(self.map_side)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(8)
        self.map_table = self._make_table(["Campo", "Valor"])
        self.map_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.map_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.map_table.setWordWrap(True)
        self.map_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.map_table.verticalHeader().setDefaultSectionSize(30)
        self.map_table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        side.addWidget(self.map_table, 1)

        buttons = QGridLayout()
        buttons.setHorizontalSpacing(6)
        buttons.setVerticalSpacing(6)
        self.btn_map_osm = QPushButton("Abrir en OpenStreetMap")
        self.btn_map_osm.setObjectName("small")
        self.btn_map_osm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_osm.clicked.connect(lambda: self._open_map_link("openstreetmap_url"))
        self.btn_map_google = QPushButton("Abrir en Google Maps")
        self.btn_map_google.setObjectName("small")
        self.btn_map_google.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_google.clicked.connect(lambda: self._open_map_link("google_maps_url"))
        self.btn_map_copy = QPushButton("Copiar coordenadas")
        self.btn_map_copy.setObjectName("small")
        self.btn_map_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_copy.clicked.connect(self._copy_map_coordinates)
        self.btn_map_link = QPushButton("Copiar enlace OSM")
        self.btn_map_link.setObjectName("small")
        self.btn_map_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map_link.clicked.connect(self._copy_map_link)
        buttons.addWidget(self.btn_map_osm, 0, 0)
        buttons.addWidget(self.btn_map_google, 0, 1)
        buttons.addWidget(self.btn_map_copy, 1, 0)
        buttons.addWidget(self.btn_map_link, 1, 1)
        buttons.setColumnStretch(0, 1)
        buttons.setColumnStretch(1, 1)
        side.addLayout(buttons)
        body.addWidget(self.map_side, 2)
        layout.addLayout(body, 1)

        self.map_note = QLabel()
        self.map_note.setObjectName("hint")
        self.map_note.setWordWrap(True)
        layout.addWidget(self.map_note)

        hint = QLabel(
            "Los botones abren OpenStreetMap o Google Maps en el navegador. Las coordenadas "
            "son siempre aproximadas: nunca indican la ubicación exacta del dispositivo."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return tab

    def _build_variants_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        hint = QLabel("Representaciones del número para buscar en fuentes públicas. Doble clic para copiar un valor.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.variants_table = self._make_table(["Formato", "Valor"])
        self.variants_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.variants_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.variants_table.verticalHeader().setDefaultSectionSize(30)
        self.variants_table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        layout.addWidget(self.variants_table, 1)
        return tab

    def _build_links_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        hint = QLabel(
            "Enlaces vinculados al número. «Directo» abre la app o el chat con ese número "
            "(WhatsApp, Telegram, Signal, Viber, FaceTime, Skype, llamar, SMS). "
            "«Búsqueda» consulta la red social usando el número."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.links_note = QLabel()
        self.links_note.setObjectName("hint")
        self.links_note.setWordWrap(True)
        layout.addWidget(self.links_note)
        self.links_table = self._make_table(["Tipo", "Plataforma", "Enlace", "Acciones"])
        self.links_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.links_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.links_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.links_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Fixed
        )
        self.links_table.setColumnWidth(3, 160)
        layout.addWidget(self.links_table, 1)
        return tab

    def _build_dorks_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        lbl = QLabel("Motor de búsqueda")
        lbl.setObjectName("sectionLabel")
        top.addWidget(lbl)
        self.engine_combo = QComboBox()
        for name, _template in SEARCH_ENGINES:
            self.engine_combo.addItem(name)
        self.engine_combo.setMinimumWidth(140)
        self.engine_combo.setToolTip("Motor que se usará al pulsar «Buscar» en una consulta.")
        top.addWidget(self.engine_combo)
        top.addSpacing(12)
        lbl_cat = QLabel("Categoría")
        lbl_cat.setObjectName("sectionLabel")
        top.addWidget(lbl_cat)
        self.dork_category_combo = QComboBox()
        self.dork_category_combo.setMinimumWidth(250)
        self.dork_category_combo.setToolTip("Filtra las consultas por categoría.")
        self.dork_category_combo.currentIndexChanged.connect(self._apply_dork_filter)
        top.addWidget(self.dork_category_combo, 1)
        layout.addLayout(top)

        hint = QLabel(
            "Dorks ampliados: redes, documentos, nube, código, boletines oficiales, directorios, "
            "filtraciones, spam y específicos del país. Pulsa «Buscar» o doble clic para copiar."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.dorks_note = QLabel()
        self.dorks_note.setObjectName("hint")
        self.dorks_note.setWordWrap(True)
        layout.addWidget(self.dorks_note)
        self.dorks_table = self._make_table(["Categoría", "Consulta", "Acciones"])
        self.dorks_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dorks_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.dorks_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Fixed
        )
        self.dorks_table.setColumnWidth(2, 96)
        self.dorks_table.cellDoubleClicked.connect(self._on_dork_double_clicked)
        layout.addWidget(self.dorks_table, 1)
        return tab

    def _build_online_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        title = QLabel("Claves API (opcionales)")
        title.setObjectName("sectionLabel")
        layout.addWidget(title)
        hint = QLabel(
            "Las consultas online solo se hacen si marcas «Consultas online» al analizar y hay clave. "
            "Se guardan en ~/.config/numero-osint/config.json. Las variables de entorno tienen prioridad."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        for row, (name, meta) in enumerate(PROVIDERS.items()):
            label = QLabel(meta["label"])
            label.setObjectName("sectionLabel")
            label.setFixedWidth(190)
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setPlaceholderText(f"Clave de {meta['label']}…")
            edit.setToolTip(f"{meta.get('free', '')} · {meta.get('docs', '')}")
            edit.setText(self.keys.get(name, ""))
            env_label = QLabel(meta["env"])
            env_label.setObjectName("hint")
            self.key_fields[name] = edit
            grid.addWidget(label, row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(env_label, row, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.chk_show_keys = QCheckBox("Mostrar claves")
        self.chk_show_keys.toggled.connect(self._toggle_show_keys)
        btn_row.addWidget(self.chk_show_keys)
        btn_row.addStretch(1)
        btn_save = QPushButton("Guardar claves")
        btn_save.setObjectName("primary")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._save_keys)
        btn_row.addWidget(btn_save)
        btn_clear = QPushButton("Borrar claves guardadas")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setToolTip(
            "Borra las claves de config.json. Las variables de entorno configuradas siguen activas."
        )
        btn_clear.clicked.connect(self._clear_keys)
        btn_row.addWidget(btn_clear)
        layout.addLayout(btn_row)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #1f2a3a; background-color: #1f2a3a; max-height: 1px;")
        layout.addWidget(sep)

        results_title = QLabel("Resultados online de este número")
        results_title.setObjectName("sectionLabel")
        layout.addWidget(results_title)
        self.online_info = QLabel()
        self.online_info.setObjectName("hint")
        self.online_info.setWordWrap(True)
        layout.addWidget(self.online_info)
        self.online_table = self._make_table(["Proveedor", "Estado", "Resumen"])
        self.online_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.online_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.online_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.online_table, 1)
        return tab

    def _apply_style(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyle("Fusion")
        self.setStyleSheet(STYLE)

    # ------------------------------------------------------------------
    # Utilidades de UI
    # ------------------------------------------------------------------

    def _current_result(self) -> dict[str, Any] | None:
        row = self.list.currentRow()
        if 0 <= row < len(self.results):
            return self.results[row]
        return None

    def _open_url(self, url: str) -> None:
        if not url:
            return
        if QDesktopServices.openUrl(QUrl(url)):
            self.statusBar().showMessage(f"Abriendo: {url}", 4000)
        else:
            QMessageBox.warning(
                self,
                "No se pudo abrir",
                f"No se pudo abrir el enlace:\n{url}\n\n"
                "Puedes usar el botón «Copiar» y pegarlo en tu navegador.",
            )

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        preview = text if len(text) <= 90 else text[:87] + "…"
        self.statusBar().showMessage(f"Copiado al portapapeles: {preview}", 4000)

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        table = self.sender()
        if isinstance(table, QTableWidget):
            item = table.item(row, col)
            if item is not None and item.text():
                self._copy(item.text())

    def _on_dork_double_clicked(self, row: int, col: int) -> None:
        if 0 <= row < len(self._visible_dorks):
            self._copy(str(self._visible_dorks[row].get("query", "")))

    def _small_buttons(self, url: str) -> QWidget:
        widget = QWidget()
        widget.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(4)
        btn_open = QPushButton("Abrir")
        btn_open.setObjectName("small")
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(lambda _checked=False, u=url: self._open_url(u))
        btn_copy = QPushButton("Copiar")
        btn_copy.setObjectName("small")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.clicked.connect(lambda _checked=False, u=url: self._copy(u))
        layout.addWidget(btn_open)
        layout.addWidget(btn_copy)
        return widget

    def _dork_button(self, dork: dict[str, Any]) -> QWidget:
        widget = QWidget()
        widget.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(4)
        btn = QPushButton("Buscar")
        btn.setObjectName("small")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _checked=False, d=dork: self._open_dork(d))
        layout.addWidget(btn)
        return widget

    def _open_dork(self, dork: dict[str, Any]) -> None:
        engine = self.engine_combo.currentText()
        url = (dork.get("links") or {}).get(engine) or dork.get("google") or ""
        if url:
            self._open_url(url)

    def _open_map_link(self, key: str) -> None:
        map_data = self._current_map or {}
        url = str(map_data.get(key) or "")
        if url:
            self._open_url(url)

    def _copy_map_coordinates(self) -> None:
        map_data = self._current_map or {}
        lat = map_data.get("latitude")
        lon = map_data.get("longitude")
        if lat is None or lon is None:
            return
        try:
            text = f"{float(lat):.4f}, {float(lon):.4f}"
        except (TypeError, ValueError):
            text = f"{lat}, {lon}"
        self._copy(text)

    def _copy_map_link(self) -> None:
        map_data = self._current_map or {}
        url = str(map_data.get("openstreetmap_url") or "")
        if url:
            self._copy(url)

    # ------------------------------------------------------------------
    # Acciones: analizar, lote, limpiar, exportar
    # ------------------------------------------------------------------

    def _on_analyze(self) -> None:
        if self.worker is not None:
            return
        text = self.input.toPlainText().strip()
        if not text:
            QMessageBox.information(
                self, "Numero OSINT", "Introduce al menos un número de teléfono para analizar."
            )
            return
        numbers = [part.strip() for part in re.split(r"[,;\n]+", text) if part.strip()]
        if not numbers:
            return
        self._start_analysis(numbers)

    def _start_analysis(self, numbers: list[str]) -> None:
        links_enabled = self.chk_links.isChecked()
        online_wanted = self.chk_online.isChecked()
        geo_enabled = self.chk_geo.isChecked()
        self.keys = load_keys()
        online_enabled = False
        notice = ""
        if online_wanted:
            if self.keys:
                online_enabled = True
            else:
                notice = (
                    "Sin claves API configuradas: se analizó sin consultas online "
                    "(puedes añadirlas en la pestaña «Online y claves»)."
                )
        self._pending_notice = notice

        self.btn_analyze.setEnabled(False)
        self.btn_batch.setEnabled(False)
        self.btn_export.setEnabled(False)
        extra = " · afinando mapa con OpenStreetMap (puede tardar)…" if geo_enabled else "…"
        self.statusBar().showMessage(f"Analizando {len(numbers)} número(s){extra}")

        self.worker = AnalyzeWorker(
            numbers,
            region=self.region_combo.currentData(),
            lang=self.lang_combo.currentData() or "es",
            links_enabled=links_enabled,
            online_enabled=online_enabled,
            geo_enabled=geo_enabled,
            keys=self.keys,
            parent=self,
        )
        self.worker.done.connect(self._on_results)
        self.worker.failed.connect(self._on_error)
        self.worker.finished.connect(self._on_worker_finished)
        self.worker.start()

    def _on_results(self, results: list[dict[str, Any]]) -> None:
        self.results = results
        self.list.blockSignals(True)
        self.list.clear()
        for result in results:
            analysis = result.get("analysis") or {}
            raw = result.get("input") or analysis.get("input") or ""
            if not analysis.get("parsed"):
                text = f"✗ {raw}"
                color = STATUS_COLORS["red"]
            else:
                e164 = (analysis.get("formats") or {}).get("e164") or raw
                country = analysis.get("country") or ""
                if analysis.get("valid"):
                    mark, color = "✓", STATUS_COLORS["green"]
                elif analysis.get("possible"):
                    mark, color = "!", STATUS_COLORS["yellow"]
                else:
                    mark, color = "✗", STATUS_COLORS["red"]
                text = f"{mark} {e164}" + (f" · {country}" if country else "")
            item = QListWidgetItem(text)
            item.setForeground(QColor(color))
            item.setToolTip(raw)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list_label.setText(f"Números analizados ({len(results)})")

        if results:
            self.list.setCurrentRow(0)
            self._show_result(0)
            self.btn_export.setEnabled(True)
        else:
            self._reset_views()
        message = f"{len(results)} número(s) analizado(s)."
        if self._pending_notice:
            message += " " + self._pending_notice
        self.statusBar().showMessage(message, 9000)

    def _on_error(self, message: str) -> None:
        QMessageBox.warning(self, "Error durante el análisis", message)
        self.statusBar().showMessage("Error durante el análisis.", 5000)

    def _on_worker_finished(self) -> None:
        self.btn_analyze.setEnabled(True)
        self.btn_batch.setEnabled(True)
        self.btn_export.setEnabled(bool(self.results))
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None

    def _on_select_row(self, row: int) -> None:
        if 0 <= row < len(self.results):
            self._show_result(row)

    def _on_tab_changed(self, index: int) -> None:
        # Recalcular alturas de fila cuando la tabla del mapa ya es visible
        # (con la pestaña oculta el ajuste de líneas puede quedar pendiente).
        if self.tabs.widget(index) is self._map_tab and self.map_table.isVisible():
            self.map_table.resizeRowsToContents()

    def _on_load_batch(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Abrir archivo de números",
            str(Path.home()),
            "Archivos de números (*.txt *.csv);;Todos los archivos (*)",
        )
        if not path:
            return
        try:
            numbers = read_batch(path)
        except OSError as exc:
            QMessageBox.warning(self, "No se pudo leer el archivo", str(exc))
            return
        if not numbers:
            QMessageBox.information(
                self, "Archivo vacío", "No se encontraron números en el archivo seleccionado."
            )
            return
        self.input.setPlainText("\n".join(numbers))
        self._start_analysis(numbers)

    def _on_clear(self) -> None:
        if self.worker is not None:
            return
        self.input.clear()
        self.results = []
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        self.list_label.setText("Números analizados (0)")
        self.btn_export.setEnabled(False)
        self._reset_views()
        self.statusBar().showMessage("Listo. Introduce un número y pulsa «Analizar».", 4000)

    def _export(self, fmt: str) -> None:
        if not self.results:
            return
        ext = {"html": "html", "json": "json", "csv": "csv", "md": "md", "txt": "txt"}[fmt]
        names = {
            "html": "Informe HTML",
            "json": "JSON",
            "csv": "CSV",
            "md": "Markdown",
            "txt": "Enlaces (TXT)",
        }
        path, _filter = QFileDialog.getSaveFileName(
            self,
            f"Guardar {names[fmt]}",
            str(Path.home() / f"informe-numeros.{ext}"),
            f"{names[fmt]} (*.{ext});;Todos los archivos (*)",
        )
        if not path:
            return
        if not path.lower().endswith("." + ext):
            path += "." + ext
        report = build_report(self.results)
        try:
            text = links_text(report) if fmt == "txt" else report_mod.export(report, fmt)
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "No se pudo guardar el informe", str(exc))
            return
        self.statusBar().showMessage(f"Informe guardado en: {path}", 8000)

    # ------------------------------------------------------------------
    # Claves API
    # ------------------------------------------------------------------

    def _toggle_show_keys(self, checked: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        for field in self.key_fields.values():
            field.setEchoMode(mode)

    def _save_keys(self) -> None:
        data: dict[str, str] = {}
        for name, field in self.key_fields.items():
            value = field.text().strip()
            if value:
                data[name] = value
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            QMessageBox.warning(self, "No se pudieron guardar las claves", str(exc))
            return
        self.keys = load_keys()
        self.statusBar().showMessage(f"Claves guardadas en {CONFIG_PATH}", 6000)
        result = self._current_result()
        if result is not None:
            self._refresh_online(result)

    def _clear_keys(self) -> None:
        for field in self.key_fields.values():
            field.clear()
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text("{}\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "No se pudieron borrar las claves", str(exc))
            return
        self.keys = load_keys()
        note = "Claves guardadas borradas."
        if self.keys:
            note += " Hay claves activas por variables de entorno."
        self.statusBar().showMessage(note, 6000)
        result = self._current_result()
        if result is not None:
            self._refresh_online(result)

    # ------------------------------------------------------------------
    # Refresco de la vista de detalle
    # ------------------------------------------------------------------

    def _reset_views(self) -> None:
        self.summary_header.setText(
            '<span style="color:#9aa7b8;">Sin resultados. Introduce un número arriba '
            "y pulsa «Analizar».</span>"
        )
        self.summary_table.setRowCount(0)
        self.summary_table.hide()

        self._current_map = None
        self.map_header.setText(
            '<span style="color:#9aa7b8;">Sin resultados. El mapa aproximado aparecerá '
            "aquí al analizar un número.</span>"
        )
        self.map_table.setRowCount(0)
        self.map_side.hide()
        self.map_preview.set_data(None)
        self.map_alert.hide()
        self.map_note.setText(
            "El mapa muestra la zona aproximada del número (nunca una ubicación exacta)."
        )
        self.map_note.show()
        for button in (
            self.btn_map_osm,
            self.btn_map_google,
            self.btn_map_copy,
            self.btn_map_link,
        ):
            button.setEnabled(False)

        self.variants_table.setRowCount(0)
        self.variants_table.hide()
        self.links_note.setText("Sin resultados todavía.")
        self.links_note.show()
        self.links_table.setRowCount(0)
        self.links_table.hide()
        self._visible_dorks = []
        self.dork_category_combo.blockSignals(True)
        self.dork_category_combo.clear()
        self.dork_category_combo.blockSignals(False)
        self.dork_category_combo.setEnabled(False)
        self.dorks_note.setText("Sin resultados todavía.")
        self.dorks_note.show()
        self.dorks_table.setRowCount(0)
        self.dorks_table.hide()
        self.online_table.setRowCount(0)
        self.online_table.hide()
        self.online_info.setText(
            "Configura tus claves API arriba y activa «Consultas online» al analizar."
        )

    def _show_result(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        result = self.results[index]
        self._refresh_summary(result)
        self._refresh_map(result)
        self._refresh_variants(result)
        self._refresh_links(result)
        self._refresh_dorks(result)
        self._refresh_online(result)

    @staticmethod
    def _summary_html(result: dict[str, Any]) -> str:
        analysis = result.get("analysis") or {}
        raw = result.get("input") or analysis.get("input") or "(vacío)"
        if not analysis.get("parsed"):
            return (
                '<span style="font-size:20px; font-weight:700; color:#f87171;">● Entrada no válida</span>'
                f'<div style="font-size:15px; color:#e6edf3; margin-top:4px;">{html.escape(str(raw))}</div>'
                '<div style="color:#9aa7b8; margin-top:2px;">'
                f'{html.escape(str(analysis.get("error") or "Formato no reconocido"))}</div>'
            )
        label, color_key = report_mod._status(analysis)
        color = STATUS_COLORS.get(color_key, "#e6edf3")
        e164 = (analysis.get("formats") or {}).get("e164") or str(raw)
        parts = [
            html.escape(str(analysis.get("country") or "País desconocido")),
            html.escape(str(analysis.get("line_type_label") or "")),
        ]
        if analysis.get("carrier"):
            parts.append(html.escape(str(analysis["carrier"])))
        subtitle = " · ".join(part for part in parts if part)
        return (
            f'<span style="font-size:23px; font-weight:700; color:#7dd3fc;">{html.escape(e164)}</span>'
            f'&nbsp;&nbsp;<span style="font-size:13px; font-weight:700; color:{color};">'
            f"● {html.escape(label.upper())}</span>"
            f'<div style="color:#9aa7b8; margin-top:2px;">{subtitle}</div>'
        )

    def _refresh_summary(self, result: dict[str, Any]) -> None:
        analysis = result.get("analysis") or {}
        self.summary_header.setText(self._summary_html(result))
        if not analysis.get("parsed"):
            rows = [
                ("Entrada", result.get("input") or ""),
                ("Error", analysis.get("error") or "Formato no reconocido"),
            ]
        else:
            rows = report_mod.field_rows(analysis)
        table = self.summary_table
        table.setRowCount(len(rows))
        for row, (key, value) in enumerate(rows):
            key_item = QTableWidgetItem(str(key))
            key_item.setForeground(QColor("#93c5fd"))
            font = key_item.font()
            font.setBold(True)
            key_item.setFont(font)
            table.setItem(row, 0, key_item)
            table.setItem(row, 1, QTableWidgetItem(str(value)))
        table.resizeRowsToContents()
        table.show()

    def _refresh_map(self, result: dict[str, Any]) -> None:
        analysis = result.get("analysis") or {}
        map_data = result.get("map") or {}
        buttons = (
            self.btn_map_osm,
            self.btn_map_google,
            self.btn_map_copy,
            self.btn_map_link,
        )
        if not map_data.get("available"):
            self._current_map = None
            raw = result.get("input") or analysis.get("input") or "(vacío)"
            self.map_header.setText(
                '<span style="font-size:20px; font-weight:700; color:#facc15;">'
                "● Mapa no disponible</span>"
                f'<div style="color:#9aa7b8; margin-top:2px;">{html.escape(str(raw))}</div>'
            )
            self.map_preview.set_data(map_data)
            self.map_table.setRowCount(0)
            self.map_side.hide()
            self.map_alert.hide()
            self.map_note.setText(
                str(
                    map_data.get("reason")
                    or "No hay coordenadas aproximadas para este número."
                )
            )
            self.map_note.show()
            for button in buttons:
                button.setEnabled(False)
            return

        self._current_map = map_data
        e164 = (analysis.get("formats") or {}).get("e164") or result.get("input") or ""
        if map_data.get("online"):
            origin = "OpenStreetMap"
        elif str(map_data.get("source") or "").startswith("Gazetteer"):
            origin = "gazetteer offline"
        else:
            origin = "centroide offline"
        zone = html.escape(str(map_data.get("label") or "Zona aproximada"))
        is_country_only = str(map_data.get("precision") or "") == "país"
        if is_country_only:
            badge = (
                '<span style="font-size:13px; font-weight:700; color:#facc15;">'
                "● SOLO PAÍS · SIN LOCALIDAD</span>"
            )
        else:
            badge = (
                '<span style="font-size:13px; font-weight:700; color:#4ade80;">'
                "● ZONA APROXIMADA</span>"
            )
        self.map_header.setText(
            f'<span style="font-size:20px; font-weight:700; color:#7dd3fc;">'
            f"{html.escape(str(e164))}</span>"
            f"&nbsp;&nbsp;{badge}"
            f'<div style="color:#9aa7b8; margin-top:2px;">{zone} · {html.escape(origin)}</div>'
        )
        if is_country_only:
            self.map_alert.setText(
                "Este número solo permite localizar el país: no indica provincia ni ciudad "
                "(habitual en móviles). Por eso todos los números de ese tipo del mismo país "
                "muestran el mismo centro aproximado; no es un fallo. Prueba un fijo "
                "(p. ej. +34 91… Madrid o +34 93… Barcelona) o un número de otro país para "
                "ver coordenadas distintas."
            )
            self.map_alert.show()
        else:
            self.map_alert.hide()
        self.map_preview.set_data(map_data)

        try:
            lat = float(map_data.get("latitude"))
            lon = float(map_data.get("longitude"))
            coords = f"{lat:.4f}, {lon:.4f}"
        except (TypeError, ValueError):
            coords = f"{map_data.get('latitude')}, {map_data.get('longitude')}"
        try:
            radius = float(map_data.get("radius_km") or 0)
        except (TypeError, ValueError):
            radius = 0.0
        rows = [
            ("Coordenadas (aprox.)", coords),
            ("Zona aproximada", str(map_data.get("label") or "—")),
            (
                "Precisión",
                f"{map_data.get('precision') or '—'} · radio ~{radius:.1f} km",
            ),
            (
                "Ubicación (geocoder)",
                str(
                    map_data.get("requested_location")
                    or analysis.get("location")
                    or "—"
                ),
            ),
            ("Fuente", str(map_data.get("source") or "—")),
        ]
        table = self.map_table
        table.setRowCount(len(rows))
        for row, (key, value) in enumerate(rows):
            key_item = QTableWidgetItem(key)
            key_item.setForeground(QColor("#93c5fd"))
            font = key_item.font()
            font.setBold(True)
            key_item.setFont(font)
            table.setItem(row, 0, key_item)
            value_item = QTableWidgetItem(value)
            value_item.setToolTip(value)
            if row == 0:
                value_item.setForeground(QColor("#7dd3fc"))
            table.setItem(row, 1, value_item)
        table.resizeRowsToContents()
        self.map_side.show()
        table.show()

        note = str(map_data.get("note") or "")
        if is_country_only:
            note = note.replace(
                " El número no aporta una localidad o región más concreta, "
                "por lo que no se puede afinar más.",
                "",
            )
        if not map_data.get("online"):
            location = str(
                map_data.get("requested_location") or analysis.get("location") or ""
            ).strip()
            country = str(analysis.get("country") or "").strip()
            if location and country and location.casefold() != country.casefold():
                note += (
                    " Marca «Afinar mapa con OpenStreetMap (online)» y vuelve a analizar "
                    "para afinar aún más la zona con los límites de OpenStreetMap."
                )
        self.map_note.setText(note)
        self.map_note.show()
        for button in buttons:
            button.setEnabled(True)

    def _refresh_variants(self, result: dict[str, Any]) -> None:
        variants = result.get("variants") or []
        table = self.variants_table
        table.setRowCount(len(variants))
        for row, item in enumerate(variants):
            table.setItem(row, 0, QTableWidgetItem(str(item.get("label", ""))))
            value_item = QTableWidgetItem(str(item.get("value", "")))
            value_item.setForeground(QColor("#fde68a"))
            table.setItem(row, 1, value_item)
        table.resizeRowsToContents()
        table.setVisible(bool(variants))

    def _refresh_links(self, result: dict[str, Any]) -> None:
        analysis = result.get("analysis") or {}
        links = result.get("links")
        table = self.links_table
        table.setRowCount(0)
        if not analysis.get("parsed"):
            self.links_note.setText(
                "Sin enlaces: no se pudo interpretar el número. Revisa el formato o indica una región."
            )
            self.links_note.show()
            table.hide()
            return
        if not links:
            self.links_note.setText(
                "Los enlaces están desactivados (marca «Enlaces OSINT y redes» y vuelve a analizar)."
            )
            self.links_note.show()
            table.hide()
            return
        platforms = links.get("platforms") or []
        if not platforms:
            self.links_note.setText("Sin enlaces para este número.")
            self.links_note.show()
            table.hide()
            return
        self.links_note.hide()
        table.setRowCount(len(platforms))
        for row, item in enumerate(platforms):
            is_direct = item.get("kind") == "direct"
            note = str(item.get("note", ""))
            kind_item = QTableWidgetItem("Directo" if is_direct else "Búsqueda")
            kind_item.setForeground(QColor("#4ade80" if is_direct else "#facc15"))
            kind_item.setToolTip(note)
            name_item = QTableWidgetItem(str(item.get("name", "")))
            name_item.setToolTip(note)
            url = str(item.get("url", ""))
            url_item = QTableWidgetItem(url)
            url_item.setForeground(QColor("#93c5fd"))
            url_item.setToolTip(note)
            table.setItem(row, 0, kind_item)
            table.setItem(row, 1, name_item)
            table.setItem(row, 2, url_item)
            table.setCellWidget(row, 3, self._small_buttons(url))
        table.resizeRowsToContents()
        table.show()

    def _refresh_dorks(self, result: dict[str, Any]) -> None:
        analysis = result.get("analysis") or {}
        links = result.get("links")
        table = self.dorks_table
        table.setRowCount(0)
        self._visible_dorks = []
        self.dork_category_combo.blockSignals(True)
        self.dork_category_combo.clear()
        self.dork_category_combo.blockSignals(False)
        self.dork_category_combo.setEnabled(False)
        if not analysis.get("parsed"):
            self.dorks_note.setText(
                "Sin dorks: no se pudo interpretar el número. Revisa el formato o indica una región."
            )
            self.dorks_note.show()
            table.hide()
            return
        if not links:
            self.dorks_note.setText("Los dorks están desactivados junto con los enlaces.")
            self.dorks_note.show()
            table.hide()
            return
        dorks = links.get("dorks") or []
        if not dorks:
            self.dorks_note.setText("Sin dorks para este número.")
            self.dorks_note.show()
            table.hide()
            return

        categories = list(
            dict.fromkeys(str(d.get("category") or "Sin categoría") for d in dorks)
        )
        self.dork_category_combo.blockSignals(True)
        self.dork_category_combo.addItem(f"Todas las categorías ({len(dorks)})", None)
        for category in categories:
            count = sum(
                1
                for d in dorks
                if str(d.get("category") or "Sin categoría") == category
            )
            self.dork_category_combo.addItem(f"{category} ({count})", category)
        self.dork_category_combo.setCurrentIndex(0)
        self.dork_category_combo.blockSignals(False)
        self.dork_category_combo.setEnabled(True)
        self._apply_dork_filter()

    def _apply_dork_filter(self, *_args: Any) -> None:
        result = self._current_result()
        table = self.dorks_table
        if result is None:
            self._visible_dorks = []
            table.setRowCount(0)
            table.hide()
            return
        dorks = (result.get("links") or {}).get("dorks") or []
        category = self.dork_category_combo.currentData()
        visible = [
            d
            for d in dorks
            if category is None
            or str(d.get("category") or "Sin categoría") == category
        ]
        self._visible_dorks = visible
        table.setRowCount(0)
        if not visible:
            table.hide()
            return
        table.setRowCount(len(visible))
        for row, dork in enumerate(visible):
            category_item = QTableWidgetItem(str(dork.get("category", "")))
            category_item.setForeground(QColor("#93c5fd"))
            table.setItem(row, 0, category_item)
            query_item = QTableWidgetItem(str(dork.get("query", "")))
            query_item.setForeground(QColor("#fde68a"))
            query_item.setToolTip("Doble clic para copiar la consulta.")
            table.setItem(row, 1, query_item)
            table.setCellWidget(row, 2, self._dork_button(dork))
        table.resizeRowsToContents()
        table.show()

        total = len(dorks)
        if category is None:
            count_categories = max(0, self.dork_category_combo.count() - 1)
            self.dorks_note.setText(
                f"{total} consultas en {count_categories} categorías. Elige el motor y pulsa "
                "«Buscar» en la consulta que quieras abrir (doble clic copia la consulta)."
            )
        else:
            self.dorks_note.setText(
                f"Mostrando {len(visible)} de {total} consultas · categoría: {category}"
            )
        self.dorks_note.show()

    def _refresh_online(self, result: dict[str, Any]) -> None:
        analysis = result.get("analysis") or {}
        online = result.get("online") or []
        table = self.online_table
        table.setRowCount(len(online))
        for row, item in enumerate(online):
            provider = str(item.get("label") or item.get("provider") or "")
            table.setItem(row, 0, QTableWidgetItem(provider))
            if item.get("ok"):
                status_item = QTableWidgetItem("OK")
                status_item.setForeground(QColor("#4ade80"))
                summary = report_mod._online_summary_text(item.get("summary") or {}) or "Sin datos"
                table.setItem(row, 1, status_item)
                table.setItem(row, 2, QTableWidgetItem(summary))
            else:
                status_item = QTableWidgetItem("Error")
                status_item.setForeground(QColor("#f87171"))
                error_item = QTableWidgetItem(str(item.get("error") or "Error"))
                error_item.setForeground(QColor("#fca5a5"))
                table.setItem(row, 1, status_item)
                table.setItem(row, 2, error_item)

        if online:
            self.online_info.setText(f"{len(online)} proveedor(es) consultado(s) para este número.")
        elif not analysis.get("parsed"):
            self.online_info.setText("Analiza un número válido para consultar las APIs.")
        elif not self.keys:
            self.online_info.setText(
                "No hay claves API configuradas. Añádelas arriba para consultar "
                "Numverify, Veriphone y AbstractAPI."
            )
        else:
            self.online_info.setText(
                "Hay claves configuradas, pero las consultas online no estaban activas. "
                "Marca «Consultas online» y pulsa «Analizar»."
            )
        table.resizeRowsToContents()
        table.setVisible(bool(online))


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Numero OSINT")
    app.setApplicationDisplayName("Numero OSINT")
    app.setDesktopFileName("numero-osint")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
