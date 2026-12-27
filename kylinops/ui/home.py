# -*- coding: utf-8 -*-
"""首页与工作台：一级工作台（5 个）→ 二级分组 → 三级功能页。

v1.7 整合：原首页 17 个平铺模块 + 5 个工具入口，收敛为 5 个一级工作台；
工作台页再按二级分组展示具体功能卡片，点击进入原有模块页面（三级）。
MODULES / TOOLS 平铺清单保留，供搜索、标题和旧测试兼容。
"""

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from .. import core, icons
from ..theme import c
from .widgets import FlowLayout, ModuleCard, badge, fit_button

# 模块列表：(key, 名称, 描述, 图标, 主题色)。保留平铺定义，兼容搜索与旧测试。
MODULES = [
    ('share', '共享管家', '文件夹与打印机共享、访问权限、连接会话', 'share', 'accent'),
    ('users', '用户管理', '系统账号：添加、删除、改密码、用户组、生效时间、全局密码规则', 'users', 'info'),
    ('chat', '智能问答', '本地知识库问答 · 教它就会更聪明 · 一键执行维护动作', 'chat', 'ok'),
    ('scan', '扫描搭档', '扫描到 PC · 设备注册 · 一键写 hosts 配置', 'scan', 'purple'),
    ('printer', '打印雷达', '局域网打印机发现 · 型号识别 · 驱动安装 · 打印环境体检', 'printer', 'accent'),
    ('usb', 'USB 值守', 'USB 端口设备监控 · 安全移除 · 授权诊断', 'usb', 'teal'),
    ('network', '网络管家', 'hosts / IP / DNS / 无线网络配置', 'network', 'info'),
    ('log', '日志哨兵', '系统与应用程序日志采集 · 故障修复建议', 'log', 'danger'),
    ('repair', '系统修复', 'APT 依赖修复 · 网络栈重置 · 时间同步 · 缓存清理 · 更新回滚', 'wrench', 'purple'),
    ('snapshot', '系统还原点', '关键配置快照与一键回滚（GRUB / fstab / Samba / sudoers / dconf）', 'restore', 'info'),
    ('boot', '引导修复', 'fstab 核对 · fsck 预演 · GRUB 救援参数（卡 logo / 黑屏）', 'shield', 'danger'),
    ('security', '安全策略助手', 'kysec 执行控制 · 防火墙位置 · 执行白名单 · sudoers', 'shield', 'info'),
    ('ime', '输入法守护', 'fcitx 诊断 · 重启输入法 · 重建配置 · 搜狗版本检查', 'chat', 'teal'),
    ('dir', '目录管家', '系统盘瘦身向导 · 空间分析 · 大文件与缓存清理', 'folder', 'accent'),
    ('regedit', '桌面配置备份', '桌面配置（dconf / gsettings）备份、还原与导出', 'sliders', 'purple'),
    ('lib', '运行库医生', '运行库体检 · so 缺失诊断 · 一键修复', 'heart', 'teal'),
    ('driverbuild', '驱动编译', '查找驱动源码 · 检查内核头文件 · 编译与安装内核模块（.ko）', 'chip', 'info'),
    ('appstore', '应用商店修复', '诊断并修复麒麟软件商店：包、进程、源、缓存、日志与依赖', 'box', 'danger'),
    ('reinstall', '重装搬家', '重装系统前把激活、配置、软件清单和文件备份到 U 盘，重装后逐项搬回来（每个目录都有白话说明）', 'restore', 'ok'),
]

TOOLS = [
    ('tool_health', '一键体检', '共享 / 打印 / USB / 网络 / 日志自检 + 根目录空间分析', 'shield'),
    ('tool_task', '任务中心', '长任务进度与历史记录', 'clock'),
    ('tool_audit', '操作审计', '删除等高风险操作留痕与导出', 'list'),
    ('tool_export', '配置导入导出', '收藏 / 白名单 / hosts 方案打包', 'box'),
    ('driver', '驱动备份', '二级工具：内核模块与驱动配置归档（排障记录）', 'chip'),
]

_TOOL_TONES = {
    'tool_health': 'danger',
    'tool_task': 'info',
    'tool_audit': 'purple',
    'tool_export': 'accent',
    'driver': 'teal',
}

# 一级工作台：每个工作台内有 1~3 个二级分组，分组内是三级功能卡片。
WORKSPACES = [
    {
        'key': 'hub_net', 'name': '网络与外设', 'icon': 'network', 'tone': 'info',
        'desc': '共享文件夹、网络配置、局域网扫描、打印与 USB 外设',
        'groups': [
            ('共享与网络', '共享账号、访问权限、IP / DNS / hosts 与局域网设备',
             ['share', 'network', 'scan']),
            ('打印与外设', '网络打印机发现、驱动安装、打印体检与 USB 设备管理',
             ['printer', 'usb']),
        ],
    },
    {
        'key': 'hub_security', 'name': '账号与安全', 'icon': 'shield', 'tone': 'purple',
        'desc': '系统账号、密码、用户组、sudo 与安全基线',
        'groups': [
            ('账号与权限', 'Windows 风格用户管理、sudo 与 kysec 安全策略',
             ['users', 'security']),
        ],
    },
    {
        'key': 'hub_ops', 'name': '系统运维', 'icon': 'wrench', 'tone': 'danger',
        'desc': '体检、日志、修复、还原点、引导、应用商店、任务与审计',
        'groups': [
            ('体检与日志', '一键体检、根目录分析、系统日志采集与报修包',
             ['tool_health', 'log']),
            ('修复与回滚', '依赖修复、系统还原点、引导修复、应用商店修复',
             ['repair', 'snapshot', 'boot', 'appstore']),
            ('任务与记录', '后台任务、操作审计与配置导入导出',
             ['tool_task', 'tool_audit', 'tool_export']),
            ('重装与迁移', '重装系统前备份、重装后还原（小白向导，逐项说明每个目录）',
             ['reinstall']),
        ],
    },
    {
        'key': 'hub_storage', 'name': '存储与驱动', 'icon': 'folder', 'tone': 'accent',
        'desc': '磁盘瘦身、运行库、驱动源码编译与驱动备份',
        'groups': [
            ('存储与运行库', '系统盘瘦身、目录迁移、ELF 依赖与运行库修复',
             ['dir', 'lib']),
            ('驱动管理', '查找驱动源码并编译内核模块，备份 / 还原驱动',
             ['driverbuild', 'driver']),
        ],
    },
    {
        'key': 'hub_desktop', 'name': '桌面与智能', 'icon': 'sliders', 'tone': 'teal',
        'desc': '桌面配置、输入法守护与本地知识库问答',
        'groups': [
            ('桌面体验', 'dconf / gsettings 备份与输入法修复', ['regedit', 'ime']),
            ('智能助手', '本地离线知识库、经验教学与一键排查', ['chat']),
        ],
    },
]

# 统一的功能元数据：key -> {name, desc, icon, color}
MODULE_META = {}
for _k, _n, _d, _i, _col in MODULES:
    MODULE_META[_k] = {'name': _n, 'desc': _d, 'icon': _i, 'color': _col}
for _k, _n, _d, _i in TOOLS:
    MODULE_META[_k] = {'name': _n, 'desc': _d, 'icon': _i,
                       'color': _TOOL_TONES.get(_k, 'accent')}

HUB_BY_KEY = dict((w['key'], w) for w in WORKSPACES)
MODULE_TO_HUB = {}
for _w in WORKSPACES:
    for _gname, _gdesc, _keys in _w['groups']:
        for _k in _keys:
            MODULE_TO_HUB[_k] = _w['key']

HINTS = '工作台 → 二级分组 → 功能页 · 星标收藏 · Ctrl+1~5 快速切换'
CARD_MIN_W = 300
HOME_CARD_MIN_W = 238
MAX_HUB_COLS = 5
QUICK_KEYS = ('tool_health', 'tool_task', 'tool_audit')


class HomePage(QWidget):
    moduleOpen = pyqtSignal(str)

    def __init__(self, ctx, parent=None):
        super(HomePage, self).__init__(parent)
        self.ctx = ctx
        self.mode = ctx.mode
        self.cards = {}
        self.result_cards = {}
        self._cols = 3
        self.favorites = set()
        for _k in set(ctx.config.get('favorites', [])):
            if _k in HUB_BY_KEY:
                self.favorites.add(_k)
            elif _k in MODULE_TO_HUB:
                # 旧版收藏的是具体模块：迁移为收藏其所属工作台
                self.favorites.add(MODULE_TO_HUB[_k])
        self.filter_text = ''
        self.only_fav = False
        self.setObjectName('Page')

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        body.setObjectName('Page')
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 18, 22, 20)
        lay.setSpacing(14)

        # ---- Hero
        self.hero = QFrame()
        self.hero.setObjectName('Hero')
        hl = QHBoxLayout(self.hero)
        hl.setContentsMargins(26, 20, 22, 20)
        hl.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.title = QLabel('运维总管')
        self.title.setObjectName('Title')
        col.addWidget(self.title)
        self.sub = QLabel('KylinOps · 桌面运维工具箱 · 银河麒麟 V10 适配版')
        self.sub.setObjectName('Muted')
        col.addWidget(self.sub)
        self.desc = QLabel('%d 个工作台 · %d 项功能模块 · %d 个运维工具 · 按「工作台 → 分组 → 功能」三级组织'
                            % (len(WORKSPACES), len(MODULES), len(TOOLS)))
        self.desc.setObjectName('SubTitle')
        self.desc.setWordWrap(True)
        col.addWidget(self.desc)
        hl.addLayout(col, 1)
        right = QVBoxLayout()
        right.setSpacing(8)
        self.ver_badge = badge(core.APP_VERSION, 'warn')
        right.addWidget(self.ver_badge, 0, Qt.AlignRight)
        self.admin_badge = badge('管理员权限' if core.is_root() else '标准权限',
                                 'ok' if core.is_root() else 'warn')
        right.addWidget(self.admin_badge, 0, Qt.AlignRight)
        hl.addLayout(right)
        lay.addWidget(self.hero)

        # ---- 分段控制
        seg_row = QHBoxLayout()
        seg_row.addStretch(1)
        self.seg_all = QPushButton('全部工作台')
        self.seg_all.setObjectName('Segment')
        self.seg_all.setCheckable(True)
        self.seg_all.setChecked(True)
        self.seg_all.setCursor(Qt.PointingHandCursor)
        self.seg_fav = QPushButton('收藏')
        self.seg_fav.setObjectName('Segment')
        self.seg_fav.setCheckable(True)
        self.seg_fav.setCursor(Qt.PointingHandCursor)
        self.seg_all.clicked.connect(lambda: self._segment(False))
        self.seg_fav.clicked.connect(lambda: self._segment(True))
        seg_row.addWidget(self.seg_all)
        seg_row.addWidget(self.seg_fav)
        seg_row.addStretch(1)
        lay.addLayout(seg_row)

        # ---- 一级工作台网格
        head = QHBoxLayout()
        self.section = QLabel('工作台 · %d 个' % len(WORKSPACES))
        self.section.setObjectName('Section')
        head.addWidget(self.section)
        head.addStretch(1)
        self.hint = QLabel(HINTS)
        self.hint.setObjectName('SubTitle')
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.hint.setMinimumWidth(0)
        head.addWidget(self.hint, 1)
        lay.addLayout(head)

        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        lay.addLayout(self.grid)
        self._build_grid()

        # ---- 搜索结果区（输入搜索词时显示具体功能）
        self.result_box = QWidget()
        rl = QVBoxLayout(self.result_box)
        rl.setContentsMargins(0, 4, 0, 0)
        rl.setSpacing(10)
        self.result_head = QLabel('相关功能')
        self.result_head.setObjectName('Section')
        rl.addWidget(self.result_head)
        self.result_grid_box = QWidget()
        self.result_grid = QGridLayout(self.result_grid_box)
        self.result_grid.setContentsMargins(0, 0, 0, 0)
        self.result_grid.setHorizontalSpacing(12)
        self.result_grid.setVerticalSpacing(12)
        rl.addWidget(self.result_grid_box)
        self.result_empty = QLabel('没有匹配的功能，试试「共享」「驱动」「体检」等关键词')
        self.result_empty.setObjectName('SubTitle')
        rl.addWidget(self.result_empty)
        self.result_box.hide()
        lay.addWidget(self.result_box)

        # ---- 快捷入口（常用运维动作，不占工作台卡片）
        # 用流式布局：窗口变窄时自动换行，不会把按钮挤到比文字还窄
        self.quick_box = QWidget()
        self.quick_box.setObjectName('QuickBox')
        self.quick_layout = FlowLayout(self.quick_box, hspacing=8, vspacing=8)
        self.quick_layout.setContentsMargins(0, 4, 0, 0)
        quick_lb = QLabel('快捷入口')
        quick_lb.setObjectName('SubTitle')
        self.quick_layout.addWidget(quick_lb)
        self._quick_widgets = [quick_lb]
        for key in QUICK_KEYS:
            meta = MODULE_META[key]
            btn = QPushButton(meta['name'])
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.moduleOpen.emit(k))
            fit_button(btn)
            self.quick_layout.addWidget(btn)
            self._quick_widgets.append(btn)
        lay.addWidget(self.quick_box)
        lay.addStretch(1)
        self._relayout(force=True)

    def _build_grid(self):
        for i, w in enumerate(WORKSPACES):
            key = w['key']
            count = sum(len(g[2]) for g in w['groups'])
            desc = '%d 项 · %s' % (count, w['desc'])
            card = ModuleCard(key, w['name'], desc, w['icon'], self.mode,
                              starred=key in self.favorites, tone=w['tone'])
            card.clicked.connect(lambda k=key: self.moduleOpen.emit(k))
            card.starClicked.connect(lambda k=key: self._toggle_fav(k))
            self.grid.addWidget(card, i // self._cols, i % self._cols)
            self.cards[key] = card
        for col in range(MAX_HUB_COLS):
            self.grid.setColumnStretch(col, 1)

    def _result_card(self, key):
        card = self.result_cards.get(key)
        if card is not None:
            return card
        meta = MODULE_META[key]
        hub = HUB_BY_KEY[MODULE_TO_HUB[key]]
        desc = '%s · %s' % (hub['name'], meta['desc'])
        card = ModuleCard(key, meta['name'], desc, meta['icon'], self.mode,
                          tone=meta['color'], show_star=False)
        card.clicked.connect(lambda k=key: self.moduleOpen.emit(k))
        self.result_cards[key] = card
        return card

    # ------------------------------------------------------------ 自适应
    def _calc_cols(self, avail):
        return max(1, min(MAX_HUB_COLS, int(avail // HOME_CARD_MIN_W)))

    def _relayout(self, force=False):
        if not hasattr(self, 'grid'):
            return
        avail = max(200, self.width() - 48)
        cols = self._calc_cols(avail)
        if not force and cols == self._cols:
            return
        self._cols = cols
        for i in range(MAX_HUB_COLS):
            self.grid.setColumnStretch(i, 1 if i < cols else 0)
        self._apply_filter()

    def resizeEvent(self, e):
        super(HomePage, self).resizeEvent(e)
        self._relayout()

    def showEvent(self, e):
        super(HomePage, self).showEvent(e)
        # 窗口在其它页面时被缩放，回到首页时强制重算列数，避免布局停在旧宽度
        QTimer.singleShot(0, lambda: self._relayout(force=True))

    def _toggle_fav(self, key):
        if key in self.favorites:
            self.favorites.discard(key)
        else:
            self.favorites.add(key)
        self.ctx.config['favorites'] = sorted(self.favorites)
        core.save_config(self.ctx.config)
        for k, card in self.cards.items():
            card.starred = k in self.favorites
            card.set_theme(self.mode)
        if self.only_fav:
            self._apply_filter()

    def _segment(self, fav):
        self.only_fav = fav
        self.seg_all.setChecked(not fav)
        self.seg_fav.setChecked(fav)
        self._apply_filter()

    def set_filter(self, text):
        self.filter_text = (text or '').strip().lower()
        self._apply_filter()

    def _apply_filter(self):
        text = self.filter_text
        matched = []
        if text:
            for key, meta in MODULE_META.items():
                hay = ('%s %s %s' % (meta['name'], meta['desc'], key)).lower()
                if text in hay:
                    matched.append(key)

        visible_hubs = 0
        hub_idx = 0
        for w in WORKSPACES:
            key = w['key']
            card = self.cards.get(key)
            if not card:
                continue
            visible = True
            if self.only_fav and key not in self.favorites:
                visible = False
            if text:
                parts = [w['name'], w['desc']]
                for gname, gdesc, keys in w['groups']:
                    parts.extend([gname, gdesc])
                hub_hay = ' '.join(parts).lower()
                contains = any(k in matched for _gn, _gd, keys in w['groups'] for k in keys)
                if text not in hub_hay and not contains:
                    visible = False
            card.setVisible(visible)
            if visible:
                self.grid.addWidget(card, hub_idx // self._cols, hub_idx % self._cols)
                hub_idx += 1
                visible_hubs += 1

        if text:
            self.section.setText('工作台 · %d 个' % visible_hubs)
            self.quick_box.hide()
            self.result_box.show()
            self.result_head.setText('相关功能 · %d 项' % len(matched))
            for card in self.result_cards.values():
                card.hide()
            for i, key in enumerate(matched):
                card = self._result_card(key)
                card.show()
                self.result_grid.addWidget(card, i // self._cols, i % self._cols)
            for col in range(MAX_HUB_COLS):
                self.result_grid.setColumnStretch(col, 1 if col < self._cols else 0)
            self.result_grid_box.setVisible(bool(matched))
            self.result_empty.setVisible(not matched)
        else:
            if self.only_fav:
                self.section.setText('收藏 · %d 个工作台' % visible_hubs)
            else:
                self.section.setText('工作台 · %d 个' % len(WORKSPACES))
            self.result_box.hide()
            self.quick_box.show()

    def apply_theme(self, mode):
        self.mode = mode
        for card in self.cards.values():
            card.set_theme(mode, card.starred)
        for card in self.result_cards.values():
            card.set_theme(mode)
        self.admin_badge.setObjectName('BadgeOk' if core.is_root() else 'BadgeWarn')
        self.admin_badge.style().unpolish(self.admin_badge)
        self.admin_badge.style().polish(self.admin_badge)


class WorkspacePage(QWidget):
    """二级工作台页：展示本工作台的二级分组与三级功能卡片。"""

    moduleOpen = pyqtSignal(str)

    def __init__(self, ctx, hub_key, parent=None):
        super(WorkspacePage, self).__init__(parent)
        self.ctx = ctx
        self.mode = ctx.mode
        self.hub_key = hub_key
        self.hub = HUB_BY_KEY[hub_key]
        self.cards = {}
        self.group_grids = []
        self._cols = 3
        self.setObjectName('Page')

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        body.setObjectName('Page')
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 18, 22, 20)
        lay.setSpacing(14)

        total = sum(len(g[2]) for g in self.hub['groups'])

        # ---- 工作台头
        self.hero = QFrame()
        self.hero.setObjectName('Hero')
        hl = QHBoxLayout(self.hero)
        hl.setContentsMargins(26, 20, 22, 20)
        hl.setSpacing(14)
        self.icon_box = QLabel()
        self.icon_box.setFixedSize(52, 52)
        self.icon_box.setAlignment(Qt.AlignCenter)
        hl.addWidget(self.icon_box, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.title = QLabel(self.hub['name'])
        self.title.setObjectName('Title')
        col.addWidget(self.title)
        self.desc = QLabel(self.hub['desc'])
        self.desc.setObjectName('SubTitle')
        self.desc.setWordWrap(True)
        col.addWidget(self.desc)
        self.path_lb = QLabel('首页 / %s · %d 个分组 · %d 项功能' % (
            self.hub['name'], len(self.hub['groups']), total))
        self.path_lb.setObjectName('Muted')
        col.addWidget(self.path_lb)
        hl.addLayout(col, 1)
        right = QVBoxLayout()
        right.setSpacing(8)
        self.count_badge = badge('%d 项功能' % total, 'accent')
        right.addWidget(self.count_badge, 0, Qt.AlignRight)
        self.back_btn = QPushButton('返回首页')
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(lambda: self.moduleOpen.emit('home'))
        fit_button(self.back_btn)
        right.addWidget(self.back_btn, 0, Qt.AlignRight)
        hl.addLayout(right)
        lay.addWidget(self.hero)

        # ---- 二级分组 + 三级功能卡片
        for gi, (gname, gdesc, keys) in enumerate(self.hub['groups'], 1):
            head = QHBoxLayout()
            gl = QLabel('%02d  %s' % (gi, gname))
            gl.setObjectName('Section')
            head.addWidget(gl)
            gd = QLabel(gdesc)
            gd.setObjectName('SubTitle')
            gd.setWordWrap(True)
            gd.setMinimumWidth(0)
            head.addWidget(gd, 1)
            gc = QLabel('%d 项' % len(keys))
            gc.setObjectName('SubTitle')
            head.addWidget(gc)
            lay.addLayout(head)

            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(12)
            cards = []
            for key in keys:
                meta = MODULE_META.get(key)
                if not meta:
                    continue
                card = ModuleCard(key, meta['name'], meta['desc'], meta['icon'], self.mode,
                                  tone=meta['color'], show_star=False)
                card.clicked.connect(lambda k=key: self.moduleOpen.emit(k))
                self.cards[key] = card
                cards.append(card)
            for ci, card in enumerate(cards):
                grid.addWidget(card, ci // self._cols, ci % self._cols)
            for col in range(3):
                grid.setColumnStretch(col, 1)
            self.group_grids.append({'grid': grid, 'cards': cards, 'cols': self._cols})
            lay.addLayout(grid)

        lay.addStretch(1)
        self._apply_theme_local(self.mode)
        self._relayout(force=True)

    def _apply_theme_local(self, mode):
        self.icon_box.setStyleSheet(
            'background:%s;border-radius:12px;' % c(mode, self.hub['tone'] + '_soft'))
        self.icon_box.setPixmap(icons.pixmap(self.hub['icon'], c(mode, self.hub['tone']), 26, 1.7))

    def _calc_cols(self, avail):
        return max(1, min(3, int(avail // CARD_MIN_W)))

    def _relayout(self, force=False):
        if not hasattr(self, 'group_grids'):
            return
        avail = max(200, self.width() - 48)
        cols = self._calc_cols(avail)
        if not force and cols == self._cols:
            return
        self._cols = cols
        for group in self.group_grids:
            if not force and group['cols'] == cols:
                continue
            group['cols'] = cols
            for i, card in enumerate(group['cards']):
                group['grid'].addWidget(card, i // cols, i % cols)
            for col in range(3):
                group['grid'].setColumnStretch(col, 1 if col < cols else 0)

    def resizeEvent(self, e):
        super(WorkspacePage, self).resizeEvent(e)
        self._relayout()

    def apply_theme(self, mode):
        self.mode = mode
        self._apply_theme_local(mode)
        for card in self.cards.values():
            card.set_theme(mode)