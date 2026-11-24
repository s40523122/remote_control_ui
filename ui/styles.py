"""
Global stylesheet constants for Graphen Controller UI.
Color palette extracted from the provided design image.
"""

# ── Colour tokens ──────────────────────────────────────────────────────────────
COLOR_BG_DARK       = "#0d2d3a"   # Main window / content area background
COLOR_BG_SIDEBAR    = "#0a2535"   # Sidebar background (slightly darker)
COLOR_BG_HEADER     = "#0a2535"   # Top header bar
COLOR_ACCENT_TEAL   = "#1a9a8a"   # Active / selected nav button
COLOR_NAV_HOVER     = "#124a5c"   # Nav button hover
COLOR_NAV_NORMAL    = "#0e3a4a"   # Nav button normal (unselected)
COLOR_NAV_BORDER    = "#0d3040"   # Thin separator between nav buttons
COLOR_TEXT_PRIMARY  = "#e8f4f8"   # Primary white-ish text
COLOR_TEXT_MUTED    = "#7fb8cc"   # Muted / secondary text
COLOR_TEXT_NAV      = "#cce8f0"   # Nav label text (unselected)
COLOR_LOGO_BADGE    = "#1a6a7a"   # Version badge in header
COLOR_CONTENT_BG    = "#0f3548"   # Content panel background


MAIN_STYLESHEET = f"""
/* ── Global ─────────────────────────────────────────────────────────────────── */
* {{
    font-family: "Segoe UI", "Noto Sans", "Ubuntu", sans-serif;
    color: {COLOR_TEXT_PRIMARY};
    outline: none;
}}

QMainWindow, QWidget#centralWidget {{
    background-color: {COLOR_BG_DARK};
}}

/* ── Header bar ──────────────────────────────────────────────────────────────── */
QFrame#headerBar {{
    background-color: {COLOR_BG_HEADER};
    border-bottom: 1px solid #0d3548;
    min-height: 62px;
    max-height: 62px;
}}

QLabel#logoTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {COLOR_TEXT_PRIMARY};
    letter-spacing: 0.5px;
}}

QLabel#logoSubtitle {{
    font-size: 12px;
    color: {COLOR_TEXT_MUTED};
    letter-spacing: 0.5px;
}}

QLabel#versionBadge {{
    background-color: {COLOR_LOGO_BADGE};
    color: {COLOR_TEXT_PRIMARY};
    font-size: 10px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 4px;
}}

QLabel#dateLabel {{
    font-size: 14px;
    font-weight: 700;
    color: {COLOR_TEXT_PRIMARY};
    letter-spacing: 0.5px;
}}

QLabel#timeLabel {{
    font-size: 14px;
    font-weight: 400;
    color: {COLOR_TEXT_MUTED};
    letter-spacing: 0.5px;
}}

/* ── Sidebar ─────────────────────────────────────────────────────────────────── */
QFrame#sidebar {{
    background-color: {COLOR_BG_SIDEBAR};
    border-right: 1px solid #0d3040;
    min-width: 200px;
    max-width: 200px;
}}

/* ── Nav buttons ─────────────────────────────────────────────────────────────── */
QPushButton.navButton {{
    background-color: {COLOR_NAV_NORMAL};
    color: {COLOR_TEXT_NAV};
    border: none;
    border-bottom: 1px solid {COLOR_NAV_BORDER};
    font-size: 15px;
    font-weight: 500;
    padding: 0px 18px;
    min-height: 68px;
    max-height: 68px;
    text-align: left;
}}

QPushButton.navButton:hover {{
    background-color: {COLOR_NAV_HOVER};
    color: {COLOR_TEXT_PRIMARY};
}}

QPushButton.navButton:checked {{
    background-color: {COLOR_ACCENT_TEAL};
    color: white;
    font-weight: 700;
    border-left: 4px solid #25c5b0;
}}

QPushButton.navButton:pressed {{
    background-color: {COLOR_ACCENT_TEAL};
}}

/* Home icon button – centred, no text */
QPushButton#homeButton {{
    background-color: {COLOR_NAV_NORMAL};
    border: none;
    border-bottom: 1px solid {COLOR_NAV_BORDER};
    min-height: 68px;
    max-height: 68px;
    qproperty-iconSize: 32px 32px;
}}

QPushButton#homeButton:hover {{
    background-color: {COLOR_NAV_HOVER};
}}

QPushButton#homeButton:checked {{
    background-color: {COLOR_ACCENT_TEAL};
    border-left: 4px solid #25c5b0;
}}

/* ── Content area ────────────────────────────────────────────────────────────── */
QStackedWidget#contentStack {{
    background-color: {COLOR_CONTENT_BG};
}}

QWidget#pageBase {{
    background-color: {COLOR_CONTENT_BG};
}}

/* ── Dialogs / Tooltips ──────────────────────────────────────────────────────── */
/* 全域 `*` 把文字設為淺色，會一路繼承到以本視窗為 parent 的 QMessageBox、
   QInputDialog 與 tooltip；它們的背景卻仍是系統預設的淺色，導致白字白底。
   因此這裡明確給彈窗與 tooltip 深色背景與對應的輸入框、按鈕樣式。 */
QDialog, QMessageBox, QInputDialog {{
    background-color: {COLOR_CONTENT_BG};
}}

QDialog QLineEdit, QDialog QSpinBox, QDialog QDoubleSpinBox, QDialog QComboBox {{
    background-color: {COLOR_NAV_NORMAL};
    border: 1px solid {COLOR_LOGO_BADGE};
    border-radius: 4px;
    padding: 4px 6px;
    selection-background-color: {COLOR_ACCENT_TEAL};
}}

QDialog QPushButton {{
    background-color: {COLOR_LOGO_BADGE};
    color: white;
    border: none;
    border-radius: 4px;
    padding: 6px 16px;
    min-width: 64px;
}}

QDialog QPushButton:hover {{
    background-color: {COLOR_ACCENT_TEAL};
}}

QToolTip {{
    background-color: {COLOR_BG_SIDEBAR};
    color: {COLOR_TEXT_PRIMARY};
    border: 1px solid {COLOR_LOGO_BADGE};
    padding: 4px;
}}

/* ── Scrollbars ──────────────────────────────────────────────────────────────── */
QScrollBar:vertical {{
    background: {COLOR_BG_DARK};
    width: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background: {COLOR_NAV_HOVER};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
"""
