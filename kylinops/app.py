# -*- coding: utf-8 -*-
"""主窗口：无边框标题栏 + 侧边图标栏 + 页面路由 + 主题切换。"""

import os
import sys

from PyQt5.QtCore import QPoint, QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QCursor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (QApplication, QDesktopWidget, QFrame, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QScrollArea, QSizeGrip, QStackedWidget,
                             QVBoxLayout, QWidget)

from . import core
from . import icons
from . import privilege
from .theme import c, stylesheet
from .ui import home as home_ui
from .ui import kylin_pages as kp
from .ui import modules as mod
from .ui import reinstall as krep
from .ui.share import SharePage
from .ui.users import UserModule
from .ui.widgets import SideBar, TitleBar, badge


SIDE_ITEMS = [
    ('home', 'home', '首页'),
    ('share', 'share', '共享管家'),
    ('users', 'users', '用户管理'),
    ('chat', 'chat', '智能问答'),
    ('scan', 'scan', '扫描搭档'),
    ('printer', 'printer', '打印雷达'),
    ('usb', 'usb', 'USB 值守'),
    ('network', 'network', '网络管家'),
    ('log', 'log', '日志哨兵'),
    ('repair', 'wrench', '系统修复'),
    ('snapshot', 'restore', '系统还原点'),
    ('boot', 'shield', '引导修复'),
    ('security', 'shield', '安全策略'),
    ('ime', 'chat', '输入法守护'),
    ('regedit', 'sliders', '桌面配置备份'),
    ('dir', 'folder', '目录管家'),
    ('lib', 'heart', '运行库医生'),
    ('driverbuild', 'chip', '驱动编译'),
    ('appstore', 'box', '应用商店修复'),
    ('reinstall', 'restore', '重装搬家'),
    ('---', '', ''),
    ('tool_health', 'shield', '一键体检'),
    ('tool_task', 'clock', '任务中心'),
    ('tool_audit', 'list', '操作审计'),
    ('tool_export', 'box', '配置导入导出'),
    ('driver', 'chip', '驱动备份'),
]

PAGE_CLASSES = {
    'share': SharePage,
    'users': UserModule,
    'chat': mod.ChatModule,
    'scan': mod.ScanModule,
    'printer': mod.PrinterModule,
    'usb': mod.UsbModule,
    'network': mod.NetworkModule,
    'log': mod.LogModule,
    'repair': mod.RepairModule,
    'snapshot': kp.SnapshotModule,
    'boot': kp.BootModule,
    'security': kp.SecurityModule,
    'ime': kp.ImeModule,
    'driver': mod.DriverModule,
    'driverbuild': mod.DriverBuildModule,
    'appstore': mod.AppStoreModule,
    'regedit': mod.ConfigModule,
    'dir': mod.DirModule,
    'lib': mod.LibModule,
    'tool_health': mod.HealthTool,
    'tool_task': mod.TaskTool,
    'tool_audit': mod.AuditTool,
    'tool_export': mod.ExportTool,
    'reinstall': krep.ReinstallModule,
}

TITLES = {'home': '首页'}
for _k, _t, _d, _i, _c in home_ui.MODULES:
    TITLES[_k] = _t
for _k, _t, _d, _i in home_ui.TOOLS:
    TITLES[_k] = _t
for _w in home_ui.WORKSPACES:
    TITLES[_w['key']] = _w['name']
TITLES['settings'] = '设置'

# 侧栏只显示一级入口：首页 + 5 个工作台（下方设置按钮由 SideBar 固定）
NAV_ITEMS = [('home', 'home', '首页')]
NAV_ITEMS += [(w['key'], w['icon'], w['name']) for w in home_ui.WORKSPACES]


class Ctx(object):
    def __init__(self, app, mode='light'):
        self.app = app
        self.mode = mode
        self.sys = core.SysInfo()
        self.config = core.load_config()
        self.tasks = core.TaskCenter()
        self.mode = self.config.get('theme', mode)


class SettingsPage(QWidget):
    def __init__(self, ctx, on_theme=None, parent=None):
        super(SettingsPage, self).__init__(parent)
        self.ctx = ctx
        self.on_theme = on_theme
        self.setObjectName('Page')
        # 放进滚动区：高缩放倍率下逻辑分辨率可能只有 500~600px 高，内容超高时可滚动而不是把文字挤变形
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName('Page')
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)

        title = QLabel('设置与关于')
        title.setObjectName('PageTitle')
        lay.addWidget(title)

        info = QFrame()
        info.setObjectName('Panel')
        il = QVBoxLayout(info)
        il.setContentsMargins(18, 14, 18, 14)
        il.setSpacing(6)
        rows = [
            ('程序版本', '%s %s' % (core.APP_NAME, core.APP_VERSION)),
            ('运行权限', privilege.describe_elevation()),
            ('运行环境', '%s / %s / %s' % (ctx.sys.os_name, ctx.sys.kernel, ctx.sys.arch)),
            ('主机', '%s（%s）' % (ctx.sys.hostname, ctx.sys.ip)),
            ('当前用户', '%s%s' % (ctx.sys.user, '（管理员权限）' if core.is_root() else '')),
            ('配置目录', core.STATE_DIR),
            ('备份目录', core.BACKUP_DIR),
            ('后端依赖', 'Samba 4.x / CUPS / systemd / NetworkManager / kysec'),
        ]
        for k, v in rows:
            r = QHBoxLayout()
            kl = QLabel(k)
            kl.setMinimumWidth(90)
            kl.setObjectName('Muted')
            r.addWidget(kl)
            vl = QLabel(v)
            vl.setWordWrap(True)
            r.addWidget(vl, 1)
            il.addLayout(r)
        lay.addWidget(info)

        note = QLabel('提示：本程序默认以最高权限（root）启动，打开即可直接改共享、服务、防火墙。\n'
                      '启动时会先尝试 sudo 免密 / pkexec 认证框，都不可用时弹密码框，由你输入登录密码提权。\n'
                      '所有写操作都会记录到操作审计里，可在「操作审计」查看与导出。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)


class MainWindow(QWidget):
    def __init__(self, ctx):
        super(MainWindow, self).__init__()
        self.ctx = ctx
        self.pages = {}
        self.current_key = 'home'
        self.setWindowTitle('%s %s' % (core.APP_NAME, core.APP_VERSION))
        self.setWindowIcon(self._app_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        # 最小尺寸不再写死 1024x620：高缩放倍率下逻辑屏幕可能只有 900x500 左右，
        # 写死会把窗口撑到屏幕外，右侧/底部内容被切掉或互相挤压
        scr = QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else QDesktopWidget().availableGeometry()
        self.setMinimumSize(QSize(max(1, min(820, avail.width())), max(1, min(500, avail.height()))))
        self.resize(1400, 872)
        self._fit_to_screen()
        self._center()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QWidget()
        self.root.setObjectName('WindowRoot')
        outer.addWidget(self.root)

        lay = QVBoxLayout(self.root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.titlebar = TitleBar(ctx.mode)
        lay.addWidget(self.titlebar)
        self.titlebar.btn_min.clicked.connect(self.showMinimized)
        self.titlebar.btn_max.clicked.connect(self._toggle_max)
        self.titlebar.btn_close.clicked.connect(self.close)
        self.titlebar.themeToggled.connect(self.toggle_theme)
        self.titlebar.searchRequested.connect(self._search)
        self.titlebar.search.textChanged.connect(self._search_live)

        body = QWidget()
        body.setObjectName('Body')
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.side = SideBar(NAV_ITEMS, ctx.mode)
        self.side.moduleClicked.connect(self.open)
        bl.addWidget(self.side)

        self.stack = QStackedWidget()
        bl.addWidget(self.stack, 1)
        lay.addWidget(body, 1)

        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 0, 0)
        grip_row.addStretch(1)
        grip = QSizeGrip(self.root)
        grip.setFixedSize(14, 14)
        grip_row.addWidget(grip)
        lay.addLayout(grip_row)

        self.apply_theme(ctx.mode)
        self.open('home')

        self._grip_timer = QTimer(self)
        self._grip_timer.timeout.connect(self._tick_status)
        self._grip_timer.start(4000)

    # ------------------------------------------------ 基础
    def _app_icon(self):
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor('#E9932F'))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 0, 64, 64, 14, 14)
        p.end()
        painter_icon = icons.pixmap('share', '#FFFFFF', 40, 2.0)
        p2 = QPainter(pm)
        p2.drawPixmap(12, 12, painter_icon)
        p2.end()
        return QIcon(pm)

    def _fit_to_screen(self):
        """窗口不要超出屏幕：按「可用区域」等比缩小，最小尺寸也不得大于屏幕。"""
        scr = QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else QDesktopWidget().availableGeometry()
        aw, ah = max(320, avail.width()), max(320, avail.height())
        min_w, min_h = min(820, aw), min(500, ah)
        if self.minimumWidth() != min_w or self.minimumHeight() != min_h:
            self.setMinimumSize(QSize(min_w, min_h))
        w = min(self.width(), max(1, aw - 12))
        h = min(self.height(), max(1, ah - 12))
        w = max(min_w, min(w, aw))
        h = max(min_h, min(h, ah))
        if self.width() != w or self.height() != h:
            self.resize(w, h)

    def _center(self):
        scr = QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else QDesktopWidget().availableGeometry()
        x = avail.x() + max(0, (avail.width() - self.width()) // 2)
        y = avail.y() + max(0, (avail.height() - self.height()) // 2)
        self.move(QPoint(x, y))

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
            self.titlebar.btn_max.setIcon(icons.icon('max', c(self.ctx.mode, 'text2'), 14, 1.6))
        else:
            self.showMaximized()
            self.titlebar.btn_max.setIcon(icons.icon('restore', c(self.ctx.mode, 'text2'), 14, 1.6))

    def _tick_status(self):
        if self.current_key == 'share' and 'share' in self.pages:
            page = self.pages['share']
            if page.isVisible():
                try:
                    from . import samba as samba_backend
                    ses = len(samba_backend.sessions())
                    page.card_active.set_value(ses, '当前无连接' if not ses else '客户端在线使用中')
                except Exception:
                    pass

    # ------------------------------------------------ 主题
    def apply_theme(self, mode):
        self.ctx.mode = mode
        self.ctx.config['theme'] = mode
        core.save_config(self.ctx.config)
        self.setStyleSheet(stylesheet(mode))
        self.titlebar.set_theme(mode)
        self.side.retheme(mode) if hasattr(self.side, 'retheme') else None
        for key, page in self.pages.items():
            if hasattr(page, 'apply_theme'):
                page.apply_theme(mode)
        # 依赖配色创建的页面直接重建，保证颜色正确
        dynamic = ('chat', 'regedit')
        for key in list(self.pages.keys()):
            if key in dynamic:
                old = self.pages.pop(key)
                self.stack.removeWidget(old)
                old.deleteLater()

    def toggle_theme(self):
        mode = 'dark' if self.ctx.mode == 'light' else 'light'
        cur = self.current_key
        self.apply_theme(mode)
        if cur in ('chat', 'regedit'):
            self.open(cur)

    # ------------------------------------------------ 路由
    def open(self, key):
        existed = key in self.pages
        if key == 'settings':
            if 'settings' not in self.pages:
                settings = SettingsPage(self.ctx, on_theme=None)
                self.pages['settings'] = settings
                self.stack.addWidget(settings)
            page = self.pages['settings']
        elif key == 'home':
            if 'home' not in self.pages:
                home = home_ui.HomePage(self.ctx)
                home.moduleOpen.connect(self.open)
                self.pages['home'] = home
                self.stack.addWidget(home)
            page = self.pages['home']
        elif key in home_ui.HUB_BY_KEY:
            if key not in self.pages:
                hub = home_ui.WorkspacePage(self.ctx, key)
                hub.moduleOpen.connect(self.open)
                self.pages[key] = hub
                self.stack.addWidget(hub)
            page = self.pages[key]
        else:
            if key not in self.pages:
                cls = PAGE_CLASSES.get(key)
                if cls is None:
                    return
                page = cls(self.ctx)
                self.pages[key] = page
                self.stack.addWidget(page)
            page = self.pages[key]
        self.stack.setCurrentWidget(page)
        self.current_key = key
        nav_keys = [s[0] for s in NAV_ITEMS]
        if key in nav_keys:
            nav_key = key
        elif key in home_ui.MODULE_TO_HUB:
            nav_key = home_ui.MODULE_TO_HUB[key]
        else:
            nav_key = 'home'
        self.side.select(nav_key)
        self.titlebar.set_crumb(self._crumb_of(key), self._icon_of(key))
        if hasattr(page, 'refresh') and key != 'home' and existed:
            try:
                page.refresh()
            except Exception:
                pass

    @staticmethod
    def _crumb_of(key):
        if key == 'home':
            return '首页'
        if key in home_ui.HUB_BY_KEY:
            return home_ui.HUB_BY_KEY[key]['name']
        if key in home_ui.MODULE_TO_HUB:
            hub = home_ui.HUB_BY_KEY[home_ui.MODULE_TO_HUB[key]]
            return '%s / %s' % (hub['name'], TITLES.get(key, key))
        return TITLES.get(key, key)

    @staticmethod
    def _icon_of(key):
        if key in home_ui.HUB_BY_KEY:
            return home_ui.HUB_BY_KEY[key]['icon']
        if key in home_ui.MODULE_META:
            return home_ui.MODULE_META[key]['icon']
        if key == 'home':
            return 'home'
        if key == 'settings':
            return 'gear'
        for k, icon_name, tip in SIDE_ITEMS:
            if k == key:
                return icon_name
        return 'home'

    # ------------------------------------------------ 搜索
    def _search_live(self, text):
        if text.strip():
            if self.current_key != 'home':
                self.open('home')
            self.pages['home'].set_filter(text)

    def _search(self, text):
        text = text.strip().lower()
        if not text:
            return
        for w in home_ui.WORKSPACES:
            if text in w['name'].lower() or text in w['desc'].lower():
                self.open(w['key'])
                return
        for key, meta in home_ui.MODULE_META.items():
            hay = ('%s %s %s' % (meta['name'], meta['desc'], key)).lower()
            if text in hay:
                self.open(key)
                return
        self.open('home')
        self.pages['home'].set_filter(text)

    # ------------------------------------------------ 事件
    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            if Qt.Key_1 <= e.key() <= Qt.Key_9:
                idx = e.key() - Qt.Key_1
                if idx < len(home_ui.WORKSPACES):
                    self.open(home_ui.WORKSPACES[idx]['key'])
                    return
            if e.key() == Qt.Key_N:
                self.open('share')
                page = self.pages.get('share')
                if page:
                    page._new()
                    return
            if e.key() == Qt.Key_Q:
                self.close()
                return
        if e.key() == Qt.Key_F5 and hasattr(self.pages.get(self.current_key), 'refresh'):
            self.pages[self.current_key].refresh()
            return
        super(MainWindow, self).keyPressEvent(e)


def _pick_font():
    from PyQt5.QtGui import QFont, QFontDatabase, QFontInfo
    families = set(QFontDatabase().families())
    for name in ('Noto Sans CJK SC', 'Source Han Sans SC', 'WenQuanYi Micro Hei',
                 'Noto Sans CJK CN', 'Microsoft YaHei'):
        if name in families:
            f = QFont(name)
            f.setPixelSize(13)
            return f
    f = QFont()
    f.setPixelSize(13)
    return f


def _install_excepthook(self_test=False):
    """兜底：任何未捕获异常都写日志 + 弹提示，而不是让整个程序直接闪退。"""
    import traceback
    from PyQt5.QtWidgets import QApplication, QMessageBox

    def _hook(exc_type, exc, tb):
        if exc_type is KeyboardInterrupt:
            return
        text = ''.join(traceback.format_exception(exc_type, exc, tb))
        try:
            import time
            core.ensure_dir(core.STATE_DIR)
            path = os.path.join(core.STATE_DIR, 'crash.log')
            with open(path, 'a', encoding='utf-8') as fp:
                fp.write('\n===== %s =====\n%s' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
        except Exception:
            path = '(日志写入失败)'
        if self_test:
            return
        try:
            if QApplication.instance() is not None:
                QMessageBox.warning(None, '操作出错',
                                    '这一步执行失败了，程序本身没有退出。\n\n%s\n\n'
                                    '详细信息已记录到：%s' % (str(exc)[:300], path))
        except Exception:
            pass

    sys.excepthook = _hook


def run(argv=None):
    argv = argv or sys.argv
    # --page <key>：启动后直接打开指定页面（例如 --page reinstall），方便做快捷方式
    page = ''
    skip = False
    qt_argv = []
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a == '--page':
            skip = True
            page = argv[i + 1] if i + 1 < len(argv) else ''
            continue
        if a.startswith('--page='):
            page = a.split('=', 1)[1]
            continue
        if a in ('--elevated', '--no-elevate'):
            continue
        qt_argv.append(a)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(qt_argv)
    app.setApplicationName(core.APP_NAME)
    app.setApplicationVersion(core.APP_VERSION)
    app.setStyle('Fusion')
    app.setFont(_pick_font())

    # ---- 启动即要最高权限：拿不到 root 就先提权，本进程退出
    self_test = bool(os.environ.get('KYLINOPS_SELFTEST'))
    if not privilege.ensure_root(app, argv, interactive=not self_test):
        return 0
    core.refresh_state_paths()
    _install_excepthook(self_test)

    ctx = Ctx(app, mode='light')
    win = MainWindow(ctx)
    win.show()
    if page:
        QTimer.singleShot(300, lambda: win.open(page))
    if os.environ.get('KYLINOPS_SELFTEST'):
        from PyQt5.QtCore import QTimer as _QTimerSelfTest
        _QTimerSelfTest.singleShot(1200, app.quit)
        print('自检：主窗口构建完成，版本 %s' % core.APP_VERSION)
    return app.exec_()
