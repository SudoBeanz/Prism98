"""Retro 3D-software look: charcoal panels, bevelled buttons, teal accents."""
from PySide6.QtGui import QPalette, QColor, QFont
from PySide6.QtWidgets import QApplication, QStyleFactory

ACCENT = "#3fb8b0"
ACCENT_DARK = "#2a7f7a"
SELECT = "#e8a33a"

QSS = """
* { font-family: 'Segoe UI', 'Tahoma', sans-serif; font-size: 9pt; color: #dfe3e8; }
QMainWindow, QDialog { background: #2a2c30; }
QWidget { background: transparent; }
QMainWindow::separator { background: #1d1e21; width: 4px; height: 4px; }
QMainWindow::separator:hover { background: %(accent)s; }

QMenuBar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #42464d, stop:1 #33363b);
           border-bottom: 1px solid #18191b; padding: 1px; }
QMenuBar::item { padding: 4px 10px; background: transparent; border-radius: 2px; }
QMenuBar::item:selected { background: %(accent_dark)s; color: white; }
QMenu { background: #303338; border: 1px solid #16171a; padding: 3px; }
QMenu::item { padding: 5px 26px 5px 26px; border-radius: 2px; }
QMenu::item:selected { background: %(accent_dark)s; color: white; }
QMenu::item:disabled { color: #767b83; }
QMenu::separator { height: 1px; background: #474b52; margin: 4px 6px; }
QMenu::icon { padding-left: 4px; }

QToolBar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3c4046, stop:1 #2f3236);
           border: none; border-bottom: 1px solid #18191b; spacing: 2px; padding: 2px; }
QToolBar::separator { background: #555a62; width: 1px; margin: 4px 5px; }
QToolButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4b4f57, stop:1 #383b41);
              border: 1px solid #1c1d20; border-top-color: #646a73; border-left-color: #5a5f67;
              border-radius: 3px; padding: 3px; margin: 1px; }
QToolButton:hover { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #5b6069, stop:1 #43474e);
                    border-color: %(accent)s; }
QToolButton:pressed, QToolButton:checked {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #24585a, stop:1 #2f7774);
    border: 1px solid #12393a; border-bottom-color: %(accent)s; }
QToolButton:disabled { background: #34363a; border-color: #26272a; }
QToolButton[textual="true"] { padding: 3px 8px; }

QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #50555d, stop:1 #393c42);
              border: 1px solid #1c1d20; border-top-color: #6a7079; border-left-color: #5f646c;
              border-radius: 3px; padding: 5px 12px; min-height: 16px; }
QPushButton:hover { border-color: %(accent)s; background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #5c626b, stop:1 #43474e); }
QPushButton:pressed, QPushButton:checked { background: #2a6d6a; border-color: #12393a; }
QPushButton:default { border: 1px solid %(accent)s; }
QPushButton:disabled { color: #7b8088; background: #36383c; }
QPushButton[accent="true"] { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3fa7a1, stop:1 #2a7975);
                             border: 1px solid #144744; color: white; font-weight: bold; }
QPushButton[accent="true"]:hover { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4cbdb6, stop:1 #318c87); }

QDockWidget { titlebar-close-icon: none; color: #e8ecf0; }
QDockWidget::title { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #474b53, stop:1 #35383d);
                     padding: 5px 8px; border: 1px solid #1b1c1f; border-top-color: #5d636b; text-align: left;
                     font-weight: bold; }
QDockWidget > QWidget { background: #2e3034; border: 1px solid #1b1c1f; }

QTabWidget::pane { border: 1px solid #1b1c1f; background: #2e3034; top: -1px; }
QTabBar::tab { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3d4046, stop:1 #313338);
               border: 1px solid #1b1c1f; padding: 5px 10px; margin-right: 1px; border-top-left-radius: 3px;
               border-top-right-radius: 3px; color: #b9bec6; }
QTabBar::tab:selected { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #4d525a, stop:1 #2e3034);
                        color: white; border-bottom-color: #2e3034; border-top: 2px solid %(accent)s; }
QTabBar::tab:hover { color: white; }

QGroupBox { border: 1px solid #1c1d20; border-top-color: #4a4e55; border-radius: 4px; margin-top: 14px;
            padding: 8px 6px 6px 6px; background: #33363a; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 1px 5px; color: %(accent)s; font-weight: bold;
                   background: #2e3034; border-radius: 2px; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background: #1f2124; border: 1px solid #141517; border-bottom-color: #4d5259; border-right-color: #4d5259;
    border-radius: 2px; padding: 3px 4px; selection-background-color: %(accent_dark)s; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid %(accent)s; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {
    background: #3e4248; border-left: 1px solid #141517; width: 14px; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: none; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-bottom: 5px solid #c9ced5; width: 0; height: 0; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: none; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid #c9ced5; width: 0; height: 0; }
QComboBox::drop-down { border-left: 1px solid #141517; width: 18px; background: #3e4248; }
QComboBox::down-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid #c9ced5; width: 0; height: 0; }
QComboBox QAbstractItemView { background: #2b2d31; border: 1px solid #141517;
    selection-background-color: %(accent_dark)s; }

QSlider::groove:horizontal { height: 6px; background: #1b1c1f; border: 1px solid #111; border-radius: 3px; }
QSlider::sub-page:horizontal { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #22605d, stop:1 %(accent)s);
                               border-radius: 3px; }
QSlider::handle:horizontal { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #f0f2f4, stop:1 #a8aeb6);
                             border: 1px solid #222; width: 12px; margin: -5px 0; border-radius: 6px; }

QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; background: #1f2124; border: 1px solid #141517;
                       border-bottom-color: #565b62; border-right-color: #565b62; border-radius: 2px; }
QCheckBox::indicator:checked { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #52c9c1, stop:1 #2a8a85);
                               border: 1px solid #144744; }
QRadioButton::indicator { width: 13px; height: 13px; border-radius: 7px; background: #1f2124; border: 1px solid #141517; }
QRadioButton::indicator:checked { background: qradialgradient(cx:0.5,cy:0.5,radius:0.5, fx:0.5,fy:0.5,
                                  stop:0 #6fe0d8, stop:0.5 %(accent)s, stop:0.6 #1f2124); }

QTreeWidget, QListWidget, QTreeView, QListView, QTableWidget {
    background: #222427; alternate-background-color: #26282c; border: 1px solid #141517;
    selection-background-color: %(accent_dark)s; outline: none; }
QTreeWidget::item, QListWidget::item { padding: 3px 2px; }
QTreeWidget::item:hover, QListWidget::item:hover { background: #34383d; }
QTreeWidget::item:selected, QListWidget::item:selected { background: %(accent_dark)s; color: white; }
QHeaderView::section { background: #3a3d43; border: 1px solid #1b1c1f; padding: 3px 5px; color: #c4c9cf; }

QScrollBar:vertical { background: #232528; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #4a4e55; border-radius: 5px; min-height: 24px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: %(accent_dark)s; }
QScrollBar:horizontal { background: #232528; height: 12px; margin: 0; }
QScrollBar::handle:horizontal { background: #4a4e55; border-radius: 5px; min-width: 24px; margin: 2px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QStatusBar { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #34373c, stop:1 #26282b);
             border-top: 1px solid #45494f; color: #b8bec6; }
QStatusBar::item { border: none; }
QToolTip { background: #f4efd8; color: #1d1e20; border: 1px solid #6b6248; padding: 5px; font-size: 9pt; }
QProgressBar { background: #1b1c1f; border: 1px solid #111; border-radius: 3px; text-align: center; height: 16px; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #22605d, stop:1 %(accent)s);
                      border-radius: 2px; }
QLabel[heading="true"] { color: %(accent)s; font-weight: bold; font-size: 10pt; }
QLabel[hint="true"] { color: #9aa1aa; font-size: 8pt; }
QFrame[panel="true"] { background: #33363a; border: 1px solid #1c1d20; border-top-color: #4a4e55; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
""" % {"accent": ACCENT, "accent_dark": ACCENT_DARK}


def apply_theme(app: QApplication):
    app.setStyle(QStyleFactory.create("Fusion"))
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#2a2c30"))
    pal.setColor(QPalette.WindowText, QColor("#dfe3e8"))
    pal.setColor(QPalette.Base, QColor("#1f2124"))
    pal.setColor(QPalette.AlternateBase, QColor("#26282c"))
    pal.setColor(QPalette.Text, QColor("#dfe3e8"))
    pal.setColor(QPalette.Button, QColor("#3e4248"))
    pal.setColor(QPalette.ButtonText, QColor("#e8ecf0"))
    pal.setColor(QPalette.Highlight, QColor(ACCENT_DARK))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ToolTipBase, QColor("#f4efd8"))
    pal.setColor(QPalette.ToolTipText, QColor("#1d1e20"))
    pal.setColor(QPalette.PlaceholderText, QColor("#7d838b"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6c7178"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6c7178"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#6c7178"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    f = QFont("Segoe UI", 9)
    app.setFont(f)
