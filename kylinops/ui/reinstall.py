# -*- coding: utf-8 -*-
"""重装搬家的界面（v2.6）：把「重装系统前备份、重装后还原」做成小白能照着点的三步。

第一步：扫描 —— 表格里逐行列出「位置（详细路径）」「这是什么」「多大」「要不要备份」，
        点中某一行，下方用大白话解释：这里存的是什么、不备份会怎样、还原时怎么处理。
第二步：备份 —— 选 U 盘 → 先看清单和空间够不够 → 开始备份（可先演练）。
第三步：还原 —— 重装完系统后，选中备份文件夹，逐项写回新系统。
"""

import os
import time

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QFrame,
                             QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout,
                             QWidget)

from .. import core, reinstall
from ..theme import c
from .dialogs import BaseDialog
from .modules import BaseModule, TextDialog
from .widgets import fit_button

LEVEL_TONE = {'必备份': 'danger', '建议备份': 'accent', '可选': 'info', '不用备份': 'text3'}


class RestoreDialog(BaseDialog):
    """重装后还原的确认框：列出每一项"会还原到哪"，逐项可取消。"""

    def __init__(self, parent, mode, bdir, rows):
        super(RestoreDialog, self).__init__(parent, '把备份还原到这台电脑', mode, 900, 620)
        self.bdir = bdir
        self.rows = rows
        self.choice = []

        tip = QLabel('下面每一行都会在<b>这台电脑</b>上执行。不想还原的把左边勾去掉。<br>'
                     '写回系统配置时，会先把这台电脑上的原文件另存到备份目录的 '
                     '<code>_还原前原文件/</code> 里，出问题可以退回去。')
        tip.setWordWrap(True)
        tip.setObjectName('SubTitle')
        self.root.addWidget(tip)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['还原?', '备份里的项目', '会还原到哪 / 做什么', '大小'])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(1, 260)
        self.table.setColumnWidth(2, 420)
        self.root.addWidget(self.table, 1)

        self._filling = True
        self.table.setRowCount(len(rows))
        for r, e in enumerate(rows):
            it = QTableWidgetItem('')
            ok = not (e.get('skipped') or '不自动' in e.get('action', '') or '只读' in e.get('action', ''))
            it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if ok else Qt.Unchecked)
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, QTableWidgetItem(e['name']))
            self.table.setItem(r, 2, QTableWidgetItem(e.get('action', '')))
            self.table.setItem(r, 3, QTableWidgetItem(e.get('size_text', '') or ''))
        self._filling = False

        self.dry = QCheckBox('先演练一次（只检查、不写入任何文件）')
        self.dry.setChecked(False)
        self.root.addWidget(self.dry)

        bar = QHBoxLayout()
        bar.addStretch(1)
        b_cancel = QPushButton('取消')
        b_cancel.clicked.connect(self.reject)
        fit_button(b_cancel)
        b_ok = QPushButton('开始还原')
        b_ok.setObjectName('Primary')
        b_ok.clicked.connect(self._ok)
        fit_button(b_ok)
        bar.addWidget(b_cancel)
        bar.addWidget(b_ok)
        self.root.addLayout(bar)

    def _ok(self):
        picked = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                picked.append(self.rows[r]['id'])
        if not picked:
            QMessageBox.information(self, '还没选', '一个项目都没勾选，没什么可还原的。')
            return
        self.choice = picked
        self.dry_run = self.dry.isChecked()
        self.accept()


class ReinstallModule(BaseModule):
    key = 'reinstall'
    title = '重装搬家'
    subtitle = '重装系统怕丢东西？这里把「该留的」逐项列出来：先看清是什么 → 备份到 U 盘 → 重装后搬回来'
    columns = ['备份?', '#', '位置（详细路径）', '这是什么', '大小', '要不要备份']
    widths = [62, 40, 330, 400, 90, 96]

    def __init__(self, ctx, parent=None):
        self.rows = []
        self.selected = set()
        self.target = ''
        self._last_dir = ''
        self._dry = False
        self._filling = False
        self._scan_done = False
        self._prog = {'i': 0, 'n': 0, 'name': ''}
        super(ReinstallModule, self).__init__(ctx, parent)

    # ---------------------------------------------------------------- 顶部与详情
    def build_actions(self):
        self.add_action('① 扫描这台电脑', self.do_scan, primary=True)
        self.add_action('② 选择备份位置', self.choose_target)
        self.btn_dry = self.add_action('演练模式：关', self.toggle_dry)
        self.add_action('③ 开始备份', self.do_backup, primary=True)
        self.add_action('④ 校验备份', self.do_verify)
        self.add_action('⑤ 重装后还原', self.do_restore)
        self.add_action('打开备份文件夹', self.open_dir)
        self.add_action('看这份备份的说明', self.open_guide)

    def build_extra(self):
        # 顶部三步说明
        banner = QFrame()
        banner.setObjectName('Panel')
        bv = QVBoxLayout(banner)
        bv.setContentsMargins(14, 12, 14, 12)
        bv.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.step_labels = []
        for i, (num, txt) in enumerate([('1', '看清这台电脑：要备份什么'),
                                        ('2', '备份到 U 盘（重装前）'),
                                        ('3', '搬回新系统（重装后）')]):
            lab = QLabel('<b>%s</b>　%s' % (num, txt))
            lab.setWordWrap(True)
            lab.setObjectName('StepBadge')
            lab.setStyleSheet('padding:6px 10px; border-radius:6px; background:%s; color:%s;'
                              % (c(self.mode, 'select'), c(self.mode, 'text')))
            row.addWidget(lab, 1)
            self.step_labels.append(lab)
        bv.addLayout(row)

        self.hint = QLabel('先点「① 扫描这台电脑」，它会把整台机器上值得备份的目录逐行列清楚'
                           '（每行都写明「这是什么」和「不备份会怎样」）。')
        self.hint.setWordWrap(True)
        self.hint.setObjectName('SubTitle')
        bv.addWidget(self.hint)

        self.target_label = QLabel('备份位置：<b>还没选</b>（插上 U 盘后点「② 选择备份位置」）')
        self.target_label.setWordWrap(True)
        bv.addWidget(self.target_label)
        self.content_lay.insertWidget(0, banner)

        # 详情面板
        self.detail = QTextBrowser()
        self.detail.setObjectName('Panel')
        self.detail.setMinimumHeight(132)
        self.detail.setMaximumHeight(210)
        self.detail.setHtml(self._detail_html(None))
        self.content_lay.insertWidget(2, self.detail)

        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.itemChanged.connect(self._on_check)

    # ---------------------------------------------------------------- 工具方法
    def _set_step(self, n, text=''):
        for i, lab in enumerate(getattr(self, 'step_labels', [])):
            active = (i == n - 1)
            lab.setStyleSheet('padding:6px 10px; border-radius:6px; background:%s; color:%s;%s'
                              % (c(self.mode, 'accent') if active else c(self.mode, 'select'),
                                 '#FFFFFF' if active else c(self.mode, 'text'),
                                 ' font-weight:600;' if active else ''))
        if text:
            self.hint.setText(text)

    def _target_text(self):
        if not self.target:
            return '备份位置：<b>还没选</b>（插上 U 盘后点「② 选择备份位置」）'
        free = reinstall.disk_free(self.target)
        ok = '可用 %s' % core.human_size(free)
        tips = reinstall.guess_targets()
        more = ('　（检测到可写的移动盘/分区：%s）' % '、'.join(tips[:3])) if tips else ''
        return '备份位置：<b>%s</b>　%s%s' % (self.target, ok, more)

    def _detail_html(self, row):
        if not row:
            return ('<div style="font-family:sans-serif;font-size:13px;color:%s">'
                    '<b>这里是「这一行到底是什么」的解释区。</b><br>'
                    '点表格里的任意一行，这里会告诉你：<br>'
                    '· 这些文件的<b>完整路径</b>（一个不省略）<br>'
                    '· 它<b>是什么</b>、为什么值得带走<br>'
                    '· <b>不备份会怎样</b><br>'
                    '· 重装后<b>怎么还原</b>、还原后会看到什么效果'
                    '</div>' % c(self.mode, 'text2'))
        paths = row.get('real_paths') or []
        plist = ''.join('<li style="margin:2px 0"><code>%s</code></li>' % p for p in paths[:12])
        if not paths and row.get('mode') == 'text':
            plist = '<li>（不需要具体文件：这一项是现场生成的文本）</li>'
        if not paths and row.get('mode') == 'info':
            plist = '<li>（说明用）</li>'
        tone = c(self.mode, LEVEL_TONE.get(row['level'], 'text2'))
        return ('<div style="font-family:sans-serif;font-size:13px;color:%s">'
                '<div style="font-size:15px"><b>%s</b>　'
                '<span style="color:%s">%s</span>　<span style="color:%s">%s%s</span></div>'
                '<div style="margin-top:6px"><b>位置：</b><ul style="margin:2px 0 6px 18px">%s</ul></div>'
                '<div><b>这是什么：</b>%s</div>'
                '<div style="margin-top:4px"><b>不备份会怎样：</b>%s</div>'
                '<div style="margin-top:4px"><b>重装后怎么还原：</b>%s</div>'
                '</div>'
                % (c(self.mode, 'text'), row['name'], tone, row['level'],
                   c(self.mode, 'text3'), row.get('size_text', ''), '',
                   plist, row.get('why', ''), row.get('after', ''), row.get('restore', '')))

    # ---------------------------------------------------------------- 扫描
    def do_scan(self):
        from PyQt5.QtWidgets import QApplication
        if not core.is_root():
            self.logi('提示：现在不是管理员权限。扫描能看全，但备份 /etc 里的系统文件需要管理员权限，'
                      '建议关掉后用「以管理员身份启动」。', 'warn')
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.logi('开始扫描：正在统计每个目录的大小和文件数（大目录需要几秒）…')
        try:
            def prog(i, n, name):
                if name:
                    self.hint.setText('正在统计（%d/%d）：%s' % (i, n, name))
            rows = reinstall.scan(progress=prog)
        finally:
            QApplication.restoreOverrideCursor()
        self.rows = rows
        self._scan_done = True
        # 默认勾选：必备份 + 建议备份
        self.selected = set(r['id'] for r in rows if r['level'] in ('必备份', '建议备份')
                            and (r.get('exists') or r.get('mode') == 'text'))
        self._fill()
        need = sum(r.get('size') or 0 for r in rows
                   if r['id'] in self.selected and r['mode'] != 'info')
        ess = sum(r.get('size') or 0 for r in rows
                  if r['level'] == '必备份' and r['mode'] != 'info')
        self.logi('扫描完成：共 %d 项，默认勾选 %d 项，合计约 %s（其中"必备份"约 %s）'
                  % (len(rows), len(self.selected), core.human_size(need), core.human_size(ess)), 'ok')
        miss = [r['name'] for r in rows if r['level'] != '不用备份'
                and not r.get('exists') and r['mode'] != 'text']
        if miss:
            self.logi('这台机器上没找到（已跳过）：%s' % '、'.join(miss[:6]), 'warn')
        self._set_step(1, '看下面的表格：每一行就是一个"要不要带走"的东西。'
                          '点中某一行，下方会解释它到底是什么、不备份会怎样。'
                          '默认已经帮你勾好"必备份"和"建议备份"，看不懂的先别动。')
        self._show_detail(0)

    def _fill(self):
        self._filling = True
        self.table.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            it = QTableWidgetItem('')
            it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if row['id'] in self.selected else Qt.Unchecked)
            it.setToolTip('勾上＝这一项会被备份到 U 盘')
            self.table.setItem(r, 0, it)

            idx = QTableWidgetItem(str(r + 1))
            idx.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, 1, idx)

            paths = row.get('real_paths') or []
            if row.get('mode') == 'text':
                ptext = '（现场生成文本，不读具体文件）'
            elif not paths:
                ptext = '（这台机器上没有）'
            else:
                ptext = paths[0] + ('　等 %d 处' % len(paths) if len(paths) > 1 else '')
            pitem = QTableWidgetItem(ptext)
            pitem.setToolTip('\n'.join(paths) if paths else ptext)
            pitem.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, 2, pitem)

            for col, val in ((3, row['name']), (4, row.get('size_text', '—')),
                             (5, row['level'])):
                item = QTableWidgetItem(val)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                item.setToolTip(val)
                if col == 5:
                    from PyQt5.QtGui import QColor
                    item.setForeground(QColor(c(self.mode, LEVEL_TONE.get(val, 'text2'))))
                self.table.setItem(r, col, item)
        self._filling = False
        if hasattr(self, 'table_card'):
            self.table_card.fit_rows()
            if self.rows:
                self.table_card.hide_empty()
            else:
                self.table_card.show_empty('还没扫描\n点左上角「① 扫描这台电脑」')

    def _on_check(self, item):
        if self._filling or item.column() != 0:
            return
        row = self.rows[item.row()]
        if item.checkState() == Qt.Checked:
            self.selected.add(row['id'])
        else:
            self.selected.discard(row['id'])
        need = sum(x.get('size') or 0 for x in self.rows
                   if x['id'] in self.selected and x['mode'] != 'info')
        self.hint.setText('已勾选 %d 项，合计约 %s。确认没问题就点「③ 开始备份」。'
                          % (len(self.selected), core.human_size(need)))

    def _on_select(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            self._show_detail(r)

    def _show_detail(self, r):
        if 0 <= r < len(self.rows):
            self.detail.setHtml(self._detail_html(self.rows[r]))

    # ---------------------------------------------------------------- 目标
    def toggle_dry(self):
        self._dry = not self._dry
        self.btn_dry.setText('演练模式：%s' % ('开' if self._dry else '关'))
        self.logi('演练模式已%s。%s' % ('打开' if self._dry else '关闭',
                                      '（演练＝只统计、只算大小，一个文件都不会写）' if self._dry
                                      else '（正式模式＝真的复制文件到 U 盘）'), 'info')

    def choose_target(self):
        tips = reinstall.guess_targets()
        start = tips[0] if tips else '/media'
        path = QFileDialog.getExistingDirectory(self, '选择备份位置（建议选 U 盘）', start)
        if not path:
            return
        if path.startswith(('/proc', '/sys', '/dev', '/')):
            if path.count('/') <= 1:
                QMessageBox.warning(self, '这个位置不合适',
                                    '不要把备份放在系统盘根目录：重装系统时整个系统盘会被清空，备份也会跟着没。\n'
                                    '请插上 U 盘或移动硬盘，选它下面的文件夹。')
                return
        free = reinstall.disk_free(path)
        self.target = path
        self.target_label.setText(self._target_text())
        self.logi('备份位置：%s（可用 %s）' % (path, core.human_size(free)), 'ok')
        self._set_step(2, '备份位置已选好。接下来点「③ 开始备份」——'
                          '我会先弹出"要备份什么、一共多大、U 盘够不够"，你确认了才真的开始抄。')

    # ---------------------------------------------------------------- 备份
    def do_backup(self):
        if not self.rows:
            QMessageBox.information(self, '先扫描', '还没扫描这台电脑。请先点「① 扫描这台电脑」。')
            return
        if not self.selected:
            QMessageBox.information(self, '还没选', '一个项目都没勾选。至少勾上「必备份」那几项。')
            return
        if not self.target:
            self.choose_target()
            if not self.target:
                return
        p = reinstall.plan(self.rows, self.selected, self.target)
        lines = []
        for r in p['items']:
            lines.append('· %s（%s）' % (r['name'], r.get('size_text', '—')))
        head = ('要备份到：%s\n要备份的项目：%d 项，合计约 %s\nU 盘可用空间：%s\n\n%s\n\n'
                % (p['target'], p['count'], p['size_text'], p['free_text'],
                   '\n'.join(lines[:14]) + ('\n…… 还有 %d 项' % (len(lines) - 14) if len(lines) > 14 else '')))
        tail = ('\n\n这是演练：不会写任何文件，只统计。要继续吗？' if self._dry else
                '\n\n开始后会新建一个「麒麟重装备份_时间」文件夹，把上面这些整份抄进去。'
                '\n过程中请不要拔 U 盘。继续吗？')
        if not self.ask(head + tail, '确认备份清单'):
            return

        self._prog = {'i': 0, 'n': max(1, p['count']), 'name': ''}
        self.logi('已开始%s：%d 项 → %s' % ('演练' if self._dry else '备份', p['count'], p['target']))
        rows = self.rows
        sel = set(self.selected)
        target = self.target
        dry = self._dry

        def job():
            return reinstall.backup(rows, sel, target, dry_run=dry,
                                    progress=lambda i, n, name: self._prog.update({'i': i, 'n': n, 'name': name}),
                                    log=lambda msg, lvl: self._prog.setdefault('logs', []).append((msg, lvl)))

        task = self.ctx.tasks.submit('重装搬家：%s' % ('演练' if dry else '备份'), job)

        def poll():
            if task.state in ('queued', 'running'):
                self.hint.setText('正在进行（%d/%d）：%s'
                                  % (self._prog['i'], self._prog['n'], self._prog['name']))
                QTimer.singleShot(400, poll)
                return
            if task.state == 'failed' or not task.result:
                self.logi('备份任务失败：%s' % (task.error or '未知错误'), 'err')
                return
            rep = task.result
            for msg, lvl in (self._prog.get('logs') or []):
                self.logi(msg, lvl)
            if not rep.get('ok') and rep.get('msg'):
                self.logi(rep['msg'], 'err')
                QMessageBox.warning(self, '没能开始', rep['msg'])
                return
            if rep.get('dry_run'):
                QMessageBox.information(self, '演练完成',
                                        '演练结果：\n要备份 %d 项，合计约 %s。\nU 盘可用 %s。\n\n'
                                        '没有写入任何文件。想真备份就把「演练模式」关掉，再点一次「③ 开始备份」。'
                                        % (rep['items'], rep['need_text'], rep['free_text']))
                return
            self._last_dir = rep['dir']
            core.audit('重装搬家-备份', '备份到 %s（%d 项）' % (rep['dir'], rep['items']), rep['ok'])
            self._set_step(2, '备份已生成：%s　下一步请点「④ 校验备份」，确认每个文件都完好。'
                              % rep['dir'])
            msg = ('备份完成！\n\n位置：%s\n项目：%d 项　原始文件：%d 个　大小：%s\n失败：%d 项\n\n'
                   '接下来请务必做这 3 件事：\n'
                   '1. 点「④ 校验备份」，看到"全部文件校验通过"才算真成功；\n'
                   '2. 打开备份里的 01_激活与授权 文件夹，把系统版本/序列号抄下来；\n'
                   '3. 在桌面右下角安全弹出 U 盘，再拔。直接拔可能让文件损坏。\n\n'
                   '重装完成后，回到这里点「⑤ 重装后还原」。'
                   % (rep['dir'], rep['items'], rep['files'], core.human_size(rep['bytes']),
                      len(rep['failed'])))
            if rep['failed']:
                QMessageBox.warning(self, '备份完成，但有失败项',
                                    msg + '\n\n失败明细见下方日志，常见原因是没权限或文件被占用。')
            else:
                QMessageBox.information(self, '备份完成', msg)

        QTimer.singleShot(400, poll)

    # ---------------------------------------------------------------- 校验
    def _ask_dir(self, title):
        start = self._last_dir or self.target or '/media'
        return QFileDialog.getExistingDirectory(self, title, start)

    def do_verify(self):
        bdir = self._last_dir
        if not bdir or not os.path.isdir(bdir):
            bdir = self._ask_dir('选择要校验的备份文件夹（里面应有 备份清单.json）')
            if not bdir:
                return
        if not os.path.isfile(os.path.join(bdir, reinstall.MANIFEST)):
            QMessageBox.warning(self, '不像是备份文件夹',
                                '这个文件夹里没有 %s，不是本工具做的备份。' % reinstall.MANIFEST)
            return
        ok, detail = reinstall.verify(bdir)
        text = '\n'.join('%s %s' % ('✔' if lvl == 'ok' else '✘', msg) for msg, lvl in detail[:200])
        TextDialog(self, self.mode, '备份校验结果', text).exec_()
        if ok:
            self.logi('校验通过：备份里每个文件都和记录一致', 'ok')
            self._set_step(2, '校验通过 ✔ 现在可以安全弹出 U 盘了。'
                              '重装系统时别格式化 U 盘，装完再插回来点「⑤ 重装后还原」。')
            QMessageBox.information(self, '校验通过',
                                    '全部文件校验通过。\n\n现在可以：\n'
                                    '1) 安全弹出 U 盘（桌面右下角 U 盘图标 → 弹出）\n'
                                    '2) 开始重装系统\n'
                                    '3) 装完回到这里点「⑤ 重装后还原」')
        else:
            self.logi('校验发现问题，详见对话框。建议重新备份一次。', 'err')

    # ---------------------------------------------------------------- 还原
    def do_restore(self):
        bdir = self._last_dir
        if not bdir or not os.path.isdir(bdir):
            bdir = self._ask_dir('选择备份文件夹（重装前拷到 U 盘里的那个）')
        else:
            bdir = self._ask_dir('选择备份文件夹（默认上次备份的那个）')
        if not bdir:
            return
        if not os.path.isfile(os.path.join(bdir, reinstall.MANIFEST)):
            QMessageBox.warning(self, '这个文件夹不是备份文件夹',
                                '里面没有 %s。\n\n请选 U 盘里的「麒麟重装备份_日期时间」文件夹\n'
                                '（备份时工具自动建的那个，里面有 00_先读我-重装指南.md）。'
                                % reinstall.MANIFEST)
            return
        rows = reinstall.restore_plan(bdir)
        if not rows:
            QMessageBox.warning(self, '备份清单是空的',
                                '读到了 %s，但里面没有可还原的项目。\n建议重新做一次备份。'
                                % reinstall.MANIFEST)
            return
        if not core.is_root():
            QMessageBox.warning(self, '需要管理员身份',
                                '还原要把文件写回系统目录（/etc 等），必须用管理员身份运行本程序。\n'
                                '请关闭本程序后点「以管理员身份启动」再试。')
            return
        dlg = RestoreDialog(self, self.mode, bdir, rows)
        if dlg.exec_() != QDialog.Accepted:
            return
        ids = dlg.choice
        dry = getattr(dlg, 'dry_run', False)
        self.logi('开始%s还原：%s（%d 项）' % ('演练' if dry else '', bdir, len(ids)))
        self._prog = {'i': 0, 'n': max(1, len(ids)), 'name': '', 'logs': []}

        def job():
            return reinstall.restore(bdir, ids, dry_run=dry,
                                     progress=lambda i, n, name: self._prog.update({'i': i, 'n': n, 'name': name}),
                                     log=lambda msg, lvl: self._prog.setdefault('logs', []).append((msg, lvl)))

        task = self.ctx.tasks.submit('重装搬家：还原', job)

        def poll():
            if task.state in ('queued', 'running'):
                self.hint.setText('正在还原（%d/%d）：%s'
                                  % (self._prog['i'], self._prog['n'], self._prog['name']))
                QTimer.singleShot(400, poll)
                return
            rep = task.result if task.state == 'done' else {'ok': False, 'msg': task.error or '未知错误',
                                                            'failed': [], 'done': 0, 'skipped': []}
            for msg, lvl in (self._prog.get('logs') or []):
                self.logi(msg, lvl)
            core.audit('重装搬家-还原', '从 %s 还原 %d 项' % (bdir, len(ids)), rep.get('ok', False))
            if dry:
                QMessageBox.information(self, '演练完成',
                                        '演练：将还原 %d 项，没有写入任何文件。\n'
                                        '确认没问题就把「先演练」的勾去掉，再点一次还原。' % len(ids))
                return
            msg = ('还原结果\n\n成功：%d 项\n失败：%d 项\n跳过（只读清单）：%d 项\n'
                   % (rep.get('done', 0), len(rep.get('failed') or []), len(rep.get('skipped') or [])))
            if rep.get('failed'):
                msg += '\n失败明细：\n· ' + '\n· '.join(rep['failed'][:8])
            msg += '\n\n建议现在重启一次电脑，让配置和网络生效。'
            if rep.get('ok') or rep.get('done'):
                self._set_step(3, '还原完成。建议重启后检查：Wi-Fi 能否连、打印机在不在、'
                                  '文档是否都回来了。')
                QMessageBox.information(self, '还原完成', msg)
            else:
                QMessageBox.warning(self, '还原结束（有失败）', msg)

        QTimer.singleShot(400, poll)

    # ---------------------------------------------------------------- 打开
    def open_dir(self):
        path = self._last_dir or self.target
        if not path:
            QMessageBox.information(self, '还没有备份', '还没有备份过，也没有选备份位置。')
            return
        ok, msg = core.open_in_file_manager(path)
        self.logi(msg if ok else '打开失败：%s' % msg, 'ok' if ok else 'err')

    def open_guide(self):
        path = os.path.join(self._last_dir, reinstall.GUIDE) if self._last_dir else ''
        if not path or not os.path.isfile(path):
            QMessageBox.information(self, '还没有说明文件',
                                    '说明文件是在备份时自动生成的（%s）。\n先完成一次备份就能看到。'
                                    % reinstall.GUIDE)
            return
        rc, out = core.run_as_user('xdg-open %s >/dev/null 2>&1 &' % core._quote(path))
        if rc != 0:
            text = core.read_file(path)
            TextDialog(self, self.mode, '重装指南（%s）' % reinstall.GUIDE, text).exec_()

    def refresh(self):
        # 小白友好：如果系统里只挂了一个可写的移动盘/分区，自动选中它，省掉"选路径"这一步
        if not self.target:
            tips = reinstall.guess_targets()
            if len(tips) == 1:
                self.target = tips[0]
                self.logi('已自动找到可写的移动盘/分区：%s（想换位置点「② 选择备份位置」）' % self.target, 'ok')
        self.target_label.setText(self._target_text())
