# -*- coding: utf-8 -*-
"""共享管家：Samba 共享的全生命周期管理界面（对应参考界面图二）。"""

import os

from PyQt5.QtCore import QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QGridLayout, QHBoxLayout, QLabel,
                             QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from .. import core, deepops, samba
from .. import icons
from .dialogs import (HealthDialog, MountDialog, NetworkDialog, SessionsDialog, ShareDialog,
                      UserManagerDialog)
from .modules import TextDialog
from ..theme import c
from .widgets import (ClickableBadge, FlowLayout, LogPanel, PageHeader, StatCard, TableCard,
                      badge, fit_button)


class SharePage(QWidget):
    def __init__(self, ctx, parent=None):
        super(SharePage, self).__init__(parent)
        self.ctx = ctx
        self.mode = ctx.mode
        self.shares = []
        self.show_system = False
        self.setObjectName('Page')
        # 整页放进纵向滚动区：高缩放倍率下逻辑屏幕很矮（如 960x540）时，
        # 标题/统计卡/工具条/表格/日志的总最小高度放不下，滚动查看而不是把卡片文字压扁重叠
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.vscroll = QScrollArea()
        self.vscroll.setWidgetResizable(True)
        self.vscroll.setFrameShape(QScrollArea.NoFrame)
        self.vscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.vscroll)
        body = QWidget()
        body.setObjectName('Page')
        self.vscroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(12)

        # ---- 顶部标题
        self.net_badge = ClickableBadge('网络类型：专用网络', 'warn')
        self.header = PageHeader(
            '共享管家',
            'ShareKeeper  ·  \\\\%s  ·  %s' % (ctx.sys.hostname.upper(), ctx.sys.user),
            self.mode, [self.net_badge])
        root.addWidget(self.header)

        # ---- 统计卡（窄窗口/高缩放下 4 列会挤，自动改为 2 列）
        self.stat_grid = QGridLayout()
        self.stat_grid.setHorizontalSpacing(12)
        self.stat_grid.setVerticalSpacing(12)
        self.card_total = StatCard('folder', 'accent', 'accent_soft', '共享总数', '0', '含系统隐藏共享 0 个', self.mode)
        self.card_active = StatCard('users', 'ok', 'ok_soft', '正在使用', '0', '当前无连接', self.mode)
        self.card_disk = StatCard('monitor', 'purple', 'purple_soft', '磁盘共享', '0', '文件夹共享', self.mode)
        self.card_printer = StatCard('printer', 'accent', 'accent_soft', '打印机共享', '0', '共享出来的打印机', self.mode)
        self._stat_cards = [self.card_total, self.card_active, self.card_disk, self.card_printer]
        self._stat_cols = 0
        self._reflow_stats()
        root.addLayout(self.stat_grid)

        # ---- 工具栏（流式布局：窗口窄时按钮换行，不裁字）
        bar = FlowLayout(hspacing=6, vspacing=8)
        self.btn_new = self._btn('新建共享', primary=True, icon='plus')
        self.btn_edit = self._btn('编辑', icon='pencil')
        self.btn_del = self._btn('删除', danger=True, icon='trash')
        self.btn_open = self._btn('打开', icon='open')
        self.btn_refresh = self._btn('刷新', icon='refresh')
        for b in (self.btn_new, self.btn_edit, self.btn_del, self.btn_open, self.btn_refresh):
            bar.addWidget(b)
        self.btn_users = self._btn('用户管理', icon='users')
        self.btn_mount = self._btn('管理驱动器', icon='plug')
        self.btn_lan = self._btn('局域网共享', icon='network')
        self.btn_printer = self._btn('共享打印机', icon='printer')
        self.btn_session = self._btn('在线会话', icon='monitor')
        for b in (self.btn_users, self.btn_mount, self.btn_lan, self.btn_printer, self.btn_session):
            bar.addWidget(b)
        self.chk_system = QCheckBox('系统共享')
        self.chk_system.toggled.connect(self._toggle_system)
        bar.addWidget(self.chk_system)
        self.btn_batch = self._btn('批量删除', danger=True)
        bar.addWidget(self.btn_batch)
        self.btn_health = self._btn('系统体检', icon='shield')
        bar.addWidget(self.btn_health)
        self.btn_guide = self._btn('联调向导', icon='network')
        bar.addWidget(self.btn_guide)
        root.addLayout(bar)

        # ---- 共享列表
        self.table_card = TableCard(
            self.mode, ['共享名', '本地路径', '共享权限', '类型', '连接', '说明'])
        self.table_card.set_column_widths([160, 240, 160, 80, 70])
        self.table = self.table_card.table
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        self.table.doubleClicked.connect(lambda _: self._open())

        # ---- 日志（与表格用纵向分隔条隔开，默认约 220px，可拖动调整）
        self.log = LogPanel(self.mode)
        self.log.setMinimumHeight(LogPanel.MIN_HEIGHT)
        self.log.setMaximumHeight(LogPanel.MAX_HEIGHT)
        self.body_split = QSplitter(Qt.Vertical)
        self.body_split.setObjectName('LogSplit')
        self.body_split.setChildrenCollapsible(False)
        self.body_split.setHandleWidth(8)
        self.body_split.addWidget(self.table_card)
        self.body_split.addWidget(self.log)
        self.body_split.setStretchFactor(0, 4)
        self.body_split.setStretchFactor(1, 1)
        self.body_split.setSizes([520, LogPanel.DEFAULT_HEIGHT])
        self._log_default_applied = False
        root.addWidget(self.body_split, 1)

        self._wire()
        self.apply_theme(self.mode)
        QTimer.singleShot(60, self.refresh)

    def _reflow_stats(self, force=False):
        """按可用宽度排统计卡：宽屏 4 列，窄屏（逻辑分辨率小/放大倍率高）2 列。"""
        try:
            avail = max(200, self.width() - 44)
            cols = 4 if avail >= 800 else 2
            if not force and cols == self._stat_cols:
                return
            self._stat_cols = cols
            for i, card in enumerate(self._stat_cards):
                self.stat_grid.addWidget(card, i // cols, i % cols)
            for col in range(4):
                self.stat_grid.setColumnStretch(col, 1 if col < cols else 0)
        except RuntimeError:
            pass

    def resizeEvent(self, event):
        super(SharePage, self).resizeEvent(event)
        if hasattr(self, 'stat_grid'):
            self._reflow_stats()

    def showEvent(self, event):
        super(SharePage, self).showEvent(event)
        self._reflow_stats(force=True)
        if not self._log_default_applied:
            self._log_default_applied = True
            QTimer.singleShot(0, self._apply_default_log_height)

    def _apply_default_log_height(self):
        try:
            h = self.body_split.height()
            if h <= 0:
                return
            target = min(LogPanel.DEFAULT_HEIGHT, max(LogPanel.MIN_HEIGHT, h - 200))
            self.body_split.setSizes([max(1, h - target), target])
        except RuntimeError:
            pass

    # -------------------------------------------------- 基础
    def _btn(self, text, primary=False, danger=False, icon=None):
        b = QPushButton(text)
        if primary:
            b.setObjectName('Primary')
        elif danger:
            b.setObjectName('Danger')
        b.setCursor(Qt.PointingHandCursor)
        if icon:
            color = '#FFFFFF' if primary else (c(self.mode, 'danger') if danger else c(self.mode, 'text'))
            b.setIcon(icons.icon(icon, color, 15, 1.7))
            b.setIconSize(QSize(15, 15))
        fit_button(b)
        return b

    def _wire(self):
        self.btn_new.clicked.connect(self._new)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_del.clicked.connect(self._delete)
        self.btn_open.clicked.connect(self._open)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_users.clicked.connect(self._users)
        self.btn_mount.clicked.connect(self._mount)
        self.btn_lan.clicked.connect(self._lan_menu)
        self.btn_printer.clicked.connect(self._printer_menu)
        self.btn_session.clicked.connect(self._sessions)
        self.btn_batch.clicked.connect(self._batch_delete)
        self.btn_health.clicked.connect(self._health)
        self.btn_guide.clicked.connect(self._guide)
        self.net_badge.clicked.connect(self._net_attr)

    def _net_attr(self):
        """点「网络类型」徽标 -> 改网络位置（公用/专用），改完立刻刷新徽标。"""
        dlg = NetworkDialog(self, self.mode)
        dlg.exec_()
        self._refresh_net_badge()
        self.log.append('网络位置已重新读取：%s' % self.ctx.sys.net_type, 'info')

    def _refresh_net_badge(self):
        try:
            self.ctx.sys.net_type = self.ctx.sys._net_type()
        except Exception:
            pass
        zone = (samba.firewall_info().get('mode') or '')
        self.net_badge.setText('网络类型：%s' % self.ctx.sys.net_type)
        self.net_badge.set_kind('ok' if zone == 'private' else 'warn')

    def apply_theme(self, mode):
        self.mode = mode
        for btn, icon_name in ((self.btn_new, 'plus'), (self.btn_edit, 'pencil'), (self.btn_del, 'trash'),
                               (self.btn_open, 'open'), (self.btn_refresh, 'refresh'),
                               (self.btn_users, 'users'), (self.btn_mount, 'plug'),
                               (self.btn_lan, 'network'), (self.btn_printer, 'printer'),
                               (self.btn_session, 'monitor'), (self.btn_health, 'shield'),
                               (self.btn_guide, 'network')):
            primary = btn is self.btn_new
            danger = btn in (self.btn_del,)
            color = '#FFFFFF' if primary else (c(mode, 'danger') if danger else c(mode, 'text'))
            btn.setIcon(icons.icon(icon_name, color, 15, 1.7))
        for card in (self.card_total, self.card_active, self.card_disk, self.card_printer):
            card.set_theme(mode)

    def _need_root(self):
        if core.is_root():
            return True
        r = QMessageBox.question(
            self, '需要管理员权限',
            '修改共享配置需要管理员权限。\n是否以管理员身份重新启动程序？',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes and core.relaunch_as_root():
            from PyQt5.QtWidgets import QApplication
            QApplication.quit()
        return False

    def _selected_share(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        if 0 <= r < len(self.shares):
            return self.shares[r]
        return None

    def _selected_shares(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        out = []
        for idx in sorted(rows, key=lambda i: i.row()):
            if 0 <= idx.row() < len(self.shares):
                out.append(self.shares[idx.row()])
        return out

    def _sync_buttons(self):
        has = self._selected_share() is not None
        for b in (self.btn_edit, self.btn_del, self.btn_open):
            b.setEnabled(has)

    # -------------------------------------------------- 数据刷新
    def refresh(self):
        try:
            all_shares = samba.load_shares(include_system=True)
        except Exception as exc:  # noqa
            self.log.append('读取 Samba 配置失败：%s' % exc, 'err')
            return
        self.system_count = len([s for s in all_shares if s.is_system])
        self.shares = all_shares if self.show_system else [s for s in all_shares if not s.is_system]
        self._fill_table()
        self._update_stats()
        self.log.append('已加载 %d 个共享%s' % (
            len([s for s in self.shares if not s.is_system]),
            '（另有 %d 个系统隐藏共享，勾选「系统共享」可查看）' % self.system_count
            if not self.show_system else '（含系统共享）'), 'info')
        disk = len([s for s in self.shares if not s.is_system and not s.printable])
        self.header.set_meta('ShareKeeper  ·  \\\\%s  ·  %s  ·  %s' % (
            self.ctx.sys.hostname.upper(), self.ctx.sys.user,
            '管理员权限' if core.is_root() else '标准权限'))
        self.net_badge.setText('网络类型：%s' % self.ctx.sys.net_type)
        zone = (samba.firewall_info().get('mode') or '')
        self.net_badge.set_kind('ok' if zone == 'private' else 'warn')
        self.log.append('磁盘共享 %d 个，打印机共享 %d 个' % (disk, samba.samba_printer_count()))

    def _update_stats(self):
        real = [s for s in self.shares if not s.is_system]
        system_n = getattr(self, 'system_count', 0)
        ses = samba.sessions()
        disk = len([s for s in real if not s.printable])
        prn = samba.samba_printer_count() or len([s for s in real if s.printable])
        self.card_total.set_value(len(real), '含系统隐藏共享 %d 个' % system_n)
        self.card_active.set_value(len(ses), '当前无连接' if not ses else '客户端在线使用中')
        self.card_disk.set_value(disk, '文件夹共享')
        self.card_printer.set_value(prn, '共享出来的打印机')

    def _fill_table(self):
        counts = samba.share_session_count()
        self.table.setRowCount(len(self.shares))
        for r, s in enumerate(self.shares):
            row = s.to_row(counts.get(s.name, 0))
            for col, val in enumerate(row):
                item = QTableWidgetItem(str(val))
                if col == 0:
                    f = QFont()
                    f.setBold(not s.is_system)
                    item.setFont(f)
                    if s.is_system:
                        item.setForeground(QColor(c(self.mode, 'text3')))
                if col == 3:
                    item.setForeground(QColor(c(self.mode, 'ok' if s.printable else 'text2')))
                if col == 2:
                    item.setForeground(QColor(c(self.mode, 'text2')))
                if col == 1:
                    item.setForeground(QColor(c(self.mode, 'text2')))
                item.setToolTip(str(val))
                self.table.setItem(r, col, item)
        self.table_card.fit_rows()
        if self.shares:
            self.table_card.hide_empty()
        else:
            self.table_card.show_empty('暂无共享文件夹\n点击左上角「新建共享」开始')
        self._sync_buttons()

    def _toggle_system(self, checked):
        self.show_system = checked
        self.refresh()

    # -------------------------------------------------- 操作
    def _new(self):
        if not self._need_root():
            return
        users = samba.list_samba_users()
        dlg = ShareDialog(self, self.mode, users=users)
        if dlg.exec_() != dlg.Accepted:
            return
        v = dlg.values()
        ok, msg = samba.create_share(v['name'], v['path'], v['comment'], v['read_only'],
                                     v['guest_ok'], v['valid_users'], v['hidden'], v['source'])
        core.audit('新建共享', msg, ok, v['name'])
        self.log.append(msg, 'ok' if ok else 'err')
        if not ok:
            QMessageBox.warning(self, '创建失败', msg)
        self.refresh()

    def _edit(self):
        share = self._selected_share()
        if not share:
            return
        if share.is_system:
            QMessageBox.information(self, '系统共享', '系统内置共享（homes / printers / print$）不在此处编辑。')
            return
        if not self._need_root():
            return
        users = samba.list_samba_users()
        dlg = ShareDialog(self, self.mode, share=share, users=users)
        if dlg.exec_() != dlg.Accepted:
            return
        v = dlg.values()
        ok, msg = samba.update_share(share.name, v['name'], v['path'], v['comment'], v['read_only'],
                                     v['guest_ok'], v['valid_users'], v['hidden'], share.source)
        core.audit('修改共享', msg, ok, v['name'])
        self.log.append(msg, 'ok' if ok else 'err')
        if not ok:
            QMessageBox.warning(self, '保存失败', msg)
        self.refresh()

    def _delete(self):
        share = self._selected_share()
        if not share:
            return
        if not self._need_root():
            return
        r = QMessageBox.question(self, '确认删除',
                                 '删除共享「%s」？\n本地目录不会被删除，仅取消共享。' % share.name,
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        ok, msg = samba.delete_share(share)
        core.audit('删除共享', msg, ok, share.name)
        self.log.append(msg, 'ok' if ok else 'err')
        self.refresh()

    def _batch_delete(self):
        shares = self._selected_shares()
        if not shares:
            QMessageBox.information(self, '批量删除', '请先按住 Ctrl / Shift 选中要删除的共享。')
            return
        if not self._need_root():
            return
        names = '、'.join(s.name for s in shares)
        r = QMessageBox.question(self, '批量删除', '将删除以下 %d 个共享：\n%s\n\n本地目录不受影响，继续？'
                                 % (len(shares), names), QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        ok_n = 0
        for s in shares:
            ok, msg = samba.delete_share(s)
            core.audit('删除共享', msg, ok, s.name)
            self.log.append(msg, 'ok' if ok else 'err')
            ok_n += 1 if ok else 0
        self.log.append('批量删除完成：成功 %d / %d' % (ok_n, len(shares)), 'ok')
        self.refresh()

    def _open(self):
        share = self._selected_share()
        if not share:
            return
        path = share.path
        if not os.path.isdir(path):
            QMessageBox.warning(self, '目录不存在', '本地路径不存在：%s' % path)
            return
        # 关键：以登录用户身份打开，别用 root 直接起 peony（会弹「无法获取系统图标主题」）
        ok, msg = core.open_in_file_manager(path)
        self.log.append(msg, 'ok' if ok else 'warn')

    def _users(self):
        if not self._need_root():
            return
        dlg = UserManagerDialog(self, self.mode)
        dlg.exec_()
        self.refresh()

    def _mount(self):
        dlg = MountDialog(self, self.mode)
        dlg.exec_()
        self.log.append('映射网络共享操作已提交，详见对话框输出', 'info')

    def _sessions(self):
        if not self._need_root():
            self.log.append('在线会话需要管理员权限（smbstatus 限制）', 'warn')
            return
        SessionsDialog(self, self.mode).exec_()

    def _lan_menu(self):
        disc = samba.discovery_state()
        menu = QMenu(self)
        act_state = menu.addAction('当前：smbd %s / nmbd %s / avahi %s' % (
            _cn(disc['smbd']), _cn(disc['nmbd']), _cn(disc['avahi'])))
        act_state.setEnabled(False)
        menu.addSeparator()
        act_on = menu.addAction('开启局域网共享发现')
        act_off = menu.addAction('关闭局域网共享发现')
        act = menu.exec_(self.btn_lan.mapToGlobal(self.btn_lan.rect().bottomLeft()))
        if act == act_on:
            if not self._need_root():
                return
            ok, msg = samba.enable_discovery(True)
            core.audit('开启局域网共享', msg, ok)
            self.log.append(msg, 'ok' if ok else 'err')
        elif act == act_off:
            if not self._need_root():
                return
            ok, msg = samba.enable_discovery(False)
            core.audit('关闭局域网共享', msg, ok)
            self.log.append(msg, 'ok' if ok else 'err')
        self.refresh()

    def _printer_menu(self):
        printers = samba.cups_printers()
        menu = QMenu(self)
        head = menu.addAction('本机 CUPS 打印机：%d 台' % len(printers))
        head.setEnabled(False)
        for p in printers[:8]:
            a = menu.addAction('· %s（%s）' % (p['name'], p['state'][:16]))
            a.setEnabled(False)
        menu.addSeparator()
        on = menu.addAction('通过 Samba 共享这些打印机')
        off = menu.addAction('取消打印机共享')
        act = menu.exec_(self.btn_printer.mapToGlobal(self.btn_printer.rect().bottomLeft()))
        if act in (on, off):
            if not self._need_root():
                return
            ok, msg = samba.enable_printer_sharing(act == on)
            core.audit('共享打印机' if act == on else '取消打印机共享', msg, ok)
            self.log.append(msg, 'ok' if ok else 'err')
            self.refresh()

    def _health(self):
        items = samba.health_check()
        dlg = HealthDialog(self, self.mode, items,
                           on_fix=lambda k, ok, m: self.log.append(m, 'ok' if ok else 'err'))
        dlg.exec_()
        self.refresh()

    def _guide(self):
        """Windows 侧联调向导：只读诊断 + 一页排障报告（存档到 STATE_DIR/reports/）。"""
        try:
            diag = deepops.share_diagnose()
        except Exception as exc:  # noqa
            self.log.append('联调诊断失败：%s' % exc, 'err')
            return
        ok, path, text = deepops.export_share_report()
        self.log.append('联调诊断：异常 %d 项，关注 %d 项' % (diag['problems'], diag['warns']),
                        'ok' if diag['problems'] == 0 else 'warn')
        if path:
            self.log.append('联调报告已存档：%s（可整段复制或把文件发给对方 IT）' % path, 'ok')
        dlg = TextDialog(self, self.mode, 'Windows 访问联调向导（只读诊断）', text,
                         '从上到下是：服务 / 配置语法 / 端口 / 防火墙位置 / Samba 账号 / 逐个共享权限 / 会话，'
                         '报告末尾附 Windows 侧常见报错对症表。')
        dlg.exec_()
        self.log.append('联调向导已关闭：本次只读取状态，未改动任何配置', 'info')


def _cn(state):
    return {'active': '运行中', 'inactive': '未运行', 'failed': '异常'}.get(state, state)
