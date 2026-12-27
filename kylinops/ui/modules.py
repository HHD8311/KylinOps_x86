# -*- coding: utf-8 -*-
"""其余 11 个功能模块 + 4 个运维工具。全部调用银河麒麟系统自带命令实现。"""

import os
import re
import subprocess
import time

from PyQt5.QtCore import QSize, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QTextCursor
from PyQt5.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFormLayout,
                             QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                             QTextBrowser, QVBoxLayout, QWidget)

from .. import core, deepops, driverbuild, extras, kb, maintenance, samba, appstore
from .. import icons
from .dialogs import BaseDialog
from ..theme import c
from .widgets import FlowLayout, LogPanel, PageHeader, TableCard, fit_button


class BaseModule(QWidget):
    key = ''
    title = '模块'
    subtitle = ''
    columns = []
    widths = []

    def __init__(self, ctx, parent=None):
        super(BaseModule, self).__init__(parent)
        self.ctx = ctx
        self.mode = ctx.mode
        self.setObjectName('Page')
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(22, 16, 22, 14)
        self.root.setSpacing(10)

        self.header = PageHeader(self.title, self.subtitle, self.mode, [])
        self.root.addWidget(self.header)

        # 工具条用流式布局：按钮多、窗口窄时自动换行，不会把文字挤出按钮
        self.bar = FlowLayout(hspacing=8, vspacing=8)
        self.root.addLayout(self.bar)

        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 0, 0)
        self.content_lay.setSpacing(8)

        self.table_card = None
        self.table = None
        if self.columns:
            self.table_card = TableCard(self.mode, self.columns)
            if self.widths:
                self.table_card.set_column_widths(self.widths)
            self.table = self.table_card.table
            self.content_lay.addWidget(self.table_card, 1)

        self.log = LogPanel(self.mode)
        self.log.setMinimumHeight(LogPanel.MIN_HEIGHT)
        self.log.setMaximumHeight(LogPanel.MAX_HEIGHT)
        # 主内容与日志区用纵向分隔条：默认日志区约 220px，拖动即可调整，窄屏也不会挤掉表格
        self.body_split = QSplitter(Qt.Vertical)
        self.body_split.setObjectName('LogSplit')
        self.body_split.setChildrenCollapsible(False)
        self.body_split.setHandleWidth(8)
        self.body_split.addWidget(self.content)
        self.body_split.addWidget(self.log)
        self.body_split.setStretchFactor(0, 4)
        self.body_split.setStretchFactor(1, 1)
        self.body_split.setSizes([640, LogPanel.DEFAULT_HEIGHT])
        self._log_default_applied = False
        self.root.addWidget(self.body_split, 1)

        self.build_actions()
        self.build_extra()
        QTimer.singleShot(30, self.refresh)

    def showEvent(self, event):
        super(BaseModule, self).showEvent(event)
        if not self._log_default_applied:
            self._log_default_applied = True
            QTimer.singleShot(0, self._apply_default_log_height)

    def _apply_default_log_height(self):
        """首次显示时把日志区固定到 220px 左右（按可用高度自适应），之后完全由用户拖动决定。"""
        try:
            h = self.body_split.height()
            if h <= 0:
                return
            target = min(LogPanel.DEFAULT_HEIGHT, max(LogPanel.MIN_HEIGHT, h - 200))
            self.body_split.setSizes([max(1, h - target), target])
        except RuntimeError:
            pass

    # -- 供子类使用
    def add_action(self, text, handler, primary=False, danger=False):
        b = QPushButton(text)
        if primary:
            b.setObjectName('Primary')
        if danger:
            b.setObjectName('Danger')
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(handler)
        fit_button(b)
        self.bar.addWidget(b)
        return b

    def add_stretch(self):
        self.bar.addStretch(1)

    def build_actions(self):
        pass

    def build_extra(self):
        pass

    def refresh(self):
        pass

    def logi(self, msg, level='info'):
        self.log.append(msg, level)

    def set_rows(self, rows, empty='暂无数据'):
        if not self.table:
            return
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for col, val in enumerate(row):
                from PyQt5.QtWidgets import QTableWidgetItem
                item = QTableWidgetItem(str(val))
                item.setForeground(QColor(c(self.mode, 'text2')) if col > 0 else QColor(c(self.mode, 'text')))
                item.setToolTip(str(val))
                self.table.setItem(r, col, item)
        self.table_card.fit_rows()
        if rows:
            self.table_card.hide_empty()
        else:
            self.table_card.show_empty(empty)

    def run(self, cmd, label='', root=False, timeout=180):
        """执行命令并把输出写进日志。"""
        if root and not core.is_root():
            self.logi('%s：需要管理员权限' % (label or cmd), 'warn')
            return 1, ''
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            rc, out = core.sh(cmd, timeout=timeout)
        finally:
            QApplication.restoreOverrideCursor()
        if label:
            self.logi('%s → %s' % (label, '成功' if rc == 0 else '失败(rc=%d)' % rc), 'ok' if rc == 0 else 'err')
        head = '\n'.join(out.strip().splitlines()[:12])
        if head:
            self.logi(head, 'info')
        return rc, out

    def ask(self, text, title='请确认'):
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def run_bg(self, name, cmd, label='', root=False, timeout=600, done=None):
        """把耗时的命令交给「任务中心」后台执行，结束后回到主线程写日志并回调 done。"""
        if root and not core.is_root():
            self.logi('%s：需要管理员权限' % (label or cmd), 'warn')
            return None
        task = self.ctx.tasks.submit(name, lambda: core.sh(cmd, timeout=timeout))
        self.logi('已提交后台任务「%s」，进度与历史见「任务中心」' % name, 'info')

        def poll():
            if task.state in ('queued', 'running'):
                QTimer.singleShot(400, poll)
                return
            rc, out = task.result if task.result else (1, task.error or '')
            self.logi('%s → %s' % (label or name, '成功' if rc == 0 else '失败(rc=%d)' % rc),
                      'ok' if rc == 0 else 'err')
            head = '\n'.join((out or '').strip().splitlines()[:12])
            if head:
                self.logi(head, 'info')
            if done:
                done(rc, out)

        QTimer.singleShot(400, poll)
        return task


# ---------------------------------------------------------------- 智能问答
class ChatModule(BaseModule):
    key = 'chat'
    title = '智能问答'
    subtitle = '离线运维知识库 · 内置银河麒麟常用排查路径，可直接执行安全命令'

    def build_actions(self):
        self.search = QLineEdit()
        self.search.setObjectName('Plain')
        self.search.setPlaceholderText('输入关键词提问，例如：共享 访问不了 / 磁盘 满了 / dns')
        self.search.setMinimumWidth(240)
        self.search.textChanged.connect(self._filter)
        self.bar.addWidget(self.search)
        self.add_stretch()
        self.add_action('教它一条', self._teach, primary=False)
        self.add_action('删除自定义', self._del_custom)
        self.add_action('随机一条', self._random)

    def build_extra(self):
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        left.setMinimumWidth(230)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 8, 0)
        self.qlist = QListWidget()
        self.qlist.setTextElideMode(Qt.ElideRight)
        self.qlist.setWordWrap(False)
        self.qlist.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.qlist.setStyleSheet('QListWidget{background:%s;border:1px solid %s;border-radius:8px;}'
                                 'QListWidget::item{padding:9px 10px;border-bottom:1px solid %s;}'
                                 'QListWidget::item:selected{background:%s;color:%s;}'
                                 % (c(self.mode, 'panel'), c(self.mode, 'border'), c(self.mode, 'border'),
                                    c(self.mode, 'select'), c(self.mode, 'text')))
        self.qlist.currentRowChanged.connect(self._show)
        lv.addWidget(self.qlist)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 0, 0, 0)
        rv.setSpacing(8)
        self.answer = QTextBrowser()
        self.answer.setMinimumHeight(80)
        self.answer.setStyleSheet('QTextBrowser{background:%s;border:1px solid %s;border-radius:8px;padding:10px;}'
                                  % (c(self.mode, 'panel'), c(self.mode, 'border')))
        rv.addWidget(self.answer, 1)
        self.cmd_box = QWidget()
        self.cmd_box.setStyleSheet('background:transparent;')
        self.cmd_lay = QVBoxLayout(self.cmd_box)
        self.cmd_lay.setContentsMargins(0, 0, 0, 0)
        self.cmd_lay.setSpacing(6)
        # 排查命令放进限高滚动区：命令多或窗口矮时不会把整页最小高度撑出屏幕
        self.cmd_scroll = QScrollArea()
        self.cmd_scroll.setWidgetResizable(True)
        self.cmd_scroll.setFrameShape(QScrollArea.NoFrame)
        self.cmd_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.cmd_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.cmd_scroll.setMaximumHeight(140)
        self.cmd_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.cmd_scroll.setStyleSheet('QScrollArea{background:transparent;border:none;}')
        self.cmd_scroll.setWidget(self.cmd_box)
        self.cmd_scroll.hide()
        rv.addWidget(self.cmd_scroll)
        split.addWidget(right)
        split.setSizes([320, 640])
        self.content_lay.addWidget(split, 1)
        self._entries = []
        self._reload()
        if self._entries:
            self.qlist.setCurrentRow(0)

    def _all_entries(self):
        """自定义条目（“教它”学到的）排在前面，然后内置知识库。"""
        return extras.load_custom_kb() + list(kb.KB)

    def _reload(self, keep_row=False):
        row = self.qlist.currentRow() if keep_row else 0
        self._entries = self._all_entries()
        self.qlist.blockSignals(True)
        self.qlist.clear()
        for item in self._entries:
            it = QListWidgetItem(('★ ' if item.get('custom') else '') + item['q'])
            it.setToolTip(item['q'])
            self.qlist.addItem(it)
        self.qlist.blockSignals(False)
        if self._entries:
            self.qlist.setCurrentRow(min(max(row, 0), len(self._entries) - 1))
        self._show(self.qlist.currentRow())

    def _teach(self):
        dlg = TeachDialog(self, self.mode)
        if dlg.exec_() != QDialog.Accepted:
            return
        q, a, tags, cmd = dlg.values()
        if not q or not a:
            self.logi('问题和答案都不能为空', 'warn')
            return
        entry = extras.add_custom_kb(q, a, tags, cmd)
        if not entry:
            self.logi('保存失败', 'err')
            return
        core.audit('教智能问答一条知识', q[:40])
        self.logi('已记住：「%s」（保存在本地知识库，下次搜索/随机即可命中）' % q, 'ok')
        self._reload()
        self.qlist.setCurrentRow(0)

    def _del_custom(self):
        row = self.qlist.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        entry = self._entries[row]
        if not entry.get('custom'):
            self.logi('内置知识条目不能删除，只能删除自己「教它」的条目', 'warn')
            return
        if not self.ask('删除自定义条目「%s」？' % entry['q']):
            return
        extras.remove_custom_kb(entry.get('id'))
        core.audit('删除自定义知识', entry['q'][:40])
        self.logi('已删除自定义条目', 'ok')
        self._reload()

    def _fill_list(self, entries=None):
        entries = entries if entries is not None else self._entries
        self.qlist.blockSignals(True)
        self.qlist.clear()
        for item in entries:
            it = QListWidgetItem(('★ ' if item.get('custom') else '') + item['q'])
            it.setToolTip(item['q'])
            self.qlist.addItem(it)
        self.qlist.blockSignals(False)
        if entries:
            self.qlist.setCurrentRow(0)

    def _filter(self, text):
        text = text.strip().lower()
        if not text:
            self._entries = self._all_entries()
        else:
            words = [w for w in re.split(r'[\s,，]+', text) if w]
            self._entries = [e for e in self._all_entries()
                             if any(w in (e['q'] + e['a'] + e.get('tags', '')).lower() for w in words)]
        self._fill_list()
        if self._entries:
            self._show(0)
        else:
            self.answer.setHtml('<p style="color:%s">没有匹配的条目，换个关键词试试（支持「共享 权限」「磁盘 清理」这种组合词）。</p>'
                                % c(self.mode, 'text2'))

    def _random(self):
        import random
        if self.qlist.count():
            self.qlist.setCurrentRow(random.randrange(self.qlist.count()))

    def _show(self, row):
        if row < 0 or row >= len(self._entries):
            return
        entry = self._entries[row]
        html = ('<div style="font-size:15px;font-weight:600;margin-bottom:8px;">%s</div>'
                '<div style="line-height:1.75;color:%s;">%s</div>') % (
            entry['q'], c(self.mode, 'text2'), entry['a'].replace('\n', '<br>'))
        self.answer.setHtml(html)
        while self.cmd_lay.count():
            item = self.cmd_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if entry.get('cmds'):
            lbl = QLabel('可直接执行的排查命令')
            lbl.setObjectName('SubTitle')
            self.cmd_lay.addWidget(lbl)
            for label, cmd, root in entry['cmds']:
                row_w = QWidget()
                h = QHBoxLayout(row_w)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(8)
                b = QPushButton(label)
                b.setCursor(Qt.PointingHandCursor)
                fit_button(b)
                b.clicked.connect(lambda _=False, c_=cmd, l_=label, r_=root: self.run(c_, l_, r_))
                h.addWidget(b)
                code = QLabel(cmd)
                code.setWordWrap(True)
                code.setTextInteractionFlags(Qt.TextSelectableByMouse)
                code.setStyleSheet('color:%s;font-family:monospace;font-size:11px;' % c(self.mode, 'text3'))
                h.addWidget(code, 1)
                self.cmd_lay.addWidget(row_w)
            self.cmd_scroll.show()
        else:
            self.cmd_scroll.hide()


# ---------------------------------------------------------------- 扫描搭档
class ScanModule(BaseModule):
    key = 'scan'
    title = '扫描搭档'
    subtitle = '局域网设备扫描（nmap ARP 扫描）→ 自动识别主机名 → 设备注册 → 一键写入 /etc/hosts'
    columns = ['IP 地址', 'MAC 地址', '主机名', '发现方式', '备注']
    widths = [160, 190, 220, 130]

    def build_actions(self):
        self.add_action('扫描局域网', self._scan, primary=True)
        self.add_action('解析主机名', self._resolve)
        self.add_action('设备注册', self._register)
        self.add_action('一键配置（写 hosts）', self._apply)
        self.add_stretch()
        self.add_action('导出 CSV', self._export)
        self.add_action('刷新邻居表', self.refresh)

    def build_extra(self):
        self._resolve_task = None
        self._resolve_seq = 0

    def refresh(self):
        rows = []
        rc, out = core.sh('ip neigh show 2>/dev/null')
        if rc == 0:
            for line in out.splitlines():
                parts = line.split()
                if not parts:
                    continue
                ip = parts[0]
                mac = ''
                if 'lladdr' in parts:
                    mac = parts[parts.index('lladdr') + 1]
                state = parts[-1]
                if ip.startswith('fe80') or mac in ('', '00:00:00:00:00:00'):
                    continue
                rows.append([ip, mac.upper(), '', 'ARP 邻居', state])
        self.set_rows(rows, '邻居表为空，点「扫描局域网」开始探测')
        self.logi('已读取邻居表，%d 条记录' % len(rows))
        self._mark_registered()
        self._auto_resolve()

    def _mark_registered(self):
        """把已登记设备的名字/备注填进表格。"""
        if not self.table:
            return
        from PyQt5.QtWidgets import QTableWidgetItem
        reg = extras.load_devices()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if not it:
                continue
            d = reg.get(it.text())
            if d:
                self.table.setItem(r, 4, QTableWidgetItem('已注册：%s%s' % (
                    d.get('name', ''), (' · ' + d['note']) if d.get('note') else '')))

    def _row_ip(self):
        if not self.table:
            return ''
        items = self.table.selectionModel().selectedRows()
        if not items:
            return ''
        it = self.table.item(items[0].row(), 0)
        return it.text() if it else ''

    def _register(self):
        from PyQt5.QtWidgets import QInputDialog
        ip = self._row_ip()
        if not ip:
            self.logi('请先在表格里选中一台设备', 'warn')
            return
        reg = extras.load_devices()
        old = reg.get(ip, {})
        name, ok = QInputDialog.getText(self, '设备注册', '给 %s 起个名字（主机名）：' % ip,
                                        text=old.get('name', ''))
        if not ok or not name.strip():
            return
        note, ok2 = QInputDialog.getText(self, '设备注册', '备注（位置/用途/负责人，可留空）：',
                                         text=old.get('note', ''))
        extras.register_device(ip, name, note if ok2 else '')
        core.audit('注册局域网设备', '%s → %s' % (ip, name.strip()))
        self.logi('已登记设备：%s = %s（已保存到 %s/devices.json）' % (ip, name.strip(), core.STATE_DIR), 'ok')
        self._mark_registered()

    def _apply(self):
        from PyQt5.QtWidgets import QInputDialog
        ip = self._row_ip()
        if not ip:
            self.logi('请先在表格里选中一台设备', 'warn')
            return
        reg = extras.load_devices().get(ip, {})
        name = reg.get('name', '')
        if not name:
            name, ok = QInputDialog.getText(self, '一键配置', '请输入 %s 的主机名（将写入 /etc/hosts）：' % ip)
            if not ok or not name.strip():
                return
            name = name.strip()
            extras.register_device(ip, name, reg.get('note', ''))
        ok, msg = extras.apply_device_hosts(ip, name)
        core.audit('一键配置设备 hosts', '%s → %s' % (ip, name), ok)
        self.logi(msg, 'ok' if ok else 'err')
        self._mark_registered()

    def _scan(self):
        if not core.has('nmap'):
            self.logi('未安装 nmap，改用 ping 广播 + ARP 表方式扫描（安装 nmap 可获得更准确结果：sudo apt install nmap）', 'warn')
            base = self._subnet()
            core.sh('for i in $(seq 1 254); do (ping -c1 -W1 %s.$i >/dev/null 2>&1 &); done; sleep 3' % base, 20)
            self.refresh()
            return
        rc, out = self.run('nmap -sn -n %s/24 2>/dev/null' % self._subnet(), 'nmap 存活扫描', True, 180)
        if rc == 0:
            self.refresh()

    @staticmethod
    def _subnet():
        rc, out = core.sh("ip -4 -o addr show scope global | awk '{print $4}' | head -1")
        if '/' in out:
            return out.strip().split('/')[0].rsplit('.', 1)[0]
        return '192.168.1'

    def _resolve(self):
        if not self.table:
            return
        ips = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.text().strip():
                ips.append(it.text().strip())
        if not ips:
            self.logi('请先点「扫描局域网」或「刷新邻居表」获取设备', 'warn')
            return
        self._start_hostname_resolve(ips, manual=True)

    def _auto_resolve(self):
        """读取邻居表 / 扫描结束后自动在后台识别主机名，不阻塞界面。"""
        if not self.table or self.table.rowCount() == 0:
            return
        ips = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.text().strip():
                ips.append(it.text().strip())
        if ips:
            self._start_hostname_resolve(ips, manual=False)

    def _start_hostname_resolve(self, ips, manual=False):
        self._resolve_seq += 1
        seq = self._resolve_seq
        self.logi('正在识别 %d 台设备的主机名（后台执行）…' % len(ips) if manual
                  else '正在自动识别 %d 台设备的主机名…' % len(ips), 'info')
        task_name = '解析主机名' if manual else '自动识别主机名'
        self._resolve_task = self.ctx.tasks.submit(task_name, lambda: extras.resolve_hostnames(ips))

        def poll():
            task = self._resolve_task
            if task is None or seq != self._resolve_seq:
                return
            if task.state in ('queued', 'running'):
                QTimer.singleShot(200, poll)
                return
            if task.state == 'failed':
                self.logi('主机名解析失败：%s' % (task.error or '未知错误'), 'err')
                return
            names = task.result if isinstance(task.result, dict) else {}
            from PyQt5.QtWidgets import QTableWidgetItem
            identified = 0
            total = 0
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                if not it or not it.text().strip():
                    continue
                ip = it.text().strip()
                total += 1
                name = (names.get(ip) or '').strip()
                cur = self.table.item(r, 2)
                cur_text = cur.text() if cur else ''
                if name:
                    identified += 1
                    if manual or cur_text in ('', '—'):
                        self.table.setItem(r, 2, QTableWidgetItem(name))
                elif manual or cur_text == '':
                    self.table.setItem(r, 2, QTableWidgetItem('—'))
            if identified:
                self.logi('%s：已识别 %d / %d 台主机名' % (
                    '主机名解析完成' if manual else '主机名已自动识别', identified, total), 'ok')
            elif manual:
                self.logi('主机名解析完成：%d 台设备均未响应（mDNS/NetBIOS/DNS），可点「设备注册」手动命名' %
                          total, 'warn')
            else:
                self.logi('主机名自动识别：%d 台设备未响应（mDNS/NetBIOS/DNS），可点「解析主机名」重试或「设备注册」手动命名' %
                          total, 'warn')

        QTimer.singleShot(200, poll)

    def _export(self):
        if not self.table:
            return
        path, _ = QFileDialog.getSaveFileName(self, '导出为 CSV', os.path.expanduser('~/局域网设备.csv'),
                                              'CSV (*.csv)')
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8-sig') as fp:
                fp.write(','.join(self.columns) + '\n')
                for r in range(self.table.rowCount()):
                    vals = []
                    for col in range(self.table.columnCount()):
                        it = self.table.item(r, col)
                        vals.append('"%s"' % (it.text() if it else ''))
                    fp.write(','.join(vals) + '\n')
            self.logi('已导出：%s' % path, 'ok')
            core.audit('导出扫描结果', path)
        except Exception as exc:  # noqa
            self.logi('导出失败：%s' % exc, 'err')


# ---------------------------------------------------------------- 打印雷达
class PrinterInstallDialog(BaseDialog):
    """装驱动前选择推荐安装方式：优先 IPP Everywhere，其次厂商 PPD，最后才是通用 PPD。"""

    def __init__(self, parent, mode, info, probe):
        super(PrinterInstallDialog, self).__init__(parent, '安装驱动并添加打印机', mode, 680, 520)
        self.info = info or {}
        self.probe = probe or {}
        self.rec = extras.recommend_printer_method(self.probe)
        self.ppd_path = ''

        caps = []
        if self.probe.get('ok'):
            if self.probe.get('duplex'):
                caps.append('自动双面')
            if self.probe.get('color'):
                caps.append('彩色')
            if self.probe.get('driverless'):
                caps.append('IPP Everywhere 无驱')
            else:
                caps.append('无驱未验证')
        else:
            caps.append('未读取到 IPP 属性')
        model = self.probe.get('model') or self.info.get('model') or '未识别'
        ip = self.info.get('ip') or '未识别'
        summary = QLabel(
            '队列名：%s\n设备 IP：%s\n设备地址：%s\n检测型号：%s\n设备能力：%s' % (
                self.info.get('name', ''), ip, self.info.get('uri', ''), model, ' / '.join(caps)))
        summary.setObjectName('SubTitle')
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.root.addWidget(summary)

        rec = QLabel('推荐安装方式：%s\n%s' % (self.rec.get('label', ''), self.rec.get('reason', '')))
        rec.setWordWrap(True)
        rec.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.root.addWidget(rec)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        default_queue = re.sub(r'\s+', '-', (self.info.get('name') or 'printer').strip()) or 'printer'
        self.queue_edit = QLineEdit(default_queue)
        form.addRow('队列名', self.queue_edit)

        self.method = QComboBox()
        if self.rec.get('method') == 'everywhere':
            opts = [
                ('everywhere', '★ 推荐：IPP Everywhere 驱动无关（自动保留双面/彩色）'),
                ('ppd', '厂商 PPD 驱动（功能最全，需选择 .ppd 文件）'),
                ('generic', '通用 PPD 兜底（不推荐：可能无法打印或无真实双面）'),
            ]
        else:
            opts = [
                ('ppd', '★ 推荐：%s（功能最全，需选择 .ppd 文件）' % self.rec.get('label', '厂商 PPD 驱动')),
                ('everywhere', 'IPP Everywhere（未验证无驱支持，可能安装失败）'),
                ('generic', '通用 PPD 兜底（不推荐：可能无法打印或丢失双面）'),
            ]
        for code, label in opts:
            self.method.addItem(label, code)
        self.method.currentIndexChanged.connect(self._update_hint)
        form.addRow('安装方式', self.method)

        self.ppd_row = QWidget()
        ppd_lay = QHBoxLayout(self.ppd_row)
        ppd_lay.setContentsMargins(0, 0, 0, 0)
        ppd_lay.setSpacing(8)
        self.ppd_edit = QLineEdit()
        self.ppd_edit.setReadOnly(True)
        self.ppd_edit.setPlaceholderText('请选择与设备型号匹配的厂商 .ppd 文件')
        pick = QPushButton('选择 PPD…')
        pick.clicked.connect(self._pick_ppd)
        ppd_lay.addWidget(self.ppd_edit, 1)
        ppd_lay.addWidget(pick)
        self.ppd_label = QLabel('PPD 文件')
        form.addRow(self.ppd_label, self.ppd_row)
        self.root.addLayout(form)

        self.hint = QLabel('')
        self.hint.setObjectName('SubTitle')
        self.hint.setWordWrap(True)
        self.root.addWidget(self.hint)
        tip = QLabel('提示：安装完成后，双击打印雷达里的设备行可打开设备网页；双面打印可在打印对话框的「双面」选项中选择。')
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)
        self.root.addStretch(1)

        self.add_buttons('安装并添加')
        self.ok_btn.clicked.connect(self._on_ok)
        self._update_hint()

    def _update_hint(self):
        code = self.method.currentData()
        is_ppd = code == 'ppd'
        self.ppd_label.setVisible(is_ppd)
        self.ppd_row.setVisible(is_ppd)
        hints = {
            'everywhere': ('系统执行 lpadmin -m everywhere：安装时从设备读取真实能力生成 PPD，'
                           '自动启用双面、彩色、纸盒等选项；要求设备支持 IPP Everywhere。'),
            'ppd': ('使用厂商 .ppd 通过 lpadmin -P 建队列，功能最全；是否支持双面取决于该 PPD。'
                    '请选择文件名/型号与设备匹配的 PPD（型号：%s），不要选成同系列单面机型。'
                    % (self.probe.get('model') or self.info.get('model') or '未识别')),
            'generic': ('⚠ 通用 PPD（drv:///sample.drv/generic.ppd）不含具体机型参数：'
                        '可能只能单面，甚至无法打印。仅在没有 IPP Everywhere 和厂商 PPD 时临时使用。'),
        }
        self.hint.setText(hints.get(code, ''))

    def _pick_ppd(self):
        start = '/usr/share/cups/model' if os.path.isdir('/usr/share/cups/model') else os.path.expanduser('~')
        path, _ = QFileDialog.getOpenFileName(self, '选择厂商 PPD 驱动文件', start,
                                              'PPD 驱动 (*.ppd);;所有文件 (*)')
        if not path:
            return
        if not path.lower().endswith('.ppd'):
            QMessageBox.warning(self, '驱动文件不对', '请选择 .ppd 文件（通常由打印机厂商 Linux 驱动包解压得到）。')
            return
        self.ppd_path = path
        self.ppd_edit.setText(path)

    def _on_ok(self):
        if not self.queue_edit.text().strip():
            QMessageBox.warning(self, '队列名为空', '请填写本机 CUPS 队列名（例如 bizhub_C286i）。')
            return
        if self.method.currentData() == 'ppd' and not (self.ppd_path and os.path.isfile(self.ppd_path)):
            QMessageBox.warning(
                self, '缺少厂商 PPD',
                '请先点「选择 PPD…」选中与设备型号匹配的 .ppd 文件。\n'
                '可从打印机厂商官网下载 Linux 驱动包，或把驱动包里的 .ppd 先用「注册 PPD 驱动」导入。')
            return
        self.accept()

    def values(self):
        return (self.queue_edit.text().strip(), self.method.currentData(), self.ppd_path)


class PrinterModule(BaseModule):
    key = 'printer'
    title = '打印雷达'
    subtitle = ('本地 CUPS 队列 + 局域网网络打印机发现（mDNS / IPP）→ IP 显示与设备网页（双击行）→ '
                '型号/双面能力探测 → 推荐安装方式（IPP Everywhere / 厂商 PPD）')
    columns = ['打印机', 'IP', '状态', '位置 / 型号', 'SMB 共享', '备注']
    widths = [225, 125, 165, 210, 80]

    def build_actions(self):
        self.add_action('刷新', self.refresh, primary=True)
        self.add_action('发现网络打印机', self._discover)
        self.add_action('添加选中（装驱动）', self._add)
        self.add_action('设为默认', self._default)
        self.add_action('启用', lambda: self._set_state(True))
        self.add_action('停用', lambda: self._set_state(False))
        self.add_action('共享到 SMB', self._share)
        self.add_action('环境体检', self._health)
        self.add_action('清空卡住队列', self._clear_jobs)
        self.add_action('注册 PPD 驱动', self._register_ppd)
        self.add_action('IPP 直连添加', self._ipp_add)
        self.add_stretch()
        self.add_action('打开 CUPS 管理页', self._cups)

    def build_extra(self):
        self._found = []       # 最近一次「发现网络打印机」的结果
        self._pending = {}     # 表格里“待添加”的行 → 发现结果
        self._row_meta = {}    # 表格行 → 设备地址/网页信息（双击打开设备网页）
        if self.table:
            self.table.cellDoubleClicked.connect(self._open_web)

    def refresh(self):
        rows = []
        rc, out = core.sh('lpstat -p -l 2>/dev/null')
        printers = samba.cups_printers()
        shared_all = samba.printer_shared_in_samba('printers')
        dev_uris = extras.printer_device_uris()
        queued = set()
        self._row_meta = {}
        for p in printers:
            queued.add(p['name'])
            loc = ''
            detail = ''
            if rc == 0:
                block = out.split('printer %s ' % p['name'])
                if len(block) > 1:
                    for line in block[1].splitlines()[:8]:
                        s = line.strip()
                        if s.startswith('Location:'):
                            loc = s.split(':', 1)[1].strip()
                        elif s.startswith('Description:'):
                            detail = s.split(':', 1)[1].strip()
            uri = dev_uris.get(p['name'], '')
            ep = extras.printer_endpoint(uri, resolve=True)
            ip_show = ep.get('display') or '—'
            rows.append([p['name'], ip_show, p['state'], loc or '—', '已共享' if shared_all else '未共享',
                         detail or '本地 CUPS 队列'])
            self._row_meta[p['name']] = {
                'uri': uri, 'ip': ep.get('ip', ''), 'host': ep.get('host', ''),
                'web': ep.get('web', ''), 'local': bool(ep.get('local')), 'pending': False}
        self._pending = {}
        for d in self._found:
            if d['name'] in queued:
                continue
            self._pending[d['name']] = d
            ep = extras.printer_endpoint(d.get('uri', ''), resolve=False)
            ip_raw = d.get('ip') or ep.get('ip') or ''
            host = d.get('host') or ep.get('host') or ''
            ip_show = ip_raw or ep.get('display') or host or '—'
            model = d.get('model') or '未识别'
            rows.append([d['name'], ip_show, '待添加（未装驱动）', model,
                         '—', '%s · %s' % (d['uri'], d.get('source', ''))])
            web = extras.printer_web_url(ip_raw or host or ip_show, resolve=False)
            self._row_meta[d['name']] = {
                'uri': d.get('uri', ''), 'ip': ip_raw if ip_raw != host else '', 'host': host,
                'web': web, 'local': bool(ep.get('local')), 'pending': True}
        self.set_rows(rows, '本机还没有添加打印机\n点「发现网络打印机」搜索局域网，或到 http://localhost:631 手动添加')
        self.logi('CUPS 队列 %d 台，发现待添加 %d 台，Samba 打印共享：%s' % (
            len(printers), len(self._pending), '开启' if shared_all else '关闭'))

    def _discover(self):
        self.logi('正在通过 mDNS（avahi-browse）与 ippfind 搜索局域网打印机…', 'info')
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = extras.discover_printers()
            self._found = extras.probe_printers(found) if found else []
        finally:
            QApplication.restoreOverrideCursor()
        if not self._found:
            self.logi('未发现局域网网络打印机（需要打印机支持 IPP/AirPrint，且与本机在同一网段）', 'warn')
        else:
            for d in self._found:
                cap = d.get('capabilities') or {}
                extra = ''
                if cap.get('ok'):
                    cs = []
                    if cap.get('duplex'):
                        cs.append('双面')
                    if cap.get('color'):
                        cs.append('彩色')
                    if cap.get('driverless'):
                        cs.append('无驱可用')
                    extra = '能力：%s  ' % ('/'.join(cs) if cs else '基础打印')
                elif cap.get('error'):
                    extra = '探测：%s  ' % cap.get('error')
                self.logi('发现：%s  IP：%s  型号：%s  %s来源：%s' % (
                    d['name'], d.get('ip') or '未识别', d.get('model', ''), extra, d.get('source', '')), 'ok')
        self.refresh()

    def _add(self):
        name = self._selected()
        if not name:
            self.logi('请先选中一台“待添加”的打印机', 'warn')
            return
        d = self._pending.get(name)
        if not d:
            self.logi('「%s」已经是 CUPS 队列，无需重复添加' % name, 'warn')
            return
        probe = d.get('capabilities') or {}
        if not probe.get('ok'):
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                probe = extras.probe_printer(d.get('uri', ''))
            finally:
                QApplication.restoreOverrideCursor()
            d['capabilities'] = probe
            if probe.get('ok') and probe.get('model'):
                d['model'] = probe['model']
        dlg = PrinterInstallDialog(self, self.mode, d, probe)
        if dlg.exec_() != QDialog.Accepted:
            return
        queue, method, ppd = dlg.values()
        if method == 'everywhere':
            model_spec = 'everywhere'
        elif method == 'ppd':
            model_spec = ppd
        else:
            model_spec = 'drv:///sample.drv/generic.ppd'
        # fallback=False：推荐方式和用户选择什么就装什么，失败时明确报错，不再静默回退通用 PPD
        ok, msg = extras.add_network_printer(queue, d['uri'], model_spec, fallback=False)
        core.audit('添加网络打印机', '%s %s (%s)' % (queue, d['uri'], method), ok)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            safe = re.sub(r'\s+', '-', queue.strip()) or 'printer'
            opts = extras.printer_queue_supports(safe)
            if probe.get('duplex'):
                if opts.get('duplex'):
                    self.logi('双面打印复查：队列已带双面选项（打印时在「双面」里选择长边/短边）', 'ok')
                elif method == 'everywhere':
                    self.logi('注意：设备支持双面，但新队列未发现双面选项；可重启 CUPS 后复查，或改用厂商 PPD', 'warn')
                else:
                    self.logi('注意：当前所选驱动未提供双面选项；需要双面请改用匹配的厂商双面 PPD 或 IPP Everywhere', 'warn')
            elif probe.get('ok') and not probe.get('duplex'):
                self.logi('设备未上报双面能力（sides-supported），打印时可能只有单面选项', 'info')
            if method == 'generic':
                self.logi('提示：当前是通用 PPD 兜底，可能缺少双面/彩色等机型功能；建议尽快改用 IPP Everywhere 或厂商 PPD', 'warn')
            elif method == 'ppd':
                self.logi('提示：使用厂商 PPD 安装；若打印异常或缺少双面，请核对 PPD 是否与设备具体型号一致', 'info')
            self._found = [x for x in self._found if x['name'] != name]
        elif method == 'everywhere':
            self.logi('建议：改用「厂商 PPD 驱动」重试，或确认打印机在线并开启 IPP/AirPrint；不要直接用通用 PPD（可能丢失双面功能）', 'info')
        self.refresh()

    def _open_web(self, row, col=0):
        """双击行打开设备网页：优先用发现的设备 IP，其次解析主机名；本机/USB 打印机提示无网页。"""
        if not self.table:
            return
        item = self.table.item(row, 0)
        if not item:
            return
        name = item.text()
        meta = self._row_meta.get(name, {})
        if meta.get('local'):
            self.logi('「%s」是本机/USB 打印机，没有设备网页可打开' % name, 'warn')
            return
        host = meta.get('host') or ''
        ip = meta.get('ip') or ''
        if not ip and host:
            ip = extras.resolve_host_address(host)
            if ip:
                meta['ip'] = ip
        url = meta.get('web') or ''
        if url and host and ip and host in url and ip not in url:
            shown = '[%s]' % ip if ':' in ip else ip
            url = url.replace(host, shown, 1)
        if not url:
            url = extras.printer_web_url(ip or host or meta.get('uri', ''), resolve=False)
        if not url:
            self.logi('「%s」没有可用的网络地址，无法打开设备网页' % name, 'warn')
            return
        core.run_as_user('xdg-open %s >/dev/null 2>&1 &' % samba._q(url))
        core.audit('打开打印机设备网页', '%s %s' % (name, url), True)
        self.logi('已打开设备网页：%s（双击设备行可再次打开）' % url, 'info')

    def _selected(self):
        if not self.table:
            return ''
        items = self.table.selectionModel().selectedRows()
        if not items:
            return ''
        return self.table.item(items[0].row(), 0).text()

    def _default(self):
        name = self._selected()
        if not name:
            return
        self.run('lpadmin -d %s' % samba._q(name), '设置默认打印机 %s' % name, True)

    def _set_state(self, enable):
        name = self._selected()
        if not name:
            return
        cmd = 'cupsenable %s' if enable else 'cupsdisable %s'
        self.run(cmd % samba._q(name), '%s %s' % ('启用' if enable else '停用', name), True)
        self.refresh()

    def _share(self):
        ok, msg = samba.enable_printer_sharing(True)
        core.audit('共享打印机', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _cups(self):
        core.run_as_user('xdg-open http://localhost:631 >/dev/null 2>&1 &')
        self.logi('已在浏览器打开 CUPS 管理页（需输入系统账号密码）')

    def _health(self):
        """打印环境体检：CUPS / lpstat / foomatic / PPD 目录 / 卡住队列 / 近期错误；弹出完整详情。"""
        checks = maintenance.printer_health()
        bad = 0
        detail_lines = []
        for i, c in enumerate(checks, 1):
            if c['ok']:
                self.logi('✔ %s：%s' % (c['name'], c['detail']), 'ok')
                detail_lines.append('%d. 【正常】%s' % (i, c['name']))
                detail_lines.append('   详情：%s' % c['detail'])
            else:
                bad += 1
                self.logi('✘ %s：%s  → 建议：%s' % (c['name'], c['detail'], c['fix']), 'warn')
                detail_lines.append('%d. 【需处理】%s' % (i, c['name']))
                detail_lines.append('   详情：%s' % c['detail'])
                detail_lines.append('   建议：%s' % c['fix'])
            detail_lines.append('')
        summary = '打印环境体检完成：%d 项，%d 项需要处理' % (len(checks), bad)
        self.logi(summary, 'ok' if bad == 0 else 'warn')
        core.audit('打印环境体检', '%d 项，%d 项异常' % (len(checks), bad), bad == 0)
        report = [
            '# 打印环境体检报告', '',
            '检查时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
            '检查结果：共 %d 项，%d 项需要处理' % (len(checks), bad), '',
        ] + detail_lines
        if bad:
            report.append('请按上方「建议」逐项处理后，再点一次「环境体检」复检。')
        else:
            report.append('全部检查项通过，打印环境正常。')
        dlg = TextDialog(self, self.mode, '打印环境体检报告（%d 项，%d 项需处理）' % (len(checks), bad),
                         _plain_report('\n'.join(report)), ok_text='关闭', with_cancel=False)
        dlg.ok_btn.setText('关闭')
        dlg.exec_()

    def _clear_jobs(self):
        if not self.ask('清空所有卡住的打印任务（cancel -a）？'):
            return
        ok, msg = maintenance.clear_print_queue()
        core.audit('清空打印队列', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _register_ppd(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择驱动包里的 PPD 文件', '/usr/share/cups/model',
                                              'PPD 驱动 (*.ppd);;所有文件 (*)')
        if not path:
            return
        ok, msg = maintenance.register_ppd(path)
        core.audit('注册 PPD 驱动', msg, ok, path)
        self.logi(msg, 'ok' if ok else 'err')

    def _ipp_add(self):
        from PyQt5.QtWidgets import QInputDialog
        ip, ok = QInputDialog.getText(self, 'IPP 直连添加', '打印机 IP 地址（例如 192.168.1.50）：')
        if not ok or not ip.strip():
            return
        name, ok = QInputDialog.getText(self, 'IPP 直连添加',
                                        '远端打印机共享名（CUPS 里的队列名，例如 HP_LaserJet）：')
        if not ok or not name.strip():
            return
        uri = 'ipp://%s:631/printers/%s' % (ip.strip(), name.strip())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            probe = extras.probe_printer(uri)
        finally:
            QApplication.restoreOverrideCursor()
        info = {'name': name.strip(), 'uri': uri, 'ip': ip.strip(),
                'model': probe.get('model') or '未识别'}
        dlg = PrinterInstallDialog(self, self.mode, info, probe)
        if dlg.exec_() != QDialog.Accepted:
            return
        queue, method, ppd = dlg.values()
        if method == 'everywhere':
            model_spec = 'everywhere'
        elif method == 'ppd':
            model_spec = ppd
        else:
            model_spec = 'drv:///sample.drv/generic.ppd'
        ok, msg = extras.direct_ipp_add(ip.strip(), name.strip(), queue.strip(), model_spec)
        core.audit('IPP 直连添加打印机', msg, ok, '%s/%s (%s)' % (ip.strip(), name.strip(), method))
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            safe = re.sub(r'\s+', '-', queue.strip()) or 'printer'
            opts = extras.printer_queue_supports(safe)
            if probe.get('duplex') and opts.get('duplex'):
                self.logi('双面打印复查：队列已带双面选项', 'ok')
            elif probe.get('duplex'):
                self.logi('注意：设备支持双面，但当前队列未发现双面选项，请检查所选 PPD', 'warn')
        elif method == 'everywhere':
            self.logi('建议：改用「厂商 PPD 驱动」重试，避免装入通用 PPD 后丢失双面/彩色能力', 'info')
        self.refresh()


# ---------------------------------------------------------------- USB 值守
class UsbModule(BaseModule):
    key = 'usb'
    title = 'USB 值守'
    subtitle = 'USB 设备枚举与类型识别 · 插拔记录 · 安全移除（udisksctl）· 授权/证书诊断 · 存储禁用规则'
    columns = ['总线', '设备号', 'VID:PID', '设备类型', '设备描述']
    widths = [70, 70, 120, 150]

    def build_actions(self):
        self.add_action('刷新设备', self.refresh, primary=True)
        self.add_action('最近插拔记录', self._events)
        self.add_action('存储设备列表', self._storage)
        self.add_action('安全移除', self._safe_remove)
        self.add_action('授权诊断', self._auth)
        self.add_action('插入无反应诊断', self._diag)
        self.add_stretch()
        self.add_action('生成禁用规则', self._block_rule, danger=True)

    def _diag(self):
        """U 盘插入无反应 / 只读 / 看不到文件：一次查清 udisks2、/media 残留、驱动、kysec、内核报错。"""
        try:
            rows = deepops.usb_diagnose()
        except Exception as exc:  # noqa
            self.logi('USB 诊断失败：%s' % exc, 'err')
            return
        self.set_rows(rows, '没有诊断信息')
        bad = len([r for r in rows if r[1] in ('关注', '异常')])
        self.logi('USB 插入无反应诊断完成：%d 项，%d 项需关注（结果见上表）' % (len(rows), bad),
                  'ok' if bad == 0 else 'warn')
        core.audit('USB 插入无反应诊断', '%d 项需关注' % bad, bad == 0)

    def _safe_remove(self):
        from PyQt5.QtWidgets import QInputDialog
        devs = extras.usb_storage_devices()
        if not devs:
            self.logi('没有检测到可移除的 USB 存储设备（U 盘 / 移动硬盘 / 光驱）', 'warn')
            return
        labels = []
        for d in devs:
            labels.append('/dev/%s  %s  %s%s' % (d['disk'], d['size'], d['model'],
                                                 ('  已挂载：' + '、'.join(d['mounts'])) if d['mounts'] else '  未挂载'))
        label, ok = QInputDialog.getItem(self, '安全移除 USB 设备', '选择要安全移除的设备（先卸载分区，再断电）：',
                                         labels, 0, False)
        if not ok:
            return
        dev = devs[labels.index(label)]
        mounted = [p for p in dev['partitions']] or []
        if not self.ask('安全移除 /dev/%s（%s）？\n%s\n确认后即可直接拔出，不会丢数据。' % (
                dev['disk'], dev['model'], '将卸载：' + '、'.join('/dev/' + p for p in mounted) if mounted else '未挂载，直接断电')):
            return
        ok, msg = extras.usb_safe_remove(dev['disk'], mounted, dev.get('tran', 'usb'))
        core.audit('安全移除 USB 设备', '/dev/%s' % dev['disk'], ok)
        for part in msg.split('；'):
            self.logi(part, 'ok' if ok else 'err')
        self._storage()

    def _auth(self):
        rows = extras.usb_authority_status()
        if not rows:
            self.logi('未读到 USB 授权信息（/sys/bus/usb/devices 为空或需要 root）', 'warn')
            return
        for r in rows:
            self.logi('%s | %s | %s' % (r[0], r[1], r[2]), 'info')
        denied = [r for r in rows if '未授权' in r[2]]
        if denied:
            self.logi('有 %d 个设备处于未授权状态（authorized=0），可在安全中心解除或执行：'
                      'echo 1 | sudo tee /sys/bus/usb/devices/<设备>/authorized' % len(denied), 'warn')
        else:
            self.logi('授权诊断完成：%d 项，未见未授权设备' % len(rows), 'ok')

    def refresh(self):
        rows = extras.usb_devices()
        self.set_rows(rows, '未发现 USB 设备')
        counts = {}
        for r in rows:
            if len(r) > 3:
                counts[r[3]] = counts.get(r[3], 0) + 1
        summary = '、'.join('%s×%d' % (k, v) for k, v in counts.items())
        self.logi('USB 设备 %d 个%s' % (len(rows), ('（%s）' % summary) if summary else ''))

    def _events(self):
        rc, out = core.sh("journalctl -k --no-pager 2>/dev/null | grep -iE 'usb .*(new|disconnect|attached|removed)' | tail -30")
        for line in out.strip().splitlines()[-20:]:
            self.logi(line, 'info')
        if rc != 0:
            self.logi('读取内核日志需要管理员权限', 'warn')

    def _storage(self):
        rc, out = core.sh("lsblk -o NAME,SIZE,TYPE,TRAN,MOUNTPOINT 2>/dev/null | grep -E 'usb|NAME'")
        for line in out.strip().splitlines():
            self.logi(line, 'info')

    def _block_rule(self):
        if not self.ask('将写入 /etc/udev/rules.d/99-kylinops-usb-storage.rules，禁用所有 USB 存储设备（键鼠不受影响）。\n'
                        '这会阻止 U 盘/移动硬盘挂载，适合涉密办公环境。继续？'):
            return
        rule = ('# 由麒麟运管生成：禁用 USB 存储设备（HID 键盘鼠标不受影响）\n'
                'ACTION=="add", SUBSYSTEMS=="usb", ATTRS{bInterfaceClass}=="08", ATTRS{bInterfaceSubClass}=="06", '
                'ATTR{authorized}="0"\n')
        try:
            with open('/etc/udev/rules.d/99-kylinops-usb-storage.rules', 'w', encoding='utf-8') as fp:
                fp.write(rule)
            core.sh('udevadm control --reload-rules && udevadm trigger')
            core.audit('生成 USB 存储禁用规则', '99-kylinops-usb-storage.rules', True)
            self.logi('已写入规则并重新加载 udev，重新插拔后生效；恢复请删除该文件', 'ok')
        except Exception as exc:  # noqa
            self.logi('写入失败（需管理员权限）：%s' % exc, 'err')


# ---------------------------------------------------------------- 网络管家
class NetworkModule(BaseModule):
    key = 'network'
    title = '网络管家'
    subtitle = 'IP / DNS / 网关 / hosts / 无线网络 一站式查看与配置'
    columns = ['项目', '值', '说明']
    widths = [180, 420]

    def build_actions(self):
        self.add_action('刷新', self.refresh, primary=True)
        self.add_action('无线扫描', self._wifi)
        self.add_action('连接无线', self._wifi_connect)
        self.add_action('编辑 hosts', self._hosts)
        self.add_action('设置 DNS', self._dns)
        self.add_action('DNS 刷新缓存', self._flush_dns)
        self.add_action('网络自检', self._diag)
        self.add_stretch()
        self.add_action('打开网络设置', self._gui)

    def _flush_dns(self):
        ok, msg = deepops.flush_dns()
        self.logi(msg, 'ok' if ok else 'err')

    def _diag(self):
        """网络自检：DNS / resolv.conf 是否写死 / 多 profile 抢占 / MAC 漂移 / 网关 / 解析。"""
        try:
            rows = deepops.network_diagnose()
        except Exception as exc:  # noqa
            self.logi('网络自检失败：%s' % exc, 'err')
            return
        self.set_rows(rows, '没有网络信息')
        bad = len([r for r in rows if ('关注' in r[2] or '建议' in r[2] or '不一致' in r[2] or '失败' in r[1] or '不通' in r[1])])
        self.logi('网络自检完成：%d 项（结果见上表；带建议的项需按提示处理）' % len(rows), 'ok' if bad == 0 else 'warn')
        core.audit('网络自检', '%d 项' % len(rows), True)

    def refresh(self):
        rows = []
        rc, out = core.sh("ip -4 -br a show scope global 2>/dev/null")
        for line in out.strip().splitlines():
            parts = line.split()
            if len(parts) >= 3:
                rows.append([parts[0], parts[2], '网卡地址'])
        rc, out = core.sh('ip route show default 2>/dev/null')
        for line in out.strip().splitlines():
            rows.append(['默认网关', line.replace('default via ', '').split(' dev ')[0], '路由'])
        rc, out = core.sh("resolvectl status 2>/dev/null | grep -E 'DNS Servers|Current DNS' | head -4")
        for line in out.strip().splitlines():
            rows.append(['DNS', line.split(':', 1)[-1].strip(), '域名解析'])
        rc, out = core.sh('nmcli -t -f NAME,DEVICE,STATE connection show --active 2>/dev/null')
        for line in out.strip().splitlines():
            p = line.split(':')
            rows.append(['活动连接', ' / '.join(p[:2]), p[-1] if p else ''])
        rows.append(['主机名', core.sh('hostname')[1].strip(), '/etc/hostname'])
        rows.append(['网络类型', self.ctx.sys.net_type, '麒麟安全中心网络位置'])
        self.set_rows(rows, '没有网络信息')

    def _wifi(self):
        nets = extras.wifi_list()
        if not nets:
            self.logi('未发现无线网络（本机没有无线网卡，或网卡被禁用 / NetworkManager 未托管）', 'warn')
            rc, out = core.sh('nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null')
            for line in out.strip().splitlines():
                self.logi('  ' + line, 'info')
            return
        rows = [[n[0], n[1] + '%', n[2] or '开放'] for n in nets]
        self.set_rows(rows, '未发现无线网络')
        self.logi('扫描完成，发现 %d 个无线网络（点「连接无线」）' % len(nets), 'ok')

    def _wifi_connect(self):
        from PyQt5.QtWidgets import QInputDialog
        nets = extras.wifi_list()
        if not nets:
            self.logi('未发现无线网络，无法连接', 'warn')
            return
        ssid, ok = QInputDialog.getItem(self, '连接无线网络', '选择 SSID：',
                                        ['%s  (%s%%, %s)' % (n[0], n[1], n[2] or '开放') for n in nets], 0, True)
        if not ok or not ssid.strip():
            return
        ssid = ssid.split('  (')[0].strip()
        pwd, ok = QInputDialog.getText(self, '连接无线网络', '密码（开放网络留空）：', QLineEdit.Password)
        if not ok:
            return
        ok, msg = extras.wifi_connect(ssid, pwd)
        core.audit('连接无线网络', ssid, ok)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            self.refresh()

    def _hosts(self):
        text = core.read_file('/etc/hosts')
        dlg = TextDialog(self, self.mode, '编辑 /etc/hosts', text, '每行格式：IP 主机名  [别名]')
        if dlg.exec_() != QDialog.Accepted:
            return
        try:
            bak = '/etc/hosts.kylinops.%s.bak' % time.strftime('%Y%m%d-%H%M%S')
            with open(bak, 'w', encoding='utf-8') as fp:
                fp.write(text)
            with open('/etc/hosts', 'w', encoding='utf-8') as fp:
                fp.write(dlg.text())
            core.audit('修改 hosts', '已备份到 %s' % bak)
            self.logi('hosts 已保存（备份：%s）' % bak, 'ok')
            self.refresh()
        except Exception as exc:  # noqa
            self.logi('保存失败（需管理员权限）：%s' % exc, 'err')

    def _dns(self):
        from PyQt5.QtWidgets import QInputDialog
        dns, ok = QInputDialog.getText(self, '设置 DNS', '输入 DNS 服务器（多个用空格分隔）：', text='223.5.5.5 114.114.114.114')
        if not ok or not dns.strip():
            return
        rc, out = core.sh("nmcli -t -f NAME connection show --active | head -1")
        name = out.strip()
        if not name:
            self.logi('没有活动连接，无法设置 DNS', 'err')
            return
        rc, out = self.run('nmcli connection modify %s ipv4.dns "%s" && nmcli connection up %s'
                           % (samba._q(name), dns.strip(), samba._q(name)), '设置 DNS', True, 60)
        core.audit('设置 DNS', dns, rc == 0, name)
        self.refresh()

    def _gui(self):
        for cmd in ('nm-connection-editor', 'kylin-network-config', 'ukui-control-center'):
            if core.has(cmd):
                core.run_as_user('%s >/dev/null 2>&1 &' % cmd)
                self.logi('已打开 %s' % cmd)
                return
        self.logi('未找到图形化网络配置工具，可用「网络管家」里的按钮直接改', 'warn')


# ---------------------------------------------------------------- 日志哨兵
class LogModule(BaseModule):
    key = 'log'
    title = '日志哨兵'
    subtitle = 'systemd journal 日志采集：按级别/单元筛选，一键导出排查报告'
    columns = ['时间', '级别', '来源', '内容']
    widths = [150, 70, 180]

    def build_actions(self):
        self.add_action('本次启动错误', self._boot_err, primary=True)
        self.add_action('最近警告', self._warn)
        self.add_action('按服务查询', self._unit)
        self.add_action('故障修复建议', self._advice)
        self.add_action('导出报告', self._export)
        self.add_action('生成报修包', self._bundle)
        self.add_stretch()
        self.add_action('失败的服务', self._failed)

    def _bundle(self):
        """一键收集现场信息（系统/网络/打印/kysec/dpkg/apt 历史/日志/审计尾部）打成 tar.gz。"""
        self.logi('正在收集现场信息，日志较多时需要十几秒…', 'info')
        ok, path, msg = deepops.collect_bundle()
        if ok:
            self.logi(msg, 'ok')
            self.logi('报修包位置：%s（在「日志哨兵 → 生成报修包」可重复生成；文件含主机名/账号名，请只发给可信运维）' % path, 'info')
        else:
            self.logi(msg, 'err')

    def refresh(self):
        self._boot_err()

    def _collect(self, cmd, label):
        rc, out = self.run(cmd, label, False, 120)
        rows = []
        for line in out.splitlines():
            s = line.strip()
            if not s or s.startswith('--'):
                continue
            parts = s.split(' ', 2)
            if len(parts) >= 3:
                rows.append([parts[0] + ' ' + parts[1], parts[2].split(':')[0][:10], '', s])
            else:
                rows.append(['', '', '', s])
        self.set_rows(rows[-300:], '没有匹配的日志')
        self.logi('共 %d 条日志' % len(rows))

    def _boot_err(self):
        self._collect('journalctl -b -p err --no-pager 2>&1 | tail -200', '读取本次启动错误')

    def _warn(self):
        self._collect('journalctl -p warning -n 300 --no-pager 2>&1', '读取最近警告')

    def _failed(self):
        self._collect('systemctl --failed --no-pager 2>&1', '读取失败的服务')

    def _unit(self):
        from PyQt5.QtWidgets import QInputDialog
        unit, ok = QInputDialog.getItem(self, '按服务查询', '服务单元：',
                                        [u.split()[0] for u in core.sh('systemctl list-unit-files --type=service --no-pager 2>/dev/null')[1].splitlines()[1:400] if u.strip()], 0, True)
        if not ok or not unit:
            return
        self._collect('journalctl -u %s -n 300 --no-pager 2>&1' % samba._q(unit), '读取 %s 日志' % unit)

    def _advice(self):
        """从当前表格里的日志内容按规则给出修复建议，并可一键跳到对应模块处理。"""
        if not self.table or self.table.rowCount() == 0:
            self.logi('当前没有日志可供分析，先采集一次日志', 'warn')
            return
        text = '\n'.join((self.table.item(r, 3).text() if self.table.item(r, 3) else '')
                         for r in range(self.table.rowCount()))
        hits = extras.log_suggest(text)
        if not hits:
            self.logi('分析了 %d 条日志，未命中典型故障特征；可切换「本次启动错误 / 最近警告 / 按服务查询」后再试' % self.table.rowCount(), 'info')
            return
        self.logi('分析了 %d 条日志，命中 %d 类故障特征，修复建议：' % (self.table.rowCount(), len(hits)), 'ok')
        for i, h in enumerate(hits, 1):
            self.logi('%d. [命中×%d] %s' % (i, h['hits'], h['advice']), 'warn')
        core.audit('日志故障分析', '命中 %d 类' % len(hits))

    def _export(self):
        if not self.table or self.table.rowCount() == 0:
            self.logi('没有日志可导出', 'warn')
            return
        path, _ = QFileDialog.getSaveFileName(self, '导出排查报告', os.path.expanduser('~/日志报告-%s.md' % time.strftime('%Y%m%d')),
                                              'Markdown (*.md)')
        if not path:
            return
        lines = ['# 日志哨兵排查报告', '', '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
                 '- 主机：%s' % self.ctx.sys.hostname, '- 系统：%s' % self.ctx.sys.os_name,
                 '- 内核：%s' % self.ctx.sys.kernel, '', '| 时间 | 级别 | 来源 | 内容 |', '| --- | --- | --- | --- |']
        for r in range(self.table.rowCount()):
            vals = []
            for col in range(4):
                it = self.table.item(r, col)
                vals.append((it.text() if it else '').replace('|', '\\|'))
            lines.append('| ' + ' | '.join(vals) + ' |')
        try:
            with open(path, 'w', encoding='utf-8') as fp:
                fp.write('\n'.join(lines))
            self.logi('报告已导出：%s' % path, 'ok')
            core.audit('导出日志报告', path)
        except Exception as exc:  # noqa
            self.logi('导出失败：%s' % exc, 'err')


# ---------------------------------------------------------------- 系统修复
class RepairModule(BaseModule):
    key = 'repair'
    title = '系统修复'
    subtitle = '麒麟版系统修复：DPKG/APT 依赖修复 · 缓存与字体清理 · 网络栈重置（对应 netsh）· 时间同步'
    columns = ['修复项', '对应命令', '状态']
    widths = [220, 430]

    def build_actions(self):
        self.add_action('检查系统状态', self.refresh, primary=True)
        self.add_action('修复依赖', self._fix_dep)
        self.add_action('修复网络栈', self._net)
        self.add_action('时间同步', self._time)
        self.add_action('清理缓存', self._clean)
        self.add_action('重建字体缓存', self._fonts)
        self.add_action('dpkg 审计', self._audit)
        self.add_action('释放残留锁', self._unlock)
        self.add_action('离线批量装', self._offline)
        self.add_action('更新记录', self._history)
        self.add_action('回滚最近更新', self._rollback, danger=True)
        self.add_stretch()
        self.add_action('一键修复', self._all)

    def _audit(self):
        """dpkg / apt 健康审计 + 锁文件与包管理进程。"""
        try:
            rows = deepops.dpkg_audit()
        except Exception as exc:  # noqa
            self.logi('dpkg 审计失败：%s' % exc, 'err')
            return
        self.set_rows(rows)
        bad = len([r for r in rows if ('异常' in r[2] or '被占用' in r[2] or '残留' in r[2] or '不完整' in r[2]
                                       or '错误' in r[2] or '失败' in r[2] or '待处理' in r[2])])
        self.logi('dpkg 审计完成：%d 项，%d 项需处理（锁被占用时请等软件更新结束；残留锁可点「释放残留锁」）'
                  % (len(rows), bad), 'ok' if bad == 0 else 'warn')
        core.audit('dpkg 审计', '%d 项需处理' % bad, bad == 0)

    def _unlock(self):
        if not self.ask('dpkg/apt 被异常中断后可能残留下锁文件，导致「无法获得锁 /var/lib/dpkg/lock」。\n'
                        '会在确认没有包管理进程运行的前提下，只删除残留的锁文件；若有进程正在使用会拒绝操作。\n继续？'):
            return
        ok, msg = deepops.release_locks()
        self.logi(msg, 'ok' if ok else 'err')
        core.audit('释放残留锁', msg, ok)
        self.refresh()

    def _offline(self):
        d = QFileDialog.getExistingDirectory(self, '选择存放 .deb 安装包的文件夹')
        if not d:
            return
        debs = deepops.list_debs(d)
        if not debs:
            self.logi('该文件夹里没有 .deb 文件：%s' % d, 'warn')
            return
        names = '、'.join(os.path.basename(x) for x in debs[:8])
        if len(debs) > 8:
            names += '……共 %d 个' % len(debs)
        if not self.ask('离线批量安装 %d 个 .deb：\n%s\n\n执行：dpkg -i *.deb; apt-get -f install -y\n'
                        '（适合内网机器：先在有网机器下载好 .deb 和依赖，一起拷到本目录）\n继续？' % (len(debs), names)):
            return
        self.logi('开始离线批量安装（%d 个 .deb）：%s' % (len(debs), d), 'info')
        core.audit('离线批量安装', '%d 个 .deb @ %s' % (len(debs), d))

        def _done(rc, out):
            self.logi('离线批量安装结束：%s' % ('成功' if rc == 0 else '未完全成功（rc=%d），请查看任务日志' % rc),
                      'ok' if rc == 0 else 'warn')
            self.refresh()
        self.run_bg('离线批量安装', deepops.offline_install_cmd(d), '离线批量装', True, 900, done=_done)

    def _history(self):
        try:
            text = deepops.apt_history_text(8)
        except Exception as exc:  # noqa
            self.logi('读取更新记录失败：%s' % exc, 'err')
            return
        TextDialog(self, self.mode, '最近更新记录（/var/log/apt/history.log）', text,
                   '按「软件与更新」安装/升级的时间倒序排列；要撤销某次更新可用「回滚最近更新」。').exec_()

    def _rollback(self):
        try:
            entries = deepops.apt_history(20)
        except Exception as exc:  # noqa
            self.logi('读取更新记录失败：%s' % exc, 'err')
            return
        target = None
        for e in entries:
            if e.get('upgrade'):
                target = e
                break
        if not target:
            self.logi('最近 20 次更新记录里没有「升级」项，无需回滚', 'warn')
            return
        plan = deepops.rollback_plan(target)
        lines = ['目标事务：%s' % target.get('start', '—'), '命令：%s' % (target.get('cmdline') or '—')]
        if target.get('install'):
            lines.append('本次新装（不回滚，需手动卸载）：%s'
                         % '、'.join(n.split(':')[0] for n, _ in target['install'][:8]))
        for p in plan:
            lines.append('  · %s：%s → %s ｜ %s' % (p['pkg'], p['new'], p['old'], p['detail']))
        if not plan:
            lines.append('没有可降级的升级项（升级记录里缺少旧版本号）')
        if not self.ask('回滚最近一次含升级的更新？\n\n%s\n\n'
                        '只降级升级过的包（旧版本在缓存里直接装本地 .deb，否则尝试从 apt 源下载）；'
                        '新装的包不自动卸载。继续？' % '\n'.join(lines)):
            return
        ok, out = deepops.rollback_apt(dry=False)
        for line in out:
            self.logi(line, 'ok' if ok else 'err')
        self.refresh()

    def refresh(self):
        rows = []
        rc, out = core.sh("dpkg -l 2>/dev/null | grep -c '^ii'")
        rows.append(['已安装软件包', 'dpkg -l | grep -c ^ii', '%s 个' % out.strip()])
        rc, out = core.sh('dpkg --audit 2>&1')
        rows.append(['被中断的软件包', 'dpkg --audit', '正常' if not out.strip() else '有 %d 项待处理' % len(out.strip().splitlines())])
        rc, out = core.sh('apt-get check 2>&1 | tail -2')
        rows.append(['依赖完整性', 'apt-get check', '正常' if 'error' not in out.lower() and '错误' not in out else '存在依赖问题'])
        nm = core.sh('systemctl is-active NetworkManager 2>/dev/null')[1].strip() or '未知'
        link = core.sh("nmcli -t -f STATE general 2>/dev/null")[1].strip()
        rows.append(['网络栈（NetworkManager）', 'systemctl is-active NetworkManager', '%s（网络：%s）' % (nm, link or '未知')])
        ntp = core.sh("timedatectl show -p NTP --value 2>/dev/null")[1].strip()
        sync = core.sh("timedatectl show -p NTPSynchronized --value 2>/dev/null")[1].strip()
        rows.append(['时间同步（NTP）', 'timedatectl show -p NTP', 'NTP 已开启' if ntp == 'yes' else 'NTP 未开启'])
        size = core.sh("du -sm /var/cache/apt 2>/dev/null | awk '{print $1}'")[1].strip()
        rows.append(['APT 缓存占用', 'du -sm /var/cache/apt', '%s MB' % (size or '0')])
        jsize = core.sh("journalctl --disk-usage 2>/dev/null")[1].strip()
        rows.append(['系统日志占用', 'journalctl --disk-usage', jsize or '—'])
        fsize = core.sh("du -sm ~/.cache 2>/dev/null | awk '{print $1}'")[1].strip()
        rows.append(['用户缓存', 'du -sm ~/.cache', '%s MB' % (fsize or '0')])
        self.set_rows(rows)

    def _fix_dep(self):
        if not self.ask('将执行 dpkg --configure -a 与 apt-get -f install，可能需要几分钟。继续？'):
            return
        task = self.run_bg('修复软件包依赖', 'dpkg --configure -a; apt-get -f install -y', '修复依赖', True, 600,
                           done=lambda rc, out: self.refresh())
        if task is not None:
            core.audit('系统修复-依赖', '后台任务执行')

    def _net(self):
        if not self.ask('将重启 NetworkManager、清空 DNS 缓存并拉起网络连接（对应 Windows 的 netsh winsock reset / ipconfig /flushdns）。\n继续？'):
            return
        ok, msg = extras.repair_network_stack()
        core.audit('系统修复-网络栈', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _time(self):
        ok, msg = extras.repair_time_sync()
        core.audit('系统修复-时间同步', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _clean(self):
        if not self.ask('清理 APT 缓存与日志（journalctl --vacuum-size=200M）？'):
            return
        self.run('apt-get clean; journalctl --vacuum-size=200M 2>&1 | tail -3', '清理缓存', True, 120)
        core.audit('系统修复-清理缓存')
        self.refresh()

    def _fonts(self):
        self.run('fc-cache -fv 2>&1 | tail -3', '重建字体缓存', True, 120)

    def _all(self):
        if not self.ask('依次执行：修复依赖 → 修复网络栈 → 时间同步 → 清理缓存 → 重建字体缓存。继续？'):
            return
        self._fix_dep()
        self._net()
        self._time()
        self._clean()
        self._fonts()
        self.logi('一键修复流程结束', 'ok')


# ---------------------------------------------------------------- 驱动备份
class DriverModule(BaseModule):
    key = 'driver'
    title = '驱动备份'
    subtitle = '二级工具：内核模块与驱动配置归档（/etc/modprobe.d、dkms、lsmod），主要用于记录当前模块/固件版本以便排障'
    columns = ['备份文件', '内核版本', '大小', '时间']
    widths = [420, 200, 100]

    def build_actions(self):
        self.add_action('立即备份', self._backup, primary=True)
        self.add_action('完整备份(含模块)', self._backup_full)
        self.add_action('还原选中', self._restore)
        self.add_stretch()
        self.add_action('已加载模块', self._lsmod)
        self.add_action('打开备份目录', self._open_dir)

    def _backup_full(self):
        self._backup(full=True)

    def refresh(self):
        rows = []
        d = core.BACKUP_DIR
        if os.path.isdir(d):
            for name in sorted(os.listdir(d), reverse=True):
                if not name.startswith('drivers-') or not name.endswith('.tar.gz'):
                    continue
                path = os.path.join(d, name)
                st = os.stat(path)
                kernel = name.split('-')[1] if len(name.split('-')) > 1 else '—'
                rows.append([path, kernel, core.human_size(st.st_size),
                             time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))])
        self.set_rows(rows, '还没有驱动备份\n点「立即备份」生成第一份')

    def _backup(self, full=False):
        core.ensure_dir(core.BACKUP_DIR)
        kernel = core.sh('uname -r')[1].strip()
        name = 'drivers-%s-%s.tar.gz' % (kernel, time.strftime('%Y%m%d-%H%M%S'))
        path = os.path.join(core.BACKUP_DIR, name)
        tmp = core.BACKUP_DIR + '/_stage'
        core.ensure_dir(tmp)
        core.sh('lsmod > %s/lsmod.txt; dkms status > %s/dkms.txt 2>&1' % (tmp, tmp), 20)
        targets = '/etc/modprobe.d /etc/modules /etc/modules-load.d %s' % tmp
        if full:
            targets += ' /lib/modules/%s' % kernel
        self.logi('开始打包驱动配置（%s）…' % ('含内核模块，体积较大' if full else '仅配置与模块清单'), 'info')

        def done(rc, out):
            core.sh('rm -rf %s' % tmp)
            core.audit('驱动备份', path, rc == 0)
            self.refresh()

        task = self.run_bg('驱动备份：%s' % ('完整' if full else '配置'), 'tar -czf %s %s 2>&1' % (samba._q(path), targets),
                           '驱动备份', True, 900, done=done)
        if task is None:
            core.sh('rm -rf %s' % tmp)

    def _restore(self):
        if not self.table:
            return
        items = self.table.selectionModel().selectedRows()
        if not items:
            self.logi('请先选中一个备份文件', 'warn')
            return
        path = self.table.item(items[0].row(), 0).text()
        if not self.ask('把 %s 解包还原到系统？\n将覆盖 /etc/modprobe.d 等配置，建议先做一次新备份。' % os.path.basename(path)):
            return
        self.run('tar -xzf %s -C / && depmod -a' % samba._q(path), '还原驱动配置', True, 600)
        core.audit('驱动还原', path)

    def _lsmod(self):
        rc, out = core.sh('lsmod | head -30')
        for line in out.strip().splitlines():
            self.logi(line)

    def _open_dir(self):
        core.ensure_dir(core.BACKUP_DIR)
        core.open_in_file_manager(core.BACKUP_DIR)


# ---------------------------------------------------------------- 驱动编译
def _plain_report(text):
    """把轻量 Markdown 报告转成适合 QPlainTextEdit 展示的纯文本。"""
    out = []
    for raw in (text or '').splitlines():
        s = raw
        st = s.lstrip()
        if st.startswith('#'):
            s = st.lstrip('#').strip()
        s = s.replace('**', '').replace('`', '')
        out.append(s)
    return '\n'.join(out)


class DriverBuildModule(BaseModule):
    key = 'driverbuild'
    title = '驱动编译'
    subtitle = ('查找本机驱动源码 → 检查内核头文件与 gcc/make → 编译内核模块（.ko）→ 按需安装加载；'
                '不自动联网下载源码，所有安装动作需确认')
    columns = ['类型', '源码路径', '模块 / 版本', '说明']
    widths = [100, 455, 330, 290]

    def build_actions(self):
        self.add_action('检查环境', self._env)
        self.add_action('查找驱动源码', self._find, primary=True)
        self.add_action('查看源码', self._inspect)
        self.add_action('编译选中', self._compile, primary=True)
        self.add_action('安装模块', self._install)
        self.add_action('加载模块', self._load)
        self.add_action('识别硬件驱动', self._hardware)
        self.add_action('源码怎么找', self._guide)
        self.add_stretch()
        self.add_action('添加目录', self._add_dir)
        self.add_action('在线搜源码', self._online)
        self.add_action('打开源码目录', self._open_dir)

    def build_extra(self):
        self._sources = []
        self._hw = None
        self._last_build = None
        self.logi('就绪：建议顺序「检查环境 → 查找驱动源码 → 查看源码 → 编译选中 → 安装模块」；'
                  '不知道源码在哪，先点「识别硬件驱动」或「源码怎么找」', 'info')

    def _busy(self, fn):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return fn()
        except Exception as exc:  # noqa
            return {'ok': False, 'summary': '执行失败：%s' % exc, 'text': '# 执行失败\n\n%s' % exc}
        finally:
            QApplication.restoreOverrideCursor()

    def refresh(self):
        self._render_sources()

    def _render_sources(self):
        rows = []
        for s in getattr(self, '_sources', []):
            mods = '、'.join(s.get('module_names') or []) or '—'
            dk = s.get('dkms') or {}
            if dk.get('package'):
                mods += '（%s %s）' % (dk.get('package'), dk.get('version', ''))
            rows.append([s.get('kind_cn') or driverbuild.KIND_CN.get(s.get('kind'), '源码'),
                         s.get('path', ''), mods, s.get('desc', '')])
        self.set_rows(rows, '还没有查找源码\n点「查找驱动源码」扫描本机，或点「添加目录」指定源码位置')

    def _selected_path(self):
        if not self.table:
            return ''
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return ''
        item = self.table.item(rows[0].row(), 1)
        return item.text() if item else ''

    def _env(self):
        res = self._busy(driverbuild.env_check)
        lvl = 'ok' if res.get('ok') else 'err'
        self.logi(res.get('summary', ''), lvl)
        for a in (res.get('advices') or [])[:3]:
            self.logi('建议：%s' % a, 'info')
        TextDialog(self, self.mode, '驱动编译环境检查', _plain_report(res.get('text', ''))).exec_()

    def _find(self):
        res = self._busy(driverbuild.find_sources)
        self._sources = res.get('sources', [])
        self._render_sources()
        self.logi(res.get('summary', ''), 'ok' if self._sources else 'warn')
        if not self._sources:
            self.logi('找不到源码？点「识别硬件驱动」看设备型号，再点「源码怎么找」按关键词获取源码', 'info')

    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, '选择驱动源码所在目录', os.path.expanduser('~/下载'))
        if not d:
            return
        res = self._busy(lambda: driverbuild.find_sources(extra_dirs=[d]))
        added = res.get('sources', [])
        known = set(s.get('path') for s in self._sources)
        for s in added:
            if s.get('path') not in known:
                self._sources.append(s)
                known.add(s.get('path'))
        self._render_sources()
        if added:
            self.logi('目录 %s：找到/加入 %d 个源码候选' % (d, len(added)), 'ok')
        else:
            self.logi('目录 %s 中未发现驱动源码（需含 Makefile/Kbuild/dkms.conf 或驱动源码压缩包）' % d, 'warn')

    def _inspect(self):
        path = self._selected_path()
        if not path:
            self.logi('请先在列表中选中一个源码目录或压缩包', 'warn')
            return
        res = self._busy(lambda: driverbuild.inspect_source(path))
        self.logi(res.get('summary', ''), 'ok' if res.get('ok') else 'err')
        TextDialog(self, self.mode, '源码检查', _plain_report(res.get('text', ''))).exec_()

    def _compile(self):
        path = self._selected_path()
        if not path:
            self.logi('请先在列表中选中一个源码目录或压缩包', 'warn')
            return
        if not self.ask('将使用当前内核头文件编译以下驱动源码：\n%s\n\n编译不会安装或加载模块，只在源码/工作目录生成 .ko；'
                        '耗时取决于源码大小，期间可查看「任务中心」。继续？' % path):
            return
        self.logi('已提交后台编译任务：%s' % os.path.basename(path), 'info')
        task = self.ctx.tasks.submit('驱动编译：%s' % os.path.basename(path),
                                     lambda p=path: driverbuild.build_module(p))

        def poll():
            if task.state in ('queued', 'running'):
                QTimer.singleShot(500, poll)
                return
            if task.state == 'failed':
                msg = task.error or '未知错误'
                self.logi('编译任务异常：%s' % msg, 'err')
                TextDialog(self, self.mode, '驱动编译失败', _plain_report(
                    '# 驱动编译失败\n\n- 源码：`%s`\n- 任务异常：%s' % (path, msg))).exec_()
                return
            res = task.result if isinstance(task.result, dict) else {}
            self._last_build = res
            if res.get('ok'):
                names = '、'.join(m.get('name', '') for m in res.get('modules', []))
                self.logi(res.get('summary', '编译成功'), 'ok')
                core.audit('驱动编译', '%s → %s' % (path, names), True, target=path)
            else:
                self.logi(res.get('summary', '编译失败'), 'err')
                for h in (res.get('error_hint') or [])[:3]:
                    self.logi('原因/建议：%s' % h, 'warn')
                core.audit('驱动编译', '%s: %s' % (path, res.get('summary', '')), False, target=path)
            TextDialog(self, self.mode, '驱动编译结果', _plain_report(res.get('text', ''))).exec_()

        QTimer.singleShot(500, poll)

    def _pick_built_module(self):
        mods = (self._last_build or {}).get('modules') or []
        if not mods:
            return None
        if len(mods) == 1:
            return mods[0]
        names = [m.get('name', '') for m in mods]
        choice, ok = QInputDialog.getItem(self, '选择模块', '本次编译生成多个模块，请选择要安装/加载的：', names, 0, False)
        if not ok or not choice:
            return None
        for m in mods:
            if m.get('name') == choice:
                return m
        return None

    def _install(self):
        if not self._last_build or not self._last_build.get('ok'):
            self.logi('还没有可安装的编译产物：请先选中源码并点「编译选中」', 'warn')
            return
        m = self._pick_built_module()
        if not m:
            return
        if not core.is_root():
            self.logi('安装驱动模块需要管理员权限（请以管理员模式运行本程序）', 'warn')
            return
        rel = self._last_build.get('kernel', '')
        if not self.ask('将把模块 %s 安装到 /lib/modules/%s/extra/，并执行 depmod。\n'
                        '系统中已有的同名模块会先备份到 %s/driver_modules/。\n是否继续？' % (m.get('name', ''), rel, core.BACKUP_DIR)):
            return
        res = self._busy(lambda: driverbuild.install_module(m.get('path', ''), load=False))
        self.logi(res.get('summary', ''), 'ok' if res.get('ok') else 'err')
        if not res.get('ok') and res.get('error'):
            self.logi('原因：%s' % res.get('error'), 'warn')
        TextDialog(self, self.mode, '驱动模块安装结果', _plain_report(res.get('text', ''))).exec_()

    def _load(self):
        name = ''
        if self._last_build and self._last_build.get('ok'):
            m = self._pick_built_module()
            if not m:
                return
            name = m.get('name', '')
        if not name:
            name, ok = QInputDialog.getText(self, '加载驱动模块', '输入要加载的模块名（modprobe <模块名>）：')
            if not ok or not name.strip():
                return
            name = name.strip()
        if not core.is_root():
            self.logi('加载驱动模块需要管理员权限', 'warn')
            return
        res = driverbuild.load_module(name)
        self.logi(res.get('summary', ''), 'ok' if res.get('ok') else 'err')
        if not res.get('ok') and res.get('output'):
            self.logi(res.get('output', '')[:400], 'warn')

    def _hardware(self):
        res = self._busy(lambda: driverbuild.hardware_drivers(sources=self._sources))
        self._hw = res
        self.logi(res.get('summary', ''), 'warn' if res.get('missing') else 'ok')
        for item in (res.get('missing') or [])[:3]:
            self.logi('未绑定驱动：%s（%s）；候选模块：%s；搜索关键词：%s' % (
                item.get('name', ''), item.get('slot', ''), '、'.join(item.get('modules') or []) or '无',
                item.get('search_keyword', '')), 'warn')
        TextDialog(self, self.mode, '硬件与缺失驱动识别', _plain_report(res.get('text', ''))).exec_()

    def _guide(self):
        TextDialog(self, self.mode, '驱动源码查找指南', _plain_report(driverbuild.source_guide())).exec_()

    def _online(self):
        default = ''
        if self._hw and self._hw.get('missing'):
            default = self._hw['missing'][0].get('search_keyword', '')
        elif self._sources:
            path = self._selected_path() or self._sources[0].get('path', '')
            for s in self._sources:
                if s.get('path') == path and s.get('module_names'):
                    default = s['module_names'][0]
                    break
        kw, ok = QInputDialog.getText(self, '在线搜驱动源码',
                                      '输入设备型号、模块名或设备 ID（如 rtl8821ce / 10ec:c821）：', text=default)
        if not ok or not kw.strip():
            return
        links = driverbuild.search_links(kw.strip())
        for label, key in (('GitHub', 'github'), ('Gitee', 'gitee'), ('Bing', 'bing')):
            if links.get(key):
                self.logi('%s 搜索：%s' % (label, links[key]), 'info')
        self.logi('已用默认浏览器打开 GitHub 搜索；若浏览器没有打开，可复制上面的链接到浏览器', 'info')
        QDesktopServices.openUrl(QUrl(links.get('github', '')))

    def _open_dir(self):
        path = self._selected_path()
        if not path:
            self.logi('请先选中一行源码', 'warn')
            return
        target = path if os.path.isdir(path) else os.path.dirname(path)
        core.open_in_file_manager(target)


# ---------------------------------------------------------------- 应用商店修复（v1.8）
class AppStoreModule(BaseModule):
    key = 'appstore'
    title = '应用商店修复'
    subtitle = ('诊断麒麟软件商店（kylin-software-center）：软件包、进程与桌面入口、APT/dpkg 锁与半安装包、'
                '软件源与网络、缓存配置、日志、运行库与激活状态（只读）；修复动作均需确认并写入操作审计')
    columns = ['检查项', '结果', '说明']
    widths = [170, 90, 1010]

    def build_actions(self):
        self.add_action('一键诊断', self._diagnose, primary=True)
        self.add_action('导出报告', self._export)
        self.add_action('清理缓存', self._clean)
        self.add_action('修复依赖', self._fix_deps)
        self.add_action('重启商店', self._restart)
        self.add_action('修复权限', self._fix_perm)
        self.add_action('修复软件源', self._fix_source)
        self.add_action('重装商店包', self._reinstall)
        self.add_action('离线装 .deb', self._local_deb)
        self.add_stretch()
        self.add_action('打开软件商店', self._open_store)

    def build_extra(self):
        self._diag = None
        self.logi('就绪：点「一键诊断」检查软件商店；也可按表中提示选择「清理缓存 / 修复依赖 / 重启商店 / '
                  '修复权限 / 修复软件源 / 重装商店包 / 离线装 .deb」', 'info')

    def refresh(self):
        if self._diag:
            self._render(self._diag)
        else:
            self.set_rows([], '尚未诊断\n点「一键诊断」检查软件商店的软件包、进程、软件源、缓存、日志与依赖')

    def _busy(self, fn):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return fn()
        except Exception as exc:  # noqa
            return appstore._res(False, '执行失败：%s' % exc,
                                 text='# 执行失败\n\n- %s' % exc)
        finally:
            QApplication.restoreOverrideCursor()

    def _render(self, res):
        rows = []
        for it in res.get('items') or []:
            rows.append([it.get('label', ''), appstore._LEVEL_CN.get(it.get('level'), it.get('level', '')),
                         it.get('summary', '')])
        self.set_rows(rows, '尚未诊断\n点「一键诊断」检查软件商店')

    def _diag_summary(self, res):
        return res.get('summary', '应用商店诊断完成')

    def _diagnose(self):
        self.logi('正在诊断软件商店（包含 apt-get update，可能需要几秒）…', 'info')
        res = self._busy(lambda: appstore.diagnose())
        self._diag = res
        self._render(res)
        lvl = 'ok' if res.get('level') == 'ok' else ('err' if res.get('level') == 'error' else 'warn')
        self.logi(self._diag_summary(res), lvl)
        for a in (res.get('advice') or [])[:3]:
            self.logi('建议：%s' % a, 'info')
        return res

    def _report_dialog(self, res, title='应用商店诊断报告'):
        TextDialog(self, self.mode, title, _plain_report(res.get('text', ''))).exec_()

    def _after_action(self, res, title):
        ok = bool(res.get('ok'))
        self.logi(res.get('summary', ''), 'ok' if ok else 'err')
        core.audit(title, res.get('summary', ''), ok)
        self._diag = None
        self._report_dialog(res, title + '结果')
        self.logi('修复动作已完成，可再次点击「一键诊断」复检', 'info')

    def _run_task(self, task_name, action_title, fn):
        self.logi('已提交后台任务「%s」，进度见「任务中心」…' % task_name, 'info')
        task = self.ctx.tasks.submit(task_name, fn)

        def poll():
            if task.state in ('queued', 'running'):
                QTimer.singleShot(400, poll)
                return
            if task.state == 'failed':
                res = appstore._res(False, '后台任务失败：%s' % (task.error or '未知错误'),
                                    text='# 后台任务失败\n\n- 任务：%s\n- 原因：%s' % (
                                        task_name, task.error or '未知错误'))
            elif isinstance(task.result, dict):
                res = task.result
            else:
                res = appstore._res(False, '后台任务返回异常',
                                    text='# 后台任务返回异常\n\n- 任务：%s\n- 返回：%r' % (
                                        task_name, task.result))
            self._after_action(res, action_title)

        QTimer.singleShot(400, poll)

    def _export(self):
        res = self._diag or self._diagnose()
        if not res:
            return
        default = os.path.expanduser('~/应用商店诊断报告-%s.md' % time.strftime('%Y%m%d'))
        path, _ = QFileDialog.getSaveFileName(self, '导出应用商店诊断报告', default,
                                              'Markdown (*.md)')
        if not path:
            return
        lines = [res.get('text', ''), '', '## 汇总表', '',
                 '| 检查项 | 结果 | 说明 |', '| --- | --- | --- |']
        for it in res.get('items') or []:
            row = [it.get('label', ''), appstore._LEVEL_CN.get(it.get('level'), ''),
                   it.get('summary', '')]
            lines.append('| %s |' % ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ')
                                                for x in row))
        try:
            with open(path, 'w', encoding='utf-8') as fp:
                fp.write('\n'.join(lines) + '\n')
        except Exception as exc:
            self.logi('导出报告失败：%s' % exc, 'err')
            return
        core.audit('导出应用商店诊断报告', path)
        self.logi('报告已导出：%s' % path, 'ok')

    def _clean(self):
        paths = appstore.user_paths()
        cache = paths['cache']
        size = appstore._dir_size(cache) if os.path.isdir(cache) else 0
        apt_size = appstore._dir_size('/var/cache/apt/archives')
        if not self.ask('将清理软件商店缓存与 APT 下载缓存：\n'
                        '· 商店缓存：%s（图标/广告/预览图/旧日志，保留配置与本地数据库）\n'
                        '· APT 下载缓存：%s（apt-get clean）\n'
                        '还会在商店主程序未运行时删除残留锁文件。\n\n继续？' % (
                            core.human_size(size), core.human_size(apt_size))):
            return
        self._run_task('清理应用商店缓存', '应用商店缓存清理', appstore.clean_cache)

    def _fix_deps(self):
        if not self.ask('将执行以下包管理修复（耗时取决于依赖数量）：\n'
                        '· dpkg --configure -a（配置未完成的包）\n'
                        '· apt-get -f install -y（补齐/修复损坏依赖）\n\n'
                        '期间请不要打开软件商店或其它包管理工具。继续？'):
            return
        self._run_task('修复软件商店依赖', '应用商店依赖修复', appstore.fix_dependencies)

    def _restart(self):
        if not self.ask('将结束当前用户的软件商店主程序与插件进程，并重新启动商店与后台插件。\n'
                        '正在进行的下载/搜索会中断；不会卸载或删除任何配置。\n\n继续？'):
            return
        res = self._busy(lambda: appstore.restart_store())
        self._after_action(res, '重启应用商店')

    def _fix_perm(self):
        if not self.ask('将修复：\n'
                        '· /usr/bin/kylin-software-center 与属性服务的可执行权限\n'
                        '· /usr/share/applications/kylin-software-center.desktop 权限与 Exec 行（修改前备份）\n'
                        '· 当前用户 ~/.cache/uksc 与商店日志的属主\n\n继续？'):
            return
        res = self._busy(lambda: appstore.fix_permissions())
        self._after_action(res, '修复应用商店权限')

    def _fix_source(self):
        if not self.ask('将先备份 /etc/apt/sources.list 与 sources.list.d/*.list 到 %s，\n'
                        '再注释掉格式错误的源行；若没有任何可用源且存在 sources.list.kylinops-restore.bak，'
                        '会尝试用它恢复。\n不会绕过签名校验，也不会自动写入未经确认的第三方源。\n\n继续？'
                        % os.path.join(core.BACKUP_DIR, 'appstore')):
            return
        res = self._busy(lambda: appstore.repair_sources())
        self._after_action(res, '修复软件源')

    def _reinstall(self):
        if not self.ask('将通过当前软件源（需要联网）重新安装：\n'
                        '· kylin-software-center 及 3 个插件包\n'
                        '· kylin-software-properties\n\n'
                        '安装期间不要同时使用软件商店或其它包管理工具。\n'
                        '如果是内网/离线环境，请改用「离线装 .deb」。继续？'):
            return
        self._run_task('重装软件商店', '重装应用商店包', appstore.reinstall_store)

    def _local_deb(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '选择软件商店离线 .deb 安装包',
                                                os.path.expanduser('~/下载'),
                                                'Debian 软件包 (*.deb)')
        if not paths:
            return
        if not self.ask('将离线安装以下 .deb（随后会尝试 apt-get -f install 补齐依赖）：\n%s\n\n继续？'
                        % '\n'.join(paths[:6])):
            return
        self._run_task('离线安装软件商店', '离线安装应用商店包',
                       lambda p=list(paths): appstore.reinstall_store(deb_paths=p))

    def _open_store(self):
        res = self._busy(lambda: appstore.launch_store())
        self.logi(res.get('summary', ''), 'ok' if res.get('ok') else 'err')


# ---------------------------------------------------------------- 配置管理（注册表对应物）
class ConfigModule(BaseModule):
    key = 'regedit'
    title = '桌面配置备份'
    subtitle = '备份 / 还原桌面配置（dconf · gsettings）：导出为 .ini 文件，需要时整份恢复；不鼓励随手乱改键值'
    columns = ['键路径', '键名', '当前值']
    widths = [360, 220]

    def build_actions(self):
        self.search = QLineEdit()
        self.search.setObjectName('Plain')
        self.search.setPlaceholderText('搜索键名，例如 icon-theme / font / proxy')
        self.search.setMinimumWidth(240)
        self.search.returnPressed.connect(self.refresh)
        self.bar.addWidget(self.search)
        self.add_action('搜索', self.refresh, primary=True)
        self.add_action('修改选中', self._edit)
        self.add_stretch()
        self.add_action('导出', self._dump)
        self.add_action('导入', self._load)

    def refresh(self):
        keyword = self.search.text().strip()
        cmd = 'gsettings list-recursively 2>/dev/null'
        if keyword:
            cmd += ' | grep -i %s' % samba._q(keyword)
        rc, out = core.sh(cmd + ' | head -400', 60)
        rows = []
        for line in out.splitlines():
            parts = line.split(' ', 2)
            if len(parts) >= 2:
                rows.append([parts[0], parts[1], parts[2] if len(parts) > 2 else ''])
        self.set_rows(rows, '没有匹配的键值')
        self.logi('共 %d 个键（%s）' % (len(rows), '全部' if not keyword else '关键字：%s' % keyword))

    def _sel(self):
        if not self.table:
            return None
        items = self.table.selectionModel().selectedRows()
        if not items:
            return None
        r = items[0].row()
        return (self.table.item(r, 0).text(), self.table.item(r, 1).text(),
                self.table.item(r, 2).text() if self.table.item(r, 2) else '')

    def _edit(self):
        sel = self._sel()
        if not sel:
            self.logi('请先选中一行', 'warn')
            return
        schema, key, val = sel
        dlg = TextDialog(self, self.mode, '修改 %s %s' % (schema, key), val, '输入新值（字符串请带引号，例如 \'Adwaita\'）')
        if dlg.exec_() != QDialog.Accepted:
            return
        new = dlg.text().strip()
        rc, out = self.run('gsettings set %s %s %s' % (schema, key, new), '修改配置项',
                           False, 30)
        core.audit('修改 dconf 配置', '%s %s = %s' % (schema, key, new), rc == 0, schema)
        self.refresh()

    def _dump(self):
        path, _ = QFileDialog.getSaveFileName(self, '导出配置', os.path.expanduser('~/dconf-%s.ini' % time.strftime('%Y%m%d')),
                                              'INI (*.ini)')
        if not path:
            return
        rc, out = core.sh('dconf dump / > %s 2>&1' % samba._q(path), 60)
        self.logi('配置已导出：%s' % path, 'ok' if rc == 0 else 'err')

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择配置文件', os.path.expanduser('~'), 'INI (*.ini);;所有文件(*)')
        if not path:
            return
        if not self.ask('导入 %s 会覆盖当前 dconf 配置，确定继续？' % os.path.basename(path)):
            return
        core.sh('dconf dump / > /tmp/dconf-backup-%s.ini' % time.strftime('%Y%m%d%H%M%S'))
        rc, out = self.run('dconf load / < %s' % samba._q(path), '导入配置', False, 60)
        core.audit('导入 dconf 配置', path, rc == 0)


# ---------------------------------------------------------------- 目录管家
class DirModule(BaseModule):
    key = 'dir'
    title = '目录管家'
    subtitle = '系统盘瘦身向导（日志 / APT 缓存 / 缩略图 / 旧内核，记录清理前后空间）· 空间分析 · 大文件定位 · 目录迁移'
    columns = ['路径 / 项目', '大小', '说明']
    widths = [480, 100]

    def build_actions(self):
        self._slim_items = []
        self.add_action('系统盘瘦身向导', self._slim, primary=True)
        self.add_action('分析主目录', self._analyze)
        self.add_action('大文件 Top 20', self._big)
        self.add_action('清理日志 / APT / 缩略图', self._clean_safe)
        self.add_action('清理旧内核', self._clean_kernel)
        self.add_action('清理记录', self._clean_history)
        self.add_stretch()
        self.add_action('迁移目录', self._migrate, danger=True)

    def refresh(self):
        self._slim()

    def _slim(self):
        """系统盘瘦身向导：按占用排序列出可安全清理项。"""
        try:
            data = maintenance.slimming_scan()
        except Exception as exc:  # noqa
            self.logi('瘦身扫描失败：%s' % exc, 'err')
            return
        self._slim_items = data['items']
        rows = []
        ov = data['overview']
        rows.append(['根分区 / 总览', '%d%%' % ov.get('percent', 0), ov.get('text', '')])
        for it in data['items']:
            rows.append([it['name'], it['size_text'], '%s ｜ %s' % (it['detail'], it['hint'])])
        self.set_rows(rows, '无法读取磁盘占用')
        self.logi('瘦身向导：%s' % ov.get('text', ''))
        for it in data['items']:
            if it['safe'] and it['size_bytes'] > 0:
                self.logi('  可清理：%s  %s' % (it['name'], it['size_text']), 'info')
        if ov.get('percent', 0) >= 90:
            self.logi('根分区使用率已达 %d%%，建议立即清理（先清日志 / APT 缓存 / 缩略图）' % ov['percent'], 'warn')

    def _analyze(self):
        home = os.path.expanduser('~')
        rc, out = core.sh("du -xh --max-depth=1 %s 2>/dev/null | sort -hr | head -20" % samba._q(home), 120)
        rows = []
        for line in out.splitlines():
            parts = line.split('\t')
            if len(parts) == 2:
                rows.append([parts[1], parts[0], '主目录一级'])
        self.set_rows(rows, '无法读取目录占用')
        self.logi('主目录：%s' % home)

    def _big(self):
        rc, out = core.sh("find %s -xdev -type f -size +100M -printf '%%s\\t%%p\\n' 2>/dev/null | sort -nr | head -20"
                          % samba._q(os.path.expanduser('~')), 180)
        rows = []
        for line in out.splitlines():
            parts = line.split('\t')
            if len(parts) == 2:
                rows.append([parts[1], core.human_size(parts[0]), '大于 100MB'])
        self.set_rows(rows, '没有超过 100MB 的文件')

    def _clean(self):
        if not self.ask('清理 ~/.cache、APT 缓存与旧日志（不影响个人文件）？'):
            return
        self.run('rm -rf ~/.cache/thumbnails/* 2>/dev/null; apt-get clean; '
                 'journalctl --vacuum-size=200M 2>&1 | tail -2', '清理缓存', True, 180)
        core.audit('清理缓存')
        self.refresh()

    def _clean_safe(self):
        if not self.ask('依次清理：systemd 日志（保留最近 200MB）、APT 软件包缓存、用户缩略图缓存。\n'
                        '三项都是可安全清理项，清理前后可用空间会记入「清理记录」。继续？'):
            return
        msgs = []
        for key in ('journal', 'apt', 'thumb'):
            ok, msg = maintenance.clean_item(key)
            self.logi(msg, 'ok' if ok else 'err')
            msgs.append(msg)
        core.audit('系统盘瘦身', '；'.join(msgs))
        self._slim()

    def _clean_kernel(self):
        running, old = maintenance._old_kernels()
        if not old:
            self.logi('当前只有运行中的内核 %s，没有旧内核可清理' % running, 'warn')
            return
        if not self.ask('将执行 apt-get autoremove --purge -y，移除旧内核：\n    %s\n\n'
                        '当前运行的内核 %s 不会受影响。继续？' % ('\n    '.join(old), running)):
            return
        ok, msg = maintenance.clean_item('oldkernels')
        core.audit('清理旧内核', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self._slim()

    def _clean_history(self):
        hist = maintenance.clean_history(30)
        rows = []
        for h in hist:
            rows.append([h.get('name', h.get('key', '')), core.human_size(h.get('freed', 0)),
                         '%s ｜ 清理后可用 %s' % (h.get('time', ''), core.human_size(h.get('avail_after', 0)))])
        self.set_rows(rows, '还没有清理记录\n点「清理日志 / APT / 缩略图」试一次')
        self.logi('清理记录 %d 条（保存在 %s）' % (len(hist), os.path.join(core.STATE_DIR, 'clean_history.jsonl')))

    def _migrate(self):
        dlg = MigrateDialog(self, self.mode)
        if dlg.exec_() != QDialog.Accepted:
            return
        src, dst = dlg.values()
        if not src or not dst:
            return
        if not self.ask('把 %s 迁移到 %s？\n操作会复制数据后建立符号链接，原目录保留为 .bak。' % (src, dst)):
            return
        cmd = ('mkdir -p %(dst)s && rsync -a %(src)s/ %(dst)s/ && mv %(src)s %(src)s.bak && '
               'ln -s %(dst)s %(src)s && echo 迁移完成' % {'src': samba._q(src), 'dst': samba._q(dst)})
        self.run(cmd, '迁移目录', True, 1800)
        core.audit('迁移用户目录', '%s -> %s' % (src, dst), True)


# ---------------------------------------------------------------- 运行库医生
class LibModule(BaseModule):
    key = 'lib'
    title = '运行库医生'
    subtitle = '扫描 ELF 可执行文件的动态库依赖，定位 “not found” 并给出修复命令'
    columns = ['文件', '缺失的库', '状态']
    widths = [400, 400]

    def build_actions(self):
        self.add_action('体检系统运行库', self._check, primary=True)
        self.add_action('扫描目录', self._scan_dir)
        self.add_action('修复（ldconfig/apt -f）', self._fix)
        self.add_stretch()
        self.add_action('查看 glibc', self._glibc)

    def refresh(self):
        self._check()

    def _check(self):
        rows = []
        rc, out = core.sh('ldd --version 2>/dev/null | head -1')
        rows.append(['glibc', out.strip(), '正常'])
        for lib, pkg in (('libstdc++.so.6', 'libstdc++6'), ('libgtk-3.so.0', 'libgtk-3-0'),
                         ('libQt5Core.so.5', 'libqt5core5a'), ('libcups.so.2', 'libcups2')):
            rc, out = core.sh('ldconfig -p 2>/dev/null | grep -c %s' % samba._q(lib))
            has = out.strip().isdigit() and int(out.strip()) > 0
            rows.append([lib, pkg, '已安装' if has else '缺失'])
        self.set_rows(rows, '无法读取运行库信息')

    def _scan_dir(self):
        d = QFileDialog.getExistingDirectory(self, '选择要扫描的目录', os.path.expanduser('~'))
        if not d:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        rows = []
        checked = 0
        try:
            for root, dirs, files in os.walk(d):
                for name in files:
                    path = os.path.join(root, name)
                    try:
                        if not os.access(path, os.X_OK) or os.path.isdir(path):
                            continue
                        with open(path, 'rb') as fp:
                            if fp.read(4) != b'\x7fELF':
                                continue
                    except Exception:
                        continue
                    checked += 1
                    rc, out = core.sh('ldd %s 2>/dev/null | grep "not found"' % samba._q(path), 20)
                    if out.strip():
                        missing = ', '.join(sorted(set(l.split('=>')[0].strip() for l in out.strip().splitlines())))
                        rows.append([path, missing, '缺少依赖'])
                    if checked > 120:
                        break
                if checked > 120:
                    break
        finally:
            QApplication.restoreOverrideCursor()
        self.set_rows(rows, '扫描了 %d 个可执行文件，未发现缺失依赖' % checked)
        self.logi('扫描完成：检查 %d 个 ELF 文件，%d 个存在问题' % (checked, len(rows)),
                  'ok' if not rows else 'warn')

    def _fix(self):
        if not self.ask('执行 ldconfig 刷新库缓存并尝试修复依赖（apt-get -f install）？'):
            return
        self.run('ldconfig; apt-get -f install -y 2>&1 | tail -5', '修复运行库', True, 600)
        core.audit('修复运行库')
        self._check()

    def _glibc(self):
        rc, out = core.sh('ldd --version 2>&1 | head -3')
        for line in out.strip().splitlines():
            self.logi(line)


# ---------------------------------------------------------------- 工具页
class ToolPage(BaseModule):
    def build_actions(self):
        pass


class HealthTool(ToolPage):
    key = 'tool_health'
    title = '一键体检'
    subtitle = '共享 / 打印 / 网络 / USB / 日志 串行自检 + 根目录空间分析（/ 与 /boot 使用率、inode、顶层目录、可回收空间）+ 登录环境 / 桌面与显示 / 激活状态（v1.5）'
    columns = ['检查项', '结果', '详情']
    widths = [300, 72]

    def build_actions(self):
        self.add_action('开始体检', self._run, primary=True)
        self.add_action('导出报告', self._export)
        self.add_action('根目录分析', self._root_analysis)
        self.add_action('修复登录环境', self._login_fix)
        self.add_action('处理 ~/.face', self._face_fix)
        self.add_stretch()
        self.add_action('刷新', self._run)

    def refresh(self):
        self._run()

    def _collect(self):
        items = []
        for it in samba.health_check():
            items.append([it['title'], {'ok': '正常', 'warn': '关注', 'err': '异常'}[it['level']], it['detail']])
        items.append(['系统启动耗时', '—', core.sh('systemd-analyze 2>/dev/null | head -1')[1].strip() or '未知'])
        items.append(['失败的服务', '—', (core.sh('systemctl --failed --no-pager 2>/dev/null | tail -n +2 | head -6')[1].strip() or '无')])
        items.append(['磁盘占用', '—', core.sh("df -h / | tail -1 | awk '{print $3\"/\"$2\" (\"$5\")\"}'")[1].strip()])
        items.append(['内存占用', '—', core.sh("free -h | awk 'NR==2{print $3\"/\"$2}'")[1].strip()])
        items.append(['USB 设备数', '—', core.sh('lsusb 2>/dev/null | wc -l')[1].strip()])
        items.append(['打印机数量', '—', str(len(samba.cups_printers()))])
        try:
            for it in deepops.health_extra():
                items.append([it['title'], {'ok': '正常', 'warn': '关注', 'err': '异常'}[it['level']], it['detail']])
        except Exception as exc:  # noqa
            items.append(['体检 2.0 扩展项', '关注', '采集失败：%s' % exc])
        self._items = items
        self.set_rows(items)

    def _run(self):
        self._collect()
        bad = len([r for r in self._items if r[1] in ('异常', '关注')])
        self.logi('体检完成，共 %d 项，其中 %d 项需关注（见上表）；可点「导出报告」存档或「修复登录环境」处理登录异常'
                  % (len(self._items), bad), 'ok' if bad == 0 else 'warn')

    def _root_analysis(self):
        """根目录完整分析：顶层目录占用 + 增长点 + 可回收空间，只读不改。"""
        self.logi('正在扫描根分区顶层目录，大磁盘可能需要 10~20 秒…', 'info')
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = deepops.root_analysis(full=True)
        except Exception as exc:  # noqa
            self.logi('根目录分析失败：%s' % exc, 'err')
            return
        finally:
            QApplication.restoreOverrideCursor()
        if not res.get('ok'):
            self.logi(res.get('summary', '根目录分析失败'), 'err')
            return
        core.audit('根目录分析', res.get('summary', ''), res.get('level') != 'err')
        self.logi(res.get('summary', ''), 'ok' if res.get('level') == 'ok' else 'warn')
        for risk in res.get('risks', []):
            self.logi('风险：%s' % risk, 'err' if res.get('level') == 'err' else 'warn')
        dlg = TextDialog(self, self.mode, '根目录空间分析', res.get('text', ''),
                         '只读分析，不会删除任何文件。需要清理请到「目录管家 → 系统盘瘦身向导」。')
        dlg.exec_()

    def _login_fix(self):
        if not self.ask('修复登录环境？\n\n会对当前登录用户执行：\n'
                        '· chown 恢复 ~/.config 属主为本人，权限改为 u+rwX\n'
                        '· 若缺少 ~/.Xauthority / ~/.ICEauthority 则创建并设为 600\n\n继续？'):
            return
        ok, msg = deepops.fix_health('login')
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self._collect()

    def _face_fix(self):
        if not self.ask('把损坏的 ~/.face（空文件或不可读）改名备份（~/.kylinops.bak-时间）并跳过它？\n'
                        '不会删除原文件，之后可在文件管理器里找回。继续？'):
            return
        ok, msg = deepops.fix_health('face')
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self._collect()

    def _export(self):
        rows = getattr(self, '_items', [])
        if not rows:
            return
        path, _ = QFileDialog.getSaveFileName(self, '导出体检报告',
                                              os.path.expanduser('~/体检报告-%s.md' % time.strftime('%Y%m%d')),
                                              'Markdown (*.md)')
        if not path:
            return
        lines = ['# 麒麟运管 · 一键体检报告', '', '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
                 '- 主机：%s（%s）' % (self.ctx.sys.hostname, self.ctx.sys.ip),
                 '- 系统：%s，内核 %s，%s' % (self.ctx.sys.os_name, self.ctx.sys.kernel, self.ctx.sys.arch),
                 '', '| 检查项 | 结果 | 详情 |', '| --- | --- | --- |']
        for r in rows:
            lines.append('| %s |' % ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ') for x in r))
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write('\n'.join(lines))
        core.audit('导出体检报告', path)
        self.logi('报告已导出：%s' % path, 'ok')


class TaskTool(ToolPage):
    key = 'tool_task'
    title = '任务中心'
    subtitle = '后台长任务进度与历史记录'
    columns = ['开始时间', '任务', '状态', '耗时', '备注']
    widths = [120, 260, 100, 90]

    def build_actions(self):
        self.add_action('刷新', self.refresh, primary=True)
        self.add_stretch()

    def build_extra(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(2000)

    def _tick(self):
        if self.isVisible() and self.ctx.tasks.running():
            self.refresh()

    def refresh(self):
        self.set_rows(self.ctx.tasks.rows(), '还没有执行过后台任务')


class AuditTool(ToolPage):
    key = 'tool_audit'
    title = '操作审计'
    subtitle = '所有写操作留痕：时间 / 操作人 / 动作 / 对象 / 是否成功 / 风险等级'
    columns = ['时间', '操作人', '动作', '对象', '风险', '结果']
    widths = [150, 110, 150, 220, 70]

    def build_actions(self):
        self.add_action('刷新', self.refresh, primary=True)
        self.add_action('仅看高风险', self._high)
        self.add_stretch()
        self.add_action('导出 CSV', self._export)

    def refresh(self):
        rows = []
        for it in core.read_audit()[-400:][::-1]:
            rows.append([it.get('time', ''), it.get('user', ''), it.get('action', ''),
                         it.get('target', '') or (it.get('detail', '') or '')[:40],
                         it.get('risk', ''), '成功' if it.get('ok') else '失败'])
        self.set_rows(rows, '还没有操作记录\n在共享管家里的任何写操作都会自动留痕')

    def _high(self):
        rows = []
        for it in core.read_audit()[-600:][::-1]:
            if it.get('risk') == '高':
                rows.append([it.get('time', ''), it.get('user', ''), it.get('action', ''),
                             it.get('target', ''), it.get('risk', ''), '成功' if it.get('ok') else '失败'])
        self.set_rows(rows, '没有高风险操作记录')

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, '导出审计记录',
                                              os.path.expanduser('~/操作审计-%s.csv' % time.strftime('%Y%m%d')),
                                              'CSV (*.csv)')
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8-sig') as fp:
                fp.write('时间,操作人,动作,对象,风险,结果\n')
                for it in core.read_audit():
                    fp.write('%s,%s,%s,"%s",%s,%s\n' % (
                        it.get('time', ''), it.get('user', ''), it.get('action', ''),
                        (it.get('target', '') or it.get('detail', '')).replace('"', "'"),
                        it.get('risk', ''), '成功' if it.get('ok') else '失败'))
            self.logi('已导出：%s' % path, 'ok')
        except Exception as exc:  # noqa
            self.logi('导出失败：%s' % exc, 'err')


class ExportTool(ToolPage):
    key = 'tool_export'
    title = '配置导入导出'
    subtitle = '把收藏、共享快照、hosts、审计记录打包成方案，便于批量部署与迁移'
    columns = ['方案文件', '大小', '时间']
    widths = [460, 100]

    def build_actions(self):
        self.add_action('导出配置包', self._export, primary=True)
        self.add_action('导入配置包', self._import)
        self.add_stretch()
        self.add_action('打开目录', self._open)
        self.add_action('刷新', self.refresh)

    def _dir(self):
        d = os.path.join(core.STATE_DIR, 'packages')
        core.ensure_dir(d)
        return d

    def refresh(self):
        rows = []
        d = self._dir()
        if os.path.isdir(d):
            for name in sorted(os.listdir(d), reverse=True):
                if not name.endswith('.tar.gz'):
                    continue
                p = os.path.join(d, name)
                st = os.stat(p)
                rows.append([p, core.human_size(st.st_size),
                             time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))])
        self.set_rows(rows, '还没有导出过配置包')

    def _export(self):
        d = self._dir()
        stage = os.path.join(d, '_stage')
        core.sh('rm -rf %s' % stage)
        core.ensure_dir(stage)
        try:
            import json
            with open(os.path.join(stage, 'config.json'), 'w', encoding='utf-8') as fp:
                json.dump(self.ctx.config, fp, ensure_ascii=False, indent=2)
            core.sh('cp /etc/samba/smb.conf %s/smb.conf 2>/dev/null; cp /etc/hosts %s/hosts 2>/dev/null'
                    % (stage, stage))
            qs = samba._q(stage)
            core.sh('dpkg --get-selections 2>/dev/null | grep -v deinstall > %s/packages.txt; '
                    'getstatus 2>/dev/null > %s/kysec.txt; '
                    'nmcli -t con show > %s/nmcli.txt 2>/dev/null; '
                    'getent passwd > %s/users.txt 2>/dev/null; '
                    'systemctl list-unit-files --state=enabled --no-pager > %s/services-enabled.txt 2>/dev/null; '
                    'getent group sudo > %s/sudo-members.txt 2>/dev/null' % (qs, qs, qs, qs, qs, qs))
            with open(os.path.join(stage, 'audit.jsonl'), 'w', encoding='utf-8') as fp:
                for it in core.read_audit(300):
                    fp.write(json.dumps(it, ensure_ascii=False) + '\n')
            with open(os.path.join(stage, 'info.txt'), 'w', encoding='utf-8') as fp:
                fp.write('主机：%s\n系统：%s\n内核：%s\n导出时间：%s\n'
                         % (self.ctx.sys.hostname, self.ctx.sys.os_name, self.ctx.sys.kernel,
                            time.strftime('%Y-%m-%d %H:%M:%S')))
            name = 'kylinops-%s-%s.tar.gz' % (self.ctx.sys.hostname, time.strftime('%Y%m%d-%H%M%S'))
            path = os.path.join(d, name)
            core.sh('tar -czf %s -C %s . ' % (samba._q(path), samba._q(stage)))
            core.sh('rm -rf %s' % stage)
            core.audit('导出配置包', path)
            self.logi('配置包已导出：%s' % path, 'ok')
        except Exception as exc:  # noqa
            self.logi('导出失败：%s' % exc, 'err')
        self.refresh()

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择配置包', self._dir(), '压缩包 (*.tar.gz)')
        if not path:
            return
        if not self.ask('导入配置包只会恢复「收藏与界面偏好」，不会覆盖共享配置（避免误伤线上共享）。继续？'):
            return
        tmp = '/tmp/kylinops-import'
        core.sh('rm -rf %s; mkdir -p %s; tar -xzf %s -C %s' % (tmp, tmp, samba._q(path), tmp))
        try:
            import json
            with open(os.path.join(tmp, 'config.json'), 'r', encoding='utf-8') as fp:
                cfg = json.load(fp)
            self.ctx.config.update(cfg)
            core.save_config(self.ctx.config)
            self.logi('配置已导入（收藏、偏好）', 'ok')
            core.audit('导入配置包', path)
        except Exception as exc:  # noqa
            self.logi('导入失败：%s' % exc, 'err')

    def _open(self):
        core.open_in_file_manager(self._dir())


# ---------------------------------------------------------------- 小对话框
class TextDialog(BaseDialog):
    def __init__(self, parent, mode, title, text, hint='', ok_text='保存', with_cancel=True):
        super(TextDialog, self).__init__(parent, title, mode, 560, 420)
        if hint:
            lb = QLabel(hint)
            lb.setObjectName('SubTitle')
            lb.setWordWrap(True)
            self.root.addWidget(lb)
        self.edit = QPlainTextEdit(text)
        self.edit.setMinimumHeight(240)
        self.root.addWidget(self.edit, 1)
        btn = self.add_buttons(ok_text, with_cancel)
        btn.clicked.connect(self.accept)

    def text(self):
        return self.edit.toPlainText()


class MigrateDialog(BaseDialog):
    def __init__(self, parent, mode):
        super(MigrateDialog, self).__init__(parent, '迁移用户目录', mode, 520, 250)
        note = QLabel('把主目录下的某个大目录（如下载、视频）迁移到其它磁盘，原位置保留符号链接，使用习惯不变。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        self.root.addWidget(note)
        form = QFormLayout()
        self.src = QLineEdit(os.path.expanduser('~/下载'))
        self.src.setObjectName('Plain')
        self.dst = QLineEdit('/data/%s' % os.environ.get('USER', 'user'))
        self.dst.setObjectName('Plain')
        form.addRow('源目录', self.src)
        form.addRow('目标目录', self.dst)
        self.root.addLayout(form)
        self.root.addStretch(1)
        self.add_buttons('开始迁移')

    def values(self):
        return self.src.text().strip(), self.dst.text().strip()


class TeachDialog(BaseDialog):
    """「教它一条」：把运维经验写进本地知识库。"""

    def __init__(self, parent, mode):
        super(TeachDialog, self).__init__(parent, '教它一条 · 自定义知识', mode, 600, 500)
        note = QLabel('写下你遇到的问题和解决办法，会保存在本地知识库（STATE_DIR/qa.json），\n'
                      '下次搜索或「随机一条」即可命中；也可以附一条可执行的排查命令。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        self.root.addWidget(note)
        form = QFormLayout()
        self.q = QLineEdit()
        self.q.setObjectName('Plain')
        self.q.setPlaceholderText('例如：麒麟上打印机脱机怎么恢复？')
        self.a = QPlainTextEdit()
        self.a.setPlaceholderText('例如：1) lpstat -p 看队列；2) cupsenable 打印机名；3) systemctl restart cups')
        self.a.setMinimumHeight(130)
        self.tags = QLineEdit()
        self.tags.setObjectName('Plain')
        self.tags.setPlaceholderText('搜索用关键词，空格分隔，例如：打印机 脱机 cups')
        self.cmd = QLineEdit()
        self.cmd.setObjectName('Plain')
        self.cmd.setPlaceholderText('可选：一条安全命令，例如 lpstat -p -d')
        form.addRow('问题', self.q)
        form.addRow('答案', self.a)
        form.addRow('关键词', self.tags)
        form.addRow('命令(可选)', self.cmd)
        self.root.addLayout(form)
        self.root.addStretch(1)
        self.add_buttons('记住了')

    def values(self):
        return (self.q.text().strip(), self.a.toPlainText().strip(),
                self.tags.text().strip(), self.cmd.text().strip())
