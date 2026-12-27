# -*- coding: utf-8 -*-
"""通用界面组件：标题栏、侧边栏、模块卡片、统计卡、日志面板等。"""

from PyQt5.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont
from PyQt5.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                             QLabel, QLayout, QLineEdit, QPushButton, QScrollArea, QSizeGrip,
                             QSizePolicy, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from .. import core
from .. import icons
from ..theme import c

SIDEBAR_W = 58
TITLEBAR_H = 48


class FlowLayout(QLayout):
    """流式布局：一行放不下就自动换行。

    工具条按钮一多、窗口一窄，普通 QHBoxLayout 会把按钮压到比文字还窄，
    文字就被裁掉（看起来「按钮显示内容不全」）。换成流式布局后按钮永远保持
    完整文字，放不下时换到第二行。
    """

    def __init__(self, parent=None, margin=0, hspacing=8, vspacing=8):
        super(FlowLayout, self).__init__(parent)
        self._items = []
        self._hspace = hspacing
        self._vspace = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def addStretch(self, stretch=1):
        # 流式布局靠换行对齐，不需要弹簧；保留接口以兼容原有调用
        return None

    def addSpacing(self, size):
        from PyQt5.QtWidgets import QSpacerItem
        self.addItem(QSpacerItem(size, 1, QSizePolicy.Fixed, QSizePolicy.Minimum))

    def setSpacing(self, spacing):
        self._hspace = spacing
        self._vspace = spacing
        super(FlowLayout, self).setSpacing(spacing)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super(FlowLayout, self).setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_height = eff.x(), eff.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._hspace
            if next_x - self._hspace > eff.right() + 1 and line_height > 0:
                x = eff.x()
                y = y + line_height + self._vspace
                next_x = x + hint.width() + self._hspace
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


def hline(mode):
    line = QFrame()
    line.setObjectName('HLine')
    line.setFixedHeight(1)
    return line


def badge(text, kind='accent'):
    lb = QLabel(text)
    lb.setObjectName({'accent': 'Badge', 'ok': 'BadgeOk', 'warn': 'BadgeWarn'}.get(kind, 'Badge'))
    lb.setAlignment(Qt.AlignCenter)
    return lb


class ClickableBadge(QLabel):
    """长得像徽标、但能点的控件（用来改「网络类型」这类属性）。"""

    clicked = pyqtSignal()

    def __init__(self, text='', kind='accent', parent=None):
        super(ClickableBadge, self).__init__(text, parent)
        self._kind = kind
        self.setObjectName({'accent': 'Badge', 'ok': 'BadgeOk', 'warn': 'BadgeWarn'}.get(kind, 'Badge'))
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('点击修改网络属性（网络位置 / 防火墙模式）')

    def set_kind(self, kind):
        if kind == self._kind:
            return
        self._kind = kind
        self.setObjectName({'accent': 'Badge', 'ok': 'BadgeOk', 'warn': 'BadgeWarn'}.get(kind, 'Badge'))
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
        super(ClickableBadge, self).mouseReleaseEvent(event)


def fit_button(btn, extra=4):
    """让按钮至少放得下自己的完整文字（含 QSS 的 6px/14px 内边距），不再被挤到裁字。"""
    fm = btn.fontMetrics()
    width = fm.boundingRect(btn.text() or '').width() + 24 + extra
    if btn.icon() is not None and not btn.icon().isNull():
        width += btn.iconSize().width() + 6
    btn.setMinimumWidth(width)
    btn.setMinimumHeight(max(btn.minimumHeight(), fm.height() + 14))
    btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    return btn


def shadow(widget, mode, blur=18, dy=2, alpha=18):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(20, 22, 26, alpha if mode == 'light' else 80))
    widget.setGraphicsEffect(eff)
    return eff


class IconButton(QToolButton):
    def __init__(self, name, color, size=18, tip='', parent=None, icon_size=20):
        super(IconButton, self).__init__(parent)
        self.setObjectName('SideBtn')
        self.setIcon(icons.icon(name, color, icon_size, 1.7))
        self.setIconSize(QSize(icon_size, icon_size))
        self.setFixedSize(QSize(40, 40))
        self.setCursor(Qt.PointingHandCursor)
        if tip:
            self.setToolTip(tip)
        self.setCheckable(True)


class SideBar(QFrame):
    """左侧图标栏。"""
    moduleClicked = pyqtSignal(str)

    def __init__(self, modules, mode, parent=None):
        super(SideBar, self).__init__(parent)
        self.setObjectName('Sidebar')
        self.setFixedWidth(SIDEBAR_W)
        self.buttons = {}
        self._items = modules
        self.mode = mode
        # 模块变多后（v1.3 共 20+ 个入口）固定栏会超出窗口高度，放进滚动区：图标保持完整，可滚轮/拖动
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setStyleSheet('QScrollArea{background:transparent;border:none;}')
        inner = QWidget()
        inner.setStyleSheet('background:transparent;')
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(9, 10, 9, 8)
        lay.setSpacing(4)

        top_gap = QWidget()
        top_gap.setFixedHeight(30)
        lay.addWidget(top_gap)

        first = True
        for key, icon_name, tip in modules:
            if key == '---':
                sep = QWidget()
                sep.setFixedHeight(8)
                lay.addWidget(sep)
                continue
            btn = IconButton(icon_name, c(mode, 'text2'), tip=tip)
            btn.clicked.connect(lambda _=False, k=key: self._on_click(k))
            lay.addWidget(btn, 0, Qt.AlignHCenter)
            self.buttons[key] = btn
            if first:
                btn.setChecked(True)
                first = False

        lay.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(9, 4, 9, 8)
        bl.setSpacing(0)
        self.mode_btn = IconButton('gear', c(mode, 'text2'), tip='设置与关于')
        self.mode_btn.clicked.connect(lambda: self._on_click('settings'))
        bl.addWidget(self.mode_btn, 0, Qt.AlignHCenter)
        outer.addWidget(bottom)

    def _on_click(self, key):
        if key != 'settings':
            for k, b in self.buttons.items():
                b.setChecked(k == key)
        self.moduleClicked.emit(key)

    def select(self, key):
        for k, b in self.buttons.items():
            b.setChecked(k == key)

    def retheme(self, mode):
        self.mode = mode
        for key, btn in self.buttons.items():
            icon_name = dict((k, i) for k, i, t in self._items).get(key, 'gear')
            btn.setIcon(icons.icon(icon_name, c(mode, 'text2'), 20, 1.7))
        self.mode_btn.setIcon(icons.icon('gear', c(mode, 'text2'), 20, 1.7))


class TitleBar(QWidget):
    """自定义标题栏：窗口拖动、面包屑、搜索、主题切换、窗口按钮。"""
    searchRequested = pyqtSignal(str)
    themeToggled = pyqtSignal()

    def __init__(self, mode, parent=None):
        super(TitleBar, self).__init__(parent)
        self.setObjectName('TitleBar')
        self.setFixedHeight(TITLEBAR_H)
        self._drag_pos = None
        self.mode = mode
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(10)

        self.logo = QLabel()
        lay.addWidget(self.logo)

        self.app_label = QLabel('运维总管')
        self.app_label.setObjectName('AppTitle')
        lay.addWidget(self.app_label)

        self.ver = QLabel(core.APP_VERSION)
        self.ver.setObjectName('SubTitle')
        lay.addWidget(self.ver)

        lay.addSpacing(6)

        self.crumb_icon = QLabel()
        self.crumb_icon.setPixmap(icons.pixmap('home', c(mode, 'text2'), 13))
        lay.addWidget(self.crumb_icon)
        self.crumb = QLabel('首页')
        self.crumb.setObjectName('Muted')
        self.crumb.setMinimumWidth(0)
        self.crumb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay.addWidget(self.crumb)

        lay.addStretch(1)

        self.theme_btn = QToolButton()
        self.theme_btn.setObjectName('WinBtn')
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip('切换深色 / 浅色')
        self.theme_btn.clicked.connect(self.themeToggled.emit)
        lay.addWidget(self.theme_btn)

        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索模块 / 功能…')
        self.search.setMinimumWidth(120)
        self.search.setMaximumWidth(300)
        self.search.setFixedWidth(300)
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(lambda: self.searchRequested.emit(self.search.text()))
        lay.addWidget(self.search)

        lay.addSpacing(6)
        self.btn_min = self._win_btn('min')
        self.btn_max = self._win_btn('max')
        self.btn_close = self._win_btn('close')
        self.btn_close.setObjectName('WinBtnClose')
        for b in (self.btn_min, self.btn_max, self.btn_close):
            b.setFocusPolicy(Qt.NoFocus)
            lay.addWidget(b)
        self.set_theme(mode)

    def _win_btn(self, name):
        b = QToolButton()
        b.setObjectName('WinBtn')
        b.setProperty('kind', name)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedSize(QSize(30, 26))
        b.setIcon(icons.icon(name, c(self.mode, 'text2'), 14, 1.6))
        b.setIconSize(QSize(14, 14))
        return b

    def set_theme(self, mode):
        self.mode = mode
        self.logo.setPixmap(icons.pixmap('share', c(mode, 'accent'), 22, 1.8))
        self.theme_btn.setIcon(icons.icon('sun' if mode == 'light' else 'moon', c(mode, 'text'), 17, 1.6))
        self.theme_btn.setIconSize(QSize(17, 17))
        for b in (self.btn_min, self.btn_max, self.btn_close):
            kind = b.property('kind')
            b.setIcon(icons.icon(kind, c(mode, 'text2'), 14, 1.6))

    def set_crumb(self, text, icon_name='home'):
        self.crumb.setText(text)
        self.crumb.setToolTip(text)
        self.crumb_icon.setPixmap(icons.pixmap(icon_name, c(self.mode, 'text2'), 13))

    def resizeEvent(self, e):
        """标题栏随窗口宽度调整搜索框宽度，避免窄窗口下把右侧按钮挤出画面。"""
        super(TitleBar, self).resizeEvent(e)
        w = max(120, min(300, int(self.width() * 0.26)))
        if self.search.width() != w:
            self.search.setFixedWidth(w)
        self.ver.setVisible(self.width() >= 860)

    # 拖动
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPos()
        super(TitleBar, self).mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.LeftButton:
            win = self.window()
            if win.isMaximized():
                win.showNormal()
            win.move(win.pos() + (e.globalPos() - self._drag_pos))
            self._drag_pos = e.globalPos()
        super(TitleBar, self).mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
        super(TitleBar, self).mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.window()._toggle_max()
        super(TitleBar, self).mouseDoubleClickEvent(e)


class ClickableCard(QFrame):
    clicked = pyqtSignal()
    starClicked = pyqtSignal()

    def __init__(self, mode, parent=None):
        super(ClickableCard, self).__init__(parent)
        self.setObjectName('Card')
        self.setCursor(Qt.PointingHandCursor)
        self.mode = mode
        self.setAttribute(Qt.WA_StyledBackground, True)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super(ClickableCard, self).mouseReleaseEvent(e)


class ModuleCard(ClickableCard):
    """首页模块卡片：图标 + 标题 + 描述 + 收藏星标。"""

    def __init__(self, key, title, desc, icon_name, mode, starred=False, tone='accent',
                 show_star=True, parent=None):
        super(ModuleCard, self).__init__(mode, parent)
        self.key = key
        self.starred = starred
        self.icon_name = icon_name
        self.tone = tone
        self.setMinimumHeight(96)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumWidth(200)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 14, 12, 14)
        lay.setSpacing(12)

        self.icon_box = QLabel()
        self.icon_box.setFixedSize(QSize(34, 34))
        self.icon_box.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.icon_box, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(4)
        self.title = QLabel(title)
        self.title.setObjectName('CardTitle')
        col.addWidget(self.title)
        self.desc = QLabel(desc)
        self.desc.setObjectName('CardDesc')
        self.desc.setWordWrap(True)
        col.addWidget(self.desc, 1)
        lay.addLayout(col, 1)

        self.star = QToolButton()
        self.star.setCursor(Qt.PointingHandCursor)
        self.star.setStyleSheet('border:none;background:transparent;')
        self.star.setFixedSize(QSize(22, 22))
        self.star.clicked.connect(self._star)
        if show_star:
            lay.addWidget(self.star, 0, Qt.AlignTop)
        else:
            self.star.hide()
        self.set_theme(mode, starred)

    def set_theme(self, mode, starred=None):
        self.mode = mode
        if starred is not None:
            self.starred = starred
        self.icon_box.setStyleSheet('background:%s;border-radius:9px;' % c(mode, self.tone + '_soft'))
        self.icon_box.setPixmap(icons.pixmap(self.icon_name, c(mode, self.tone), 20, 1.7))
        self.star.setIcon(icons.icon('star_fill' if self.starred else 'star',
                                     c(mode, 'accent') if self.starred else c(mode, 'text3'), 15, 1.5))

    def _star(self):
        self.starred = not self.starred
        self.star.setIcon(icons.icon('star_fill' if self.starred else 'star',
                                     c(self.mode, 'accent') if self.starred else c(self.mode, 'text3'), 15, 1.5))
        self.starClicked.emit()


class StatCard(QFrame):
    def __init__(self, icon_name, icon_color, soft_color, label, value='0', sub='', mode='light', parent=None):
        super(StatCard, self).__init__(parent)
        self.setObjectName('StatCard')
        # 高度交给字体度量决定：固定 84px 在 Noto 字体（行高 20px）下会把 22px 的数值压扁成 19px，三行文字挤在一起
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        self.icon_box = QLabel()
        self.icon_box.setFixedSize(QSize(38, 38))
        self.icon_name = icon_name
        self.icon_color = icon_color
        self.soft = soft_color
        self.icon_box.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.icon_box, 0, Qt.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(2)
        self.label = QLabel(label)
        self.label.setObjectName('StatLabel')
        self.label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        col.addWidget(self.label)
        self.value = QLabel(value)
        self.value.setObjectName('StatValue')
        self.value.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        col.addWidget(self.value)
        self.sub = QLabel(sub)
        self.sub.setObjectName('StatSub')
        self.sub.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        col.addWidget(self.sub)
        lay.addLayout(col, 1)
        self.set_theme(mode)

    def set_theme(self, mode):
        self.icon_box.setStyleSheet(
            'background:%s;border-radius:9px;' % c(mode, self.soft))
        self.icon_box.setPixmap(icons.pixmap(self.icon_name, c(mode, self.icon_color), 20, 1.7))

    def set_value(self, value, sub=None):
        self.value.setText(str(value))
        if sub is not None:
            self.sub.setText(sub)


class LogPanel(QFrame):
    """页面底部的操作日志面板：默认加高、可拖动调整、字号更大、可复制。"""

    DEFAULT_HEIGHT = 220
    MIN_HEIGHT = 130
    MAX_HEIGHT = 420

    def __init__(self, mode, title='操作日志', parent=None):
        super(LogPanel, self).__init__(parent)
        self.setObjectName('Panel')
        self.mode = mode
        self._count = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 10)
        lay.setSpacing(5)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName('Section')
        self.title.setToolTip('拖动上方的分隔条可调整日志区高度；内容可滚动查看')
        head.addWidget(self.title)
        self.count = QLabel('共 0 条')
        self.count.setObjectName('Muted')
        head.addWidget(self.count)
        head.addStretch(1)
        self.copy_btn = QPushButton('复制')
        self.copy_btn.setMinimumHeight(0)
        self.copy_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.copy_btn.setToolTip('复制全部操作日志与运行结果')
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_all)
        head.addWidget(self.copy_btn)
        self.clear_btn = QPushButton('清空')
        self.clear_btn.setMinimumHeight(0)
        self.clear_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.clear_btn.setToolTip('清空当前日志显示（不影响操作审计与已保存文件）')
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setEnabled(False)
        self.clear_btn.clicked.connect(self.clear)
        head.addWidget(self.clear_btn)
        lay.addLayout(head)
        self.text = QTextEdit()
        self.text.setObjectName('LogText')
        self.text.setReadOnly(True)
        self.text.setAcceptRichText(True)
        self.text.setLineWrapMode(QTextEdit.WidgetWidth)
        self.text.setPlaceholderText('操作结果和命令输出会显示在这里；拖动上方分隔条可调整高度')
        # 日志面板最小高度 130：标题行(34) + 文本框(66) + 边距(18) + 间距(5) = 123，留出余量避免按钮与文字被压扁
        self.text.setMinimumHeight(66)
        lay.addWidget(self.text, 1)

    def clear(self):
        self.text.clear()
        self._count = 0
        self.count.setText('共 0 条')
        self.copy_btn.setEnabled(False)
        self.clear_btn.setEnabled(False)

    def _copy_all(self):
        content = self.text.toPlainText()
        if not content:
            return
        QApplication.clipboard().setText(content)
        self.copy_btn.setText('已复制')
        QTimer.singleShot(1200, self._reset_copy_text)

    def _reset_copy_text(self):
        try:
            self.copy_btn.setText('复制')
        except RuntimeError:
            pass

    def append(self, msg, level='info'):
        color = {'info': c(self.mode, 'text2'), 'ok': c(self.mode, 'ok'),
                 'warn': c(self.mode, 'accent'), 'err': c(self.mode, 'danger')}.get(level, c(self.mode, 'text2'))
        import time
        stamp = time.strftime('%H:%M:%S')
        esc = (msg or '').replace('<', '&lt;').replace('>', '&gt;').replace('\n', '<br>')
        weight = 'font-weight:600;' if level in ('warn', 'err') else ''
        self.text.append('<div style="margin:0 0 5px 0;">'
                         '<span style="color:%s;">%s</span>&nbsp;&nbsp;'
                         '<span style="color:%s;%s">%s</span></div>'
                         % (c(self.mode, 'text3'), stamp, color, weight, esc))
        self.text.moveCursor(self.text.textCursor().End)
        self._count += 1
        self.count.setText('共 %d 条' % self._count)
        if not self.copy_btn.isEnabled():
            self.copy_btn.setEnabled(True)
            self.clear_btn.setEnabled(True)


class PageHeader(QWidget):
    """模块页顶部标题区。"""

    def __init__(self, title, meta, mode, right_widgets=None, parent=None):
        super(PageHeader, self).__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(3)
        self.title = QLabel(title)
        self.title.setObjectName('PageTitle')
        self.title.setWordWrap(True)
        col.addWidget(self.title)
        self.meta = QLabel(meta)
        self.meta.setObjectName('SubTitle')
        # 副标题往往是整句说明：必须允许换行，否则整页最小宽度会被拉长到 1000px+，
        # 高缩放（逻辑分辨率变小）时标题文字直接冲出窗口/与右侧徽标挤在一起
        self.meta.setWordWrap(True)
        col.addWidget(self.meta)
        lay.addLayout(col, 1)
        if right_widgets:
            for w in right_widgets:
                lay.addWidget(w, 0, Qt.AlignTop)
        self.mode = mode

    def set_meta(self, text):
        self.meta.setText(text)


class TableCard(QFrame):
    """带空状态提示的表格容器。"""

    def __init__(self, mode, columns, parent=None):
        super(TableCard, self).__init__(parent)
        self.setObjectName('Panel')
        self.mode = mode
        from PyQt5.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # 单元格自动换行 + 行高随内容调整，配合可拖动列宽，避免长文本被 … 截断
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.ElideNone)
        self.table.verticalHeader().setDefaultSectionSize(38)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setStretchLastSection(True)
        hh.setMinimumSectionSize(56)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hh.setToolTip('拖动列边界可调整列宽；双击列标题自动适应内容；悬停单元格查看完整内容')
        self.table.setToolTip('拖动列边界可调整列宽；双击列标题自动适应内容；悬停单元格查看完整内容')
        hh.sectionDoubleClicked.connect(self._auto_fit_column)
        # 拖动列宽时防抖重算行高，避免长文本换行后被裁切
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_rows)
        hh.sectionResized.connect(lambda *_: self._fit_timer.start(60))
        lay.addWidget(self.table, 1)
        self.empty = QLabel('暂无数据')
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setObjectName('Muted')
        self.empty.setParent(self.table.viewport())
        self.empty.hide()

    def set_column_widths(self, widths):
        from PyQt5.QtWidgets import QHeaderView
        for i, w in enumerate(widths):
            if i < self.table.columnCount():
                # 最后一列是 Stretch 列：过大的初始宽度（如 1010）会在窗口变窄时触发横向滚动条，
                # 限制到一个合理上限，剩余空间仍由 StretchLastSection 自动铺满
                if i == len(widths) - 1 and w > 420:
                    w = 420
                self.table.setColumnWidth(i, w)
                if i < len(widths) - 1:
                    # 之前是 Fixed，用户无法拖动；统一改为 Interactive，保留默认列宽但允许拖动调整
                    self.table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)

    def _schedule_fit(self):
        if hasattr(self, '_fit_timer'):
            self._fit_timer.start(60)

    def _auto_fit_column(self, index):
        """双击列标题：按该列内容自动适配宽度（最后一条拉伸列不处理）。"""
        if index < 0 or index >= self.table.columnCount() - 1:
            return
        self.table.resizeColumnToContents(index)
        w = self.table.columnWidth(index)
        self.table.setColumnWidth(index, max(56, min(w + 10, 560)))
        self._schedule_fit()

    def fit_rows(self):
        """按当前各列宽度重算换行后的行高，长文本完整显示；保持最小 38px 行距。

        说明：在高 DPI（如 250% 缩放）下，Qt 自带的 resizeRowsToContents() 会按
        「列宽 - 少量余量」估算换行行数，遇到中文全角标点更容易少算一行，导致
        第二行文字被行高裁掉（实测 2.5 倍缩放时 43px 的两行文字只给了 41px）。
        这里再用 QFontMetrics 按实际可用宽度（列宽 - 单元格左右内边距 16px）逐格
        量一遍换行后的高度，并加上上下内边距 12px，取两者较大值。
        """
        if self.table.rowCount() <= 0:
            return
        from PyQt5.QtCore import QRect
        self.table.resizeRowsToContents()
        fm = self.table.fontMetrics()
        rows = self.table.rowCount()
        cols = self.table.columnCount()
        for r in range(rows):
            need = 38
            for c in range(cols):
                it = self.table.item(r, c)
                if it is not None and it.text():
                    w = self.table.columnWidth(c)
                    # 单元格左右内边距 8+8，再留 12px 余量给边框/焦点框；
                    # 余量取太小会在临界宽度上误判为「一行放得下」，实际绘制却换了行。
                    inner = max(20, w - 28)
                    br = fm.boundingRect(QRect(0, 0, inner, 100000), Qt.TextWordWrap, it.text())
                    need = max(need, br.height() + 14)
                wgt = self.table.cellWidget(r, c)
                if wgt is not None:
                    need = max(need, wgt.sizeHint().height() + 8)
            cur = self.table.rowHeight(r)
            if cur < need:
                self.table.setRowHeight(r, min(need, 600))

    def show_empty(self, text='暂无共享文件夹\n点击左上角「新建共享」开始'):
        self.empty.setText(text)
        self.empty.resize(self.table.viewport().size())
        self.empty.show()

    def hide_empty(self):
        self.empty.hide()

    def resizeEvent(self, e):
        super(TableCard, self).resizeEvent(e)
        if self.empty.isVisible():
            self.empty.resize(self.table.viewport().size())


class Toggle(QToolButton):
    """简单的开关（用于标题栏 / 设置项）。"""
    toggledOn = pyqtSignal(bool)

    def __init__(self, on=False, mode='light', parent=None):
        super(Toggle, self).__init__(parent)
        self.setCheckable(True)
        self.setChecked(on)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(QSize(38, 20))
        self.toggled.connect(self.toggledOn.emit)
        self.mode = mode

    def paintEvent(self, e):
        from PyQt5.QtGui import QPainter, QPainterPath
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        on = self.isChecked()
        track = QColor(c(self.mode, 'accent') if on else c(self.mode, 'border_strong'))
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(0, 1, 38, 18, 9, 9)
        p.setBrush(QColor('#FFFFFF'))
        p.drawEllipse(QPoint(28 if on else 10, 10), 7, 7)
        p.end()


class Toast(QLabel):
    """右下角轻提示。"""

    def __init__(self, parent, text, kind='ok', mode='light'):
        super(Toast, self).__init__(parent)
        self.setText(text)
        color = c(mode, 'ok') if kind == 'ok' else c(mode, 'danger') if kind == 'err' else c(mode, 'accent')
        self.setStyleSheet(
            'background:%s;color:#FFFFFF;border-radius:8px;padding:10px 16px;font-size:13px;' % color)
        self.adjustSize()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def popup(self, ms=2200):
        from PyQt5.QtCore import QTimer
        parent = self.parent()
        if parent:
            self.move(parent.width() - self.width() - 28, parent.height() - self.height() - 26)
        self.show()
        self.raise_()
        QTimer.singleShot(ms, self.hide)
