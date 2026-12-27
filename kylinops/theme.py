"""配色与样式表：浅色 / 深色两套，风格对齐参考界面。"""

LIGHT = {
    'bg': '#F4F5F7',
    'panel': '#FFFFFF',
    'panel_alt': '#FAFBFC',
    'border': '#E7E9EC',
    'border_strong': '#D8DBE0',
    'text': '#1F2329',
    'text2': '#7A828C',
    'text3': '#9AA1AA',
    'accent': '#E9932F',
    'accent_hover': '#F0A24A',
    'accent_soft': '#FDF4E8',
    'danger': '#E45B5B',
    'danger_soft': '#FDF0F0',
    'ok': '#2FB37B',
    'ok_soft': '#EAF8F1',
    'info': '#4C8DF5',
    'info_soft': '#EDF3FE',
    'purple': '#8A7BE8',
    'purple_soft': '#F1EFFD',
    'teal': '#2FB3A8',
    'teal_soft': '#E9F7F5',
    'table_head': '#F7F8FA',
    'row_alt': '#FBFCFD',
    'select': '#FDF1E1',
    'hero_from': '#F7FAF2',
    'hero_to': '#FFFFFF',
    'shadow': 'rgba(23, 26, 31, 0.06)',
}

DARK = {
    'bg': '#141519',
    'panel': '#1D1F24',
    'panel_alt': '#22242A',
    'border': '#2C2F36',
    'border_strong': '#3A3E47',
    'text': '#E9EAEC',
    'text2': '#A0A6B0',
    'text3': '#7C838E',
    'accent': '#E9A04E',
    'accent_hover': '#F2B166',
    'accent_soft': '#3A2C1A',
    'danger': '#F0736E',
    'danger_soft': '#3A2325',
    'ok': '#4CC091',
    'ok_soft': '#1E3329',
    'info': '#6EA3F8',
    'info_soft': '#1E2A3D',
    'purple': '#A091F0',
    'purple_soft': '#2A2740',
    'teal': '#4CC3B6',
    'teal_soft': '#1B3230',
    'table_head': '#23262C',
    'row_alt': '#202329',
    'select': '#3A2C1A',
    'hero_from': '#1E2A24',
    'hero_to': '#1D1F24',
    'shadow': 'rgba(0, 0, 0, 0.35)',
}

FONT_FAMILY = 'Noto Sans CJK SC'


def c(mode, key):
    return (LIGHT if mode == 'light' else DARK)[key]


def stylesheet(mode):
    t = LIGHT if mode == 'light' else DARK
    return f"""
* {{
    font-family: "{FONT_FAMILY}", "Source Han Sans SC", "WenQuanYi Micro Hei", "Microsoft YaHei", sans-serif;
    font-size: 13px;
    color: {t['text']};
    outline: none;
}}
QWidget#WindowRoot {{
    background: {t['panel']};
    border: 1px solid {t['border_strong']};
    border-radius: 10px;
}}
QWidget#Body {{ background: {t['bg']}; }}
QFrame#Sidebar {{
    background: {t['panel']};
    border-right: 1px solid {t['border']};
    border-top-left-radius: 10px;
    border-bottom-left-radius: 10px;
}}
QWidget#TitleBar {{ background: {t['panel']}; border-top-left-radius: 10px; border-top-right-radius: 10px; }}
QWidget#Page {{ background: {t['bg']}; }}
QLabel#AppTitle {{ font-size: 14px; font-weight: 600; }}
QScrollArea#DialogScroll {{ background: transparent; border: none; }}
QWidget#DialogBody {{ background: transparent; }}

QToolButton#SideBtn {{
    background: transparent;
    border: none;
    border-radius: 10px;
}}
QToolButton#SideBtn:hover {{ background: {t['panel_alt']}; }}
QToolButton#SideBtn:checked {{ background: {t['accent_soft']}; }}

QToolButton#WinBtn, QToolButton#WinBtnClose {{
    background: transparent; border: none; border-radius: 6px; padding: 5px;
}}
QToolButton#WinBtn:hover, QToolButton#WinBtnClose:hover {{ background: {t['panel_alt']}; }}
QToolButton#WinBtnClose:hover {{ background: #E45B5B; }}

QFrame#Card {{
    background: {t['panel']};
    border: 1px solid {t['border']};
    border-radius: 10px;
}}
QFrame#Card:hover {{ border: 1px solid {t['accent']}; }}
QFrame#Hero {{
    border: 1px solid {t['border']};
    border-radius: 12px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {t['hero_from']}, stop:0.45 {t['panel']}, stop:1 {t['hero_to']});
}}
QFrame#StatCard {{
    background: {t['panel']};
    border: 1px solid {t['border']};
    border-radius: 10px;
}}
QFrame#Panel {{
    background: {t['panel']};
    border: 1px solid {t['border']};
    border-radius: 10px;
}}
QFrame#HLine {{ background: {t['border']}; border: none; }}

QLabel#Title {{ font-size: 26px; font-weight: 600; }}
QLabel#PageTitle {{ font-size: 22px; font-weight: 600; }}
QLabel#SubTitle {{ color: {t['text2']}; font-size: 12px; }}
QLabel#Muted {{ color: {t['text2']}; }}
QLabel#CardTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#CardDesc {{ color: {t['text2']}; font-size: 12px; }}
QLabel#StatValue {{ font-size: 22px; font-weight: 600; }}
QLabel#StatLabel {{ color: {t['text2']}; font-size: 12px; }}
QLabel#StatSub {{ color: {t['text3']}; font-size: 11px; }}
QLabel#Section {{ font-size: 14px; font-weight: 600; }}
QLabel#Badge {{
    border: 1px solid {t['accent']};
    color: {t['accent']};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 12px;
    background: {t['accent_soft']};
}}
QLabel#BadgeOk {{
    border: 1px solid {t['ok']};
    color: {t['ok']};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 12px;
    background: {t['ok_soft']};
}}
QLabel#BadgeWarn {{
    border: 1px solid {t['accent']};
    color: {t['accent']};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 12px;
    background: {t['accent_soft']};
}}

QPushButton {{
    background: {t['panel']};
    border: 1px solid {t['border_strong']};
    border-radius: 6px;
    padding: 6px 14px;
    color: {t['text']};
}}
QPushButton:hover {{ border-color: {t['accent']}; color: {t['accent']}; }}
QPushButton:disabled {{ color: {t['text3']}; border-color: {t['border']}; }}
QPushButton#Primary {{
    background: {t['accent']};
    border: 1px solid {t['accent']};
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {t['accent_hover']}; border-color: {t['accent_hover']}; color: #FFFFFF; }}
QPushButton#Danger {{ color: {t['danger']}; border-color: {t['border_strong']}; }}
QPushButton#Danger:hover {{ border-color: {t['danger']}; background: {t['danger_soft']}; color: {t['danger']}; }}
QPushButton#Segment {{
    border: 1px solid {t['border_strong']};
    border-radius: 15px;
    padding: 6px 20px;
    background: {t['panel']};
    color: {t['text2']};
}}
QPushButton#Segment:checked {{
    background: {t['accent']}; border-color: {t['accent']}; color: #FFFFFF; font-weight: 600;
}}

QTableWidget {{
    background: {t['panel']};
    border: none;
    gridline-color: transparent;
    selection-background-color: {t['select']};
    selection-color: {t['text']};
    alternate-background-color: {t['row_alt']};
}}
QTableWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {t['border']}; }}
QTableWidget::item:selected {{ background: {t['select']}; color: {t['text']}; }}
QHeaderView::section {{
    background: {t['table_head']};
    color: {t['text2']};
    border: none;
    border-bottom: 1px solid {t['border']};
    padding: 9px 8px;
    font-size: 12px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {t['table_head']}; border: none; }}

QTextEdit, QPlainTextEdit {{
    background: {t['panel_alt']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    color: {t['text']};
    font-family: "Noto Sans Mono CJK SC", "DejaVu Sans Mono", monospace;
    font-size: 12px;
}}
QTextEdit#LogText {{
    padding: 9px 11px;
    font-size: 13px;
    selection-background-color: {t['accent_soft']};
}}
QTextEdit#LogText:focus {{ border-color: {t['border_strong']}; }}
QLineEdit {{
    background: {t['panel']};
    border: 1px solid {t['border_strong']};
    border-radius: 15px;
    padding: 5px 12px;
    selection-background-color: {t['accent']};
}}
QLineEdit:focus {{ border-color: {t['accent']}; }}
QLineEdit#Plain {{ border-radius: 6px; }}
QComboBox, QSpinBox {{
    background: {t['panel']};
    border: 1px solid {t['border_strong']};
    border-radius: 6px;
    padding: 5px 10px;
    min-height: 18px;
}}
QComboBox:hover, QSpinBox:hover {{ border-color: {t['accent']}; }}
QComboBox QAbstractItemView {{
    background: {t['panel']};
    border: 1px solid {t['border_strong']};
    selection-background-color: {t['accent_soft']};
    selection-color: {t['text']};
}}
QCheckBox {{ spacing: 7px; color: {t['text2']}; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid {t['border_strong']}; background: {t['panel']};
}}
QCheckBox::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QRadioButton {{ spacing: 7px; color: {t['text']}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border_strong']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['text3']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border_strong']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollArea {{ background: transparent; border: none; }}

QDialog {{ background: {t['bg']}; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border_strong']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent_soft']}; color: {t['accent']}; }}
QToolTip {{
    background: {t['panel']}; color: {t['text']};
    border: 1px solid {t['border_strong']}; border-radius: 6px; padding: 5px 8px;
}}
QSplitter::handle {{ background: {t['border']}; }}
"""
