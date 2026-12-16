"""Direction artistique « Atelier » (concept C) : sombre, sobre, accent sarcelle."""

ACCENT = "#56b3a6"
GOLD = "#e8c46e"

STYLE = f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 9.5pt; }}
QWidget {{ background: #0f1214; color: #dfe4e6; }}
QMainWindow::separator {{ background: #252b30; width: 1px; }}
QFrame#header, QFrame#playerBar {{ background: #161a1d; border: 0; }}
QFrame#header {{ border-bottom: 1px solid #252b30; }}
QFrame#playerBar {{ border-top: 1px solid #252b30; }}
QFrame#playerBar QLabel, QFrame#playerBar QSlider, QWidget#keysPanel {{ background: transparent; }}
QPushButton#small {{ padding: 3px 0; }}
QFrame#activeBar {{ background: #13171a; border-bottom: 1px solid #252b30; }}
QLabel#brand {{ font-weight: 600; padding: 0 8px; }}
QLabel#muted, QLabel#sectionTitle {{ color: #9ba5ab; }}
QLabel#sectionTitle {{ font-size: 8pt; letter-spacing: 1px; text-transform: uppercase; padding-top: 6px; }}
QLabel#title {{ font-size: 12pt; font-weight: 600; }}
QLineEdit, QComboBox, QDoubleSpinBox {{ background: #0f1214; border: 1px solid #2f373d; border-radius: 5px; padding: 5px 8px; color: #dfe4e6; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: #161a1d; selection-background-color: #22292e; }}
QPushButton {{ background: transparent; border: 1px solid #2f373d; border-radius: 5px; padding: 6px 12px; color: #dfe4e6; }}
QPushButton:hover {{ background: #1b2125; }}
QPushButton:disabled {{ color: #5d676d; }}
QPushButton#primary {{ background: {ACCENT}; border: 0; color: #06201c; font-weight: 600; }}
QPushButton#primary:hover {{ background: #67c2b5; }}
QPushButton#flButton {{ background: #f28c28; border: 0; color: #1d1206; font-weight: 700; font-size: 10.5pt; padding: 10px; }}
QPushButton#flButton:hover {{ background: #ff9d3d; }}
QPushButton#flButton:disabled {{ background: #2a2622; color: #6b6259; }}
QPushButton#chip {{ border-radius: 13px; padding: 4px 10px; background: #161a1d; color: #b7c0c5; }}
QPushButton#chip:checked {{ background: #16302d; border-color: {ACCENT}; color: #dff5f1; }}
QPushButton#activeChip {{ border-radius: 12px; padding: 3px 9px; background: #16302d; border-color: #2f5a55; color: #bfe8e2; }}
QPushButton#toggle {{ border-radius: 10px; padding: 2px 8px; font-size: 8pt; color: #9ba5ab; }}
QPushButton#toggle:checked {{ background: #16302d; color: #bfe8e2; border-color: {ACCENT}; }}
QTabWidget::pane {{ border: 0; border-top: 1px solid #252b30; }}
QTabBar::tab {{ background: #13171a; color: #9ba5ab; padding: 8px 16px; border: 0; }}
QTabBar::tab:selected {{ color: #dfe4e6; border-bottom: 2px solid {ACCENT}; }}
QTreeWidget, QTableView {{ background: #13171a; border: 0; outline: 0; }}
QTableView {{ background: #0f1214; gridline-color: #1b2024; selection-background-color: #1a2526; selection-color: #dfe4e6; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:selected {{ background: #1e2a2a; color: #dfe4e6; }}
QHeaderView::section {{ background: #0f1214; color: #9ba5ab; border: 0; border-bottom: 1px solid #252b30; padding: 5px; font-size: 8pt; }}
QSlider::groove:horizontal {{ height: 6px; background: #1f2529; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::sub-page:horizontal:disabled {{ background: #1f2529; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:disabled {{ background: #3a4349; }}
QScrollArea {{ border: 0; }}
QScrollBar:vertical {{ background: #0f1214; width: 10px; }}
QScrollBar::handle:vertical {{ background: #2a3237; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QMenuBar {{ background: #111315; }}
QMenu {{ background: #161a1d; border: 1px solid #2a2e33; }}
QMenu::item:selected, QMenuBar::item:selected {{ background: #22292e; }}
QStatusBar {{ background: #111315; color: #9ba5ab; }}
QProgressBar {{ background: #1f2529; border: 0; border-radius: 3px; height: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QToolTip {{ background: #161a1d; color: #dfe4e6; border: 1px solid #2f373d; }}
"""
