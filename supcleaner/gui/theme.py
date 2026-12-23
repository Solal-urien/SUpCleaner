"""(27) Thèmes sombre et clair."""

ACCENT = "#3b82f6"

DARK = f"""
QWidget {{ background: #16181d; color: #e6e8ec; font-family: 'Segoe UI'; font-size: 10pt; }}
QListWidget#nav {{ background: #0f1115; border: none; padding: 8px 0; }}
QListWidget#nav::item {{ padding: 10px 16px; border-radius: 6px; margin: 2px 8px; }}
QListWidget#nav::item:selected {{ background: #23262e; color: white; }}
QListWidget#nav::item:disabled {{ color: #5a5f6b; }}
QLabel#title {{ font-size: 16pt; font-weight: 600; }}
QLabel#muted {{ color: #9aa0ab; }}
QLabel#big {{ font-size: 20pt; font-weight: 600; color: {ACCENT}; }}
QPushButton {{ background: #262a33; border: 1px solid #333844; padding: 7px 16px; border-radius: 6px; }}
QPushButton:hover {{ background: #2e333d; }}
QPushButton:disabled {{ color: #5a5f6b; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #2f6fe0; }}
QPushButton#danger {{ background: #b4383a; border: none; color: white; font-weight: 600; }}
QTreeWidget, QTableWidget, QListWidget {{ background: #1c1f26; border: 1px solid #2a2e37; border-radius: 6px;
    alternate-background-color: #1f232b; }}
QHeaderView::section {{ background: #1c1f26; color: #9aa0ab; border: none; padding: 6px; }}
QProgressBar {{ background: #23262e; border: none; border-radius: 4px; height: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QLineEdit, QSpinBox, QComboBox {{ background: #1c1f26; border: 1px solid #333844; border-radius: 5px; padding: 5px; }}
QStatusBar {{ background: #0f1115; color: #9aa0ab; }}
QGroupBox {{ border: 1px solid #2a2e37; border-radius: 6px; margin-top: 14px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #9aa0ab; }}
"""

LIGHT = f"""
QWidget {{ font-family: 'Segoe UI'; font-size: 10pt; }}
QListWidget#nav {{ background: #eef0f3; border: none; padding: 8px 0; }}
QListWidget#nav::item {{ padding: 10px 16px; border-radius: 6px; margin: 2px 8px; color: #222; }}
QListWidget#nav::item:selected {{ background: #dde3ec; }}
QLabel#title {{ font-size: 16pt; font-weight: 600; }}
QLabel#muted {{ color: #666; }}
QLabel#big {{ font-size: 20pt; font-weight: 600; color: {ACCENT}; }}
QPushButton {{ padding: 7px 16px; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border: none; border-radius: 6px; font-weight: 600; }}
QPushButton#danger {{ background: #c0392b; color: white; border: none; border-radius: 6px; font-weight: 600; }}
"""


def _indicators() -> str:
    from pathlib import Path
    here = Path(__file__).parent.as_posix()
    sel = "QCheckBox::indicator, QTreeWidget::indicator, QTableWidget::indicator, QListWidget::indicator"
    def each(state: str) -> str:
        return ", ".join(f"{s.strip()}:{state}" for s in sel.split(","))
    return f"""
{sel} {{ width: 15px; height: 15px; border-radius: 3px; }}
{each("unchecked")} {{ border: 1px solid #9aa3b2; background: transparent; }}
{each("checked")} {{ border: 1px solid {ACCENT}; background: {ACCENT}; image: url("{here}/check.svg"); }}
{each("indeterminate")} {{ border: 1px solid {ACCENT}; background: {ACCENT}; image: url("{here}/partial.svg"); }}
{each("disabled")} {{ border: 1px solid #3a3f4a; background: #23262e; image: none; }}
"""


def stylesheet(name: str) -> str:
    return (LIGHT if name == "light" else DARK) + _indicators()


def apply(app, name: str) -> None:
    """Style Fusion + palette (cases à cocher bien visibles) + feuille de style."""
    from PySide6.QtGui import QColor, QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    if name != "light":
        for role, col in {
            QPalette.Window: "#16181d", QPalette.WindowText: "#e6e8ec", QPalette.Base: "#1c1f26",
            QPalette.AlternateBase: "#1f232b", QPalette.Text: "#e6e8ec", QPalette.Button: "#262a33",
            QPalette.ButtonText: "#e6e8ec", QPalette.Highlight: ACCENT, QPalette.HighlightedText: "#ffffff",
            QPalette.ToolTipBase: "#262a33", QPalette.ToolTipText: "#e6e8ec", QPalette.PlaceholderText: "#7a808b",
        }.items():
            pal.setColor(role, QColor(col))
        pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5a5f6b"))
        pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#5a5f6b"))
    else:
        pal = app.style().standardPalette()
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(name))
