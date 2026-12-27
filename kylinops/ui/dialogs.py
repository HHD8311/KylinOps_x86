# -*- coding: utf-8 -*-
"""对话框：新建/编辑共享、Samba 用户管理、在线会话、映射网络驱动器、系统体检。"""

import os

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                             QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMessageBox, QPushButton, QRadioButton, QScrollArea,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import core, samba
from .. import icons
from ..theme import c
from .widgets import FlowLayout, fit_button


def _table(cols, mode):
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setDefaultSectionSize(36)
    t.horizontalHeader().setHighlightSections(False)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    return t


class BaseDialog(QDialog):
    def __init__(self, parent, title, mode, width=520, height=320):
        super(BaseDialog, self).__init__(parent)
        self.mode = mode
        self.setWindowTitle(title)
        self.setStyleSheet(parent.styleSheet() if parent else '')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # 内容放进滚动区：高缩放倍率下逻辑屏幕变矮（可能只有 500px 高），
        # 原先 600/650px 高的对话框会超出屏幕，现在自动限高并可滚动查看
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName('DialogScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.body = QWidget()
        self.body.setObjectName('DialogBody')
        self.scroll.setWidget(self.body)
        outer.addWidget(self.scroll)
        self.root = QVBoxLayout(self.body)
        self.root.setContentsMargins(18, 16, 18, 16)
        self.root.setSpacing(12)
        # 初始尺寸不超过屏幕可用区域
        scr = None
        if parent is not None:
            try:
                scr = parent.window().screen()
            except Exception:
                scr = None
        if scr is None:
            scr = QApplication.primaryScreen()
        if scr is not None:
            avail = scr.availableGeometry()
            width = min(width, max(320, avail.width() - 32))
            height = min(height, max(220, avail.height() - 56))
        self.resize(width, height)
        self._sized = False

    def showEvent(self, ev):
        # 首次显示时按内容实际需要的尺寸撑开（不超过屏幕可用区域），
        # 这样原本给得偏小的对话框（如 480x300）不会一打开就出现滚动条；
        # 高缩放/小屏时超出的高度再由外层滚动区滚动查看
        if not self._sized:
            self._sized = True
            scr = self.screen() if hasattr(self, 'screen') else QApplication.primaryScreen()
            self._avail = scr.availableGeometry() if scr is not None else None
            if self._avail is not None:
                hint = self.body.sizeHint()
                nh = min(max(self.height(), hint.height()), self._avail.height())
                nw = min(max(self.width(), min(hint.width(), self._avail.width())), self._avail.width())
                if nh > self.height() or nw > self.width():
                    self.resize(nw, nh)
                g = self.frameGeometry()
                g.moveCenter(self._avail.center())
                self.move(g.topLeft())
        super(BaseDialog, self).showEvent(ev)

    def add_buttons(self, ok_text='确定', with_cancel=True):
        row = QHBoxLayout()
        row.addStretch(1)
        if with_cancel:
            cancel = QPushButton('取消')
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel)
        self.ok_btn = QPushButton(ok_text)
        self.ok_btn.setObjectName('Primary')
        self.ok_btn.setDefault(True)
        row.addWidget(self.ok_btn)
        self.root.addLayout(row)
        return self.ok_btn


class ShareDialog(BaseDialog):
    """新建 / 编辑共享。字段全部对应 Samba 配置项。"""

    def __init__(self, parent, mode, share=None, users=None, only_usershare=False):
        editing = share is not None
        super(ShareDialog, self).__init__(
            parent, ('编辑共享 - %s' % share.name) if editing else '新建共享', mode, 560, 470)
        self.share = share
        self.users = users or []

        tip = QLabel('新建的共享会写入 Samba 配置并自动校验、重载服务，局域网内的 Windows / 麒麟 / macOS 都可以直接访问。')
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        name_row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText('例如 Public、部门资料（不要带空格）')
        self.name.setObjectName('Plain')
        name_row.addWidget(self.name, 1)
        self.hidden = QCheckBox('隐藏共享（$）')
        name_row.addWidget(self.hidden)
        form.addRow('共享名', self._wrap(name_row))

        path_row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText('选择要共享的本地目录')
        self.path.setObjectName('Plain')
        path_row.addWidget(self.path, 1)
        browse = QPushButton('浏览…')
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        form.addRow('本地路径', self._wrap(path_row))

        self.comment = QLineEdit()
        self.comment.setObjectName('Plain')
        self.comment.setPlaceholderText('说明（Windows 里会显示在备注列）')
        form.addRow('说明', self.comment)

        self.source = QComboBox()
        self.source.addItem('系统共享（写入 /etc/samba/smb.conf）', 'conf')
        self.source.addItem('用户共享（net usershare，与文件管理器「共享」一致）', 'usershare')
        if only_usershare:
            self.source.setCurrentIndex(1)
        form.addRow('共享方式', self.source)

        perm_row = QHBoxLayout()
        self.ro = QRadioButton('只读')
        self.rw = QRadioButton('读写')
        self.rw.setChecked(True)
        perm_row.addWidget(self.rw)
        perm_row.addWidget(self.ro)
        perm_row.addStretch(1)
        form.addRow('共享权限', self._wrap(perm_row))

        who_row = QHBoxLayout()
        self.who_all = QRadioButton('所有账号')
        self.who_guest = QRadioButton('免密访客')
        self.who_users = QRadioButton('指定用户')
        self.who_all.setChecked(True)
        for w in (self.who_all, self.who_guest, self.who_users):
            who_row.addWidget(w)
            w.toggled.connect(self._sync)
        who_row.addStretch(1)
        form.addRow('允许访问', self._wrap(who_row))

        self.user_box = QWidget()
        ub = QVBoxLayout(self.user_box)
        ub.setContentsMargins(0, 0, 0, 0)
        ub.setSpacing(6)
        self.valid_users = QLineEdit()
        self.valid_users.setObjectName('Plain')
        self.valid_users.setPlaceholderText('多个用户用空格分隔，例如 kylin zhangsan')
        ub.addWidget(self.valid_users)
        if self.users:
            chips = FlowLayout(hspacing=6, vspacing=6)
            for u in self.users[:8]:
                b = QPushButton(u['name'])
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, n=u['name']: self._add_user(n))
                fit_button(b)
                chips.addWidget(b)
            ub.addLayout(chips)
        self.user_box.setVisible(False)
        form.addRow('', self.user_box)

        self.root.addLayout(form)

        self.hint = QLabel('')
        self.hint.setObjectName('SubTitle')
        self.hint.setWordWrap(True)
        self.root.addWidget(self.hint)
        self.root.addStretch(1)

        if editing:
            self._fill(share)
        else:
            self._sync()

        self.source.currentIndexChanged.connect(self._sync)
        self.ok_btn = self.add_buttons('保存' if editing else '创建')

    @staticmethod
    def _wrap(layout):
        w = QWidget()
        w.setLayout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        return w

    def _fill(self, share):
        self.name.setText(share.name)
        self.path.setText(share.path)
        self.comment.setText(share.comment)
        self.hidden.setChecked(share.is_hidden)
        idx = 1 if share.source == 'usershare' else 0
        self.source.setCurrentIndex(idx)
        if share.read_only:
            self.ro.setChecked(True)
        else:
            self.rw.setChecked(True)
        if share.valid_users:
            self.who_users.setChecked(True)
            self.valid_users.setText(share.valid_users)
        elif share.guest_ok:
            self.who_guest.setChecked(True)
        else:
            self.who_all.setChecked(True)
        if share.source == 'usershare':
            self.source.setEnabled(False)
        self._sync()

    def _add_user(self, name):
        cur = self.valid_users.text().strip()
        names = cur.split() if cur else []
        if name not in names:
            names.append(name)
        self.valid_users.setText(' '.join(names))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, '选择要共享的目录', self.path.text() or '/home')
        if d:
            self.path.setText(d)
            if not self.name.text():
                self.name.setText(os.path.basename(d) or 'share')

    def _sync(self):
        self.user_box.setVisible(self.who_users.isChecked())
        self.valid_users.setEnabled(self.who_users.isChecked())
        is_share = self.source.currentData() == 'usershare'
        self.hidden.setEnabled(not is_share)
        self.hint.setText(
            '用户共享由当前登录账号的 Samba 授权管理，隐藏共享需使用系统共享方式。' if is_share else
            '提示：免密访客依赖 smb.conf 中 map to guest = bad user；指定用户需先在「用户管理」里创建 Samba 账号。')

    def values(self):
        who = 'users' if self.who_users.isChecked() else ('guest' if self.who_guest.isChecked() else 'all')
        return {
            'name': self.name.text().strip(),
            'path': self.path.text().strip(),
            'comment': self.comment.text().strip(),
            'read_only': self.ro.isChecked(),
            'guest_ok': who == 'guest',
            'valid_users': self.valid_users.text().strip() if who == 'users' else '',
            'hidden': self.hidden.isChecked(),
            'source': self.source.currentData(),
        }

    def accept(self):
        v = self.values()
        if not v['name']:
            QMessageBox.warning(self, '缺少共享名', '请填写共享名。')
            return
        if ' ' in v['name']:
            QMessageBox.warning(self, '共享名不合法', '共享名不能包含空格。')
            return
        if not v['path'] or not os.path.isdir(v['path']):
            QMessageBox.warning(self, '路径无效', '请选择存在的本地目录。')
            return
        if v['valid_users']:
            known = set(u['name'] for u in self.users)
            missing = [u for u in v['valid_users'].split() if u not in known]
            if missing:
                r = QMessageBox.question(self, '账号未在 Samba 中启用',
                                         '这些用户还没有 Samba 账号：%s\n仍然继续？' % '、'.join(missing),
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if r != QMessageBox.Yes:
                    return
        super(ShareDialog, self).accept()


class UserManagerDialog(BaseDialog):
    """Samba 账号管理（对应 pdbedit / smbpasswd）。"""

    def __init__(self, parent, mode):
        super(UserManagerDialog, self).__init__(parent, '用户管理 · Samba 账号', mode, 640, 460)
        self.users = []
        self.unix_users = []

        head = QHBoxLayout()
        title = QLabel('Samba 账号（独立于系统登录密码）')
        title.setObjectName('Section')
        head.addWidget(title)
        head.addStretch(1)
        self.add_combo = QComboBox()
        self.add_combo.setMinimumWidth(150)
        head.addWidget(QLabel('系统用户'))
        head.addWidget(self.add_combo)
        add_btn = QPushButton('设为 Samba 用户')
        add_btn.setObjectName('Primary')
        add_btn.clicked.connect(self._add)
        head.addWidget(add_btn)
        self.root.addLayout(head)

        self.table = _table(['用户名', 'UID', '全名', '状态'], mode)
        self.root.addWidget(self.table, 1)

        row = QHBoxLayout()
        for text, fn, obj in (('修改密码', self._passwd, None), ('禁用', lambda: self._toggle(False), None),
                              ('启用', lambda: self._toggle(True), None), ('删除', self._delete, 'Danger')):
            b = QPushButton(text)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton('关闭')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.root.addLayout(row)
        self.refresh()

    def refresh(self):
        self.users = samba.list_samba_users()
        self.unix_users = samba.list_unix_users()
        names = set(u['name'] for u in self.users)
        self.add_combo.clear()
        for u in self.unix_users:
            if u['name'] not in names:
                self.add_combo.addItem('%s（%s）' % (u['name'], u['fullname'] or '无全名'), u['name'])
        if self.add_combo.count() == 0:
            self.add_combo.addItem('（全部系统用户都已启用）', '')
        self.table.setRowCount(len(self.users))
        for r, u in enumerate(self.users):
            for col, val in enumerate([u['name'], u['uid'], u['fullname'] or '—', '已启用']):
                self.table.setItem(r, col, QTableWidgetItem(str(val)))
        self.table.setColumnWidth(0, 160)
        self.table.setColumnWidth(1, 90)
        self.table.setColumnWidth(2, 200)

    def _selected(self):
        r = self.table.currentRow()
        if r < 0 or r >= len(self.users):
            QMessageBox.information(self, '提示', '请先在列表中选择一个账号。')
            return None
        return self.users[r]

    def _add(self):
        name = self.add_combo.currentData()
        if not name:
            return
        dlg = PasswordDialog(self, self.mode, '为「%s」设置 Samba 密码' % name)
        if dlg.exec_() == QDialog.Accepted:
            ok, msg = samba.add_samba_user(name, dlg.password())
            core.audit('新建 Samba 用户', msg, ok, name)
            QMessageBox.information(self, '完成' if ok else '失败', msg)
            self.refresh()

    def _passwd(self):
        u = self._selected()
        if not u:
            return
        dlg = PasswordDialog(self, self.mode, '修改「%s」的 Samba 密码' % u['name'])
        if dlg.exec_() == QDialog.Accepted:
            ok, msg = samba.set_samba_password(u['name'], dlg.password())
            core.audit('修改 Samba 密码', msg or u['name'], ok, u['name'])
            QMessageBox.information(self, '完成' if ok else '失败', msg or '密码已更新')
            self.refresh()

    def _toggle(self, enable):
        u = self._selected()
        if not u:
            return
        ok, msg = samba.toggle_samba_user(u['name'], enable)
        core.audit('启用 Samba 用户' if enable else '禁用 Samba 用户', msg, ok, u['name'])
        QMessageBox.information(self, '完成' if ok else '失败', msg or '操作已执行')
        self.refresh()

    def _delete(self):
        u = self._selected()
        if not u:
            return
        r = QMessageBox.question(self, '确认删除', '删除 Samba 账号「%s」？系统账号不受影响。' % u['name'],
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        ok, msg = samba.delete_samba_user(u['name'])
        core.audit('删除 Samba 用户', msg, ok, u['name'])
        QMessageBox.information(self, '完成' if ok else '失败', msg or '已删除')
        self.refresh()


class PasswordDialog(BaseDialog):
    def __init__(self, parent, mode, title):
        super(PasswordDialog, self).__init__(parent, title, mode, 400, 200)
        form = QFormLayout()
        self.p1 = QLineEdit()
        self.p1.setEchoMode(QLineEdit.Password)
        self.p1.setObjectName('Plain')
        self.p2 = QLineEdit()
        self.p2.setEchoMode(QLineEdit.Password)
        self.p2.setObjectName('Plain')
        form.addRow('密码', self.p1)
        form.addRow('确认密码', self.p2)
        self.root.addLayout(form)
        note = QLabel('Samba 密码与系统登录密码相互独立，Windows 访问共享时输入的是这个密码。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        self.root.addWidget(note)
        self.root.addStretch(1)
        btn = self.add_buttons('确定')
        btn.clicked.connect(self._ok)

    def _ok(self):
        if len(self.p1.text()) < 4:
            QMessageBox.warning(self, '密码太短', 'Samba 密码至少 4 位。')
            return
        if self.p1.text() != self.p2.text():
            QMessageBox.warning(self, '两次不一致', '两次输入的密码不相同。')
            return
        self.accept()

    def password(self):
        return self.p1.text()


class SessionsDialog(BaseDialog):
    def __init__(self, parent, mode):
        super(SessionsDialog, self).__init__(parent, '在线会话 · smbstatus', mode, 680, 460)
        self.root.addWidget(QLabel('当前连接的客户端（smbstatus -b）'))
        self.table = _table(['PID', '用户', '组', '客户端主机', '协议'], mode)
        self.root.addWidget(self.table, 1)
        self.root.addWidget(QLabel('已打开的文件（smbstatus -L）'))
        self.files = _table(['PID', '用户', '模式', '锁', '文件'], mode)
        self.root.addWidget(self.files, 1)
        row = QHBoxLayout()
        refresh = QPushButton('刷新')
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        row.addStretch(1)
        close = QPushButton('关闭')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.root.addLayout(row)
        self.refresh()

    def refresh(self):
        ses = samba.sessions()
        self.table.setRowCount(len(ses))
        for r, s in enumerate(ses):
            for col, val in enumerate([s['pid'], s['user'], s['group'], s['machine'], s['proto']]):
                self.table.setItem(r, col, QTableWidgetItem(str(val)))
        files = samba.open_files()
        self.files.setRowCount(len(files))
        for r, f in enumerate(files):
            for col, val in enumerate([f['pid'], f['user'], f['mode'], f['oplock'], f['file']]):
                self.files.setItem(r, col, QTableWidgetItem(str(val)))


class MountDialog(BaseDialog):
    def __init__(self, parent, mode):
        super(MountDialog, self).__init__(parent, '管理驱动器 · 映射网络共享', mode, 480, 300)
        note = QLabel('把局域网里其它机器的共享目录挂载到本机（等同 Windows 的「映射网络驱动器」）。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        self.root.addWidget(note)
        form = QFormLayout()
        self.host = QLineEdit()
        self.host.setObjectName('Plain')
        self.host.setPlaceholderText('对方 IP 或主机名，例如 192.168.1.20')
        self.share = QLineEdit()
        self.share.setObjectName('Plain')
        self.share.setPlaceholderText('共享名，例如 Public')
        self.user = QLineEdit()
        self.user.setObjectName('Plain')
        self.pwd = QLineEdit()
        self.pwd.setObjectName('Plain')
        self.pwd.setEchoMode(QLineEdit.Password)
        self.mnt = QLineEdit()
        self.mnt.setObjectName('Plain')
        self.mnt.setPlaceholderText('/mnt/share（可选，使用 mount.cifs 时需要）')
        form.addRow('服务器', self.host)
        form.addRow('共享名', self.share)
        form.addRow('用户名', self.user)
        form.addRow('密码', self.pwd)
        form.addRow('挂载点', self.mnt)
        self.root.addLayout(form)
        self.log = QLabel('')
        self.log.setObjectName('SubTitle')
        self.log.setWordWrap(True)
        self.root.addWidget(self.log)
        self.root.addStretch(1)
        btn = self.add_buttons('挂载')
        btn.clicked.connect(self._mount)

    def _mount(self):
        ok, msg = samba.mount_remote(self.host.text().strip(), self.share.text().strip(),
                                     self.user.text().strip(), self.pwd.text(), self.mnt.text().strip())
        core.audit('映射网络共享', msg, ok, '%s/%s' % (self.host.text(), self.share.text()))
        self.log.setText(msg)


class NetworkDialog(BaseDialog):
    """网络属性：查看并切换麒麟安全中心的网络位置（公用 / 专用 / 全部 / 关闭）。"""

    def __init__(self, parent, mode, on_applied=None):
        super(NetworkDialog, self).__init__(parent, '网络属性 · 网络位置', mode, 560, 560)
        self.mode = mode
        self.on_applied = on_applied
        self.info = samba.firewall_info()

        note = QLabel('网络位置决定麒麟安全中心（KSC 防火墙）对这块网卡的放行策略，'
                      '与「开始菜单 → 安全中心 → 网络保护 → 网络位置」是同一处设置。')
        note.setObjectName('SubTitle')
        note.setWordWrap(True)
        self.root.addWidget(note)

        self.cur = QLabel('')
        self.cur.setObjectName('SubTitle')
        self.cur.setWordWrap(True)
        self.root.addWidget(self.cur)

        self.radios = {}
        group = QVBoxLayout()
        group.setSpacing(6)
        for key, label, desc in samba.NET_ZONES:
            rb = QRadioButton('%s（%s）' % (label, key))
            rb.setChecked(key == self.info.get('mode'))
            tip = QLabel(desc)
            tip.setObjectName('SubTitle')
            tip.setWordWrap(True)
            tip.setContentsMargins(24, 0, 0, 0)
            group.addWidget(rb)
            group.addWidget(tip)
            self.radios[key] = rb
        self.root.addLayout(group)

        self.chk_remote = QCheckBox('保留远程管理：额外放行 22 端口与 ICMP（切公用网络后 SSH/Ping 不断）')
        self.chk_remote.setChecked(True)
        self.root.addWidget(self.chk_remote)

        det = QLabel('')
        det.setObjectName('SubTitle')
        det.setWordWrap(True)
        self.root.addWidget(det)
        self.detail_label = det

        self.log = QLabel('')
        self.log.setObjectName('SubTitle')
        self.log.setWordWrap(True)
        self.root.addWidget(self.log)
        self.root.addStretch(1)

        row = QHBoxLayout()
        self.btn_port = QPushButton('放行 SMB 端口 139/445')
        self.btn_port.clicked.connect(self._open_ports)
        self.btn_nm = QPushButton('打开网络管家（改 IP / DNS）')
        self.btn_nm.clicked.connect(self._goto_network)
        row.addWidget(self.btn_port)
        row.addWidget(self.btn_nm)
        row.addStretch(1)
        self.root.addLayout(row)

        btn = self.add_buttons('应用')
        btn.clicked.connect(self._apply)
        self._refresh()

    def _refresh(self):
        i = samba.firewall_info()
        self.info = i
        self.cur.setText('当前：%s ｜ 防火墙 公用=%s 专用=%s' % (
            i.get('text', ''), _onoff(i.get('public_on')), _onoff(i.get('private_on'))))
        iface = i.get('iface') or ''
        if iface:
            rc, ip = core.sh("ip -4 -br a show %s 2>/dev/null | awk '{print $3}'" % iface)
            rc, gw = core.sh("ip route 2>/dev/null | awk '/^default/{print $3; exit}'")
            rc, dns = core.sh("resolvectl dns %s 2>/dev/null | head -2" % iface)
            rc, host = core.sh('hostname 2>/dev/null')
            self.detail_label.setText(
                '网卡 %s ｜ IP %s ｜ 网关 %s ｜ 主机名 %s\nDNS：%s' % (
                    iface, (ip or '-').strip() or '-', (gw or '-').strip() or '-',
                    (host or '-').strip() or '-', ' '.join((dns or '').split()) or '-'))
        else:
            self.detail_label.setText('未找到默认网卡')
        for key, rb in self.radios.items():
            rb.setChecked(key == i.get('mode'))

    def _chosen(self):
        for key, rb in self.radios.items():
            if rb.isChecked():
                return key
        return ''

    def _apply(self):
        zone = self._chosen()
        if not zone:
            return
        if not core.is_root():
            self.log.setText('切换网络位置需要管理员权限')
            return
        old = samba.net_zone_label(self.info.get('mode'))
        if samba.net_zone_label(zone) == old:
            self.log.setText('网络位置未变化：%s' % old)
            return
        ok, msg = samba.set_net_zone(zone, keep_remote=self.chk_remote.isChecked())
        core.audit('修改网络位置', msg, ok, '%s -> %s' % (old, samba.net_zone_label(zone)))
        self.log.setText(msg)
        self._refresh()
        if ok and self.on_applied:
            self.on_applied()

    def _open_ports(self):
        ok, msg = samba.open_smb_ports()
        core.audit('放行 SMB 端口', msg, ok)
        self.log.setText(msg)

    def _goto_network(self):
        self.accept()


def _onoff(val):
    if val is None:
        return '?'
    return '开' if val else '关'


class HealthDialog(BaseDialog):
    """系统体检结果（共享管家 -> 系统体检）。"""

    def __init__(self, parent, mode, items, on_fix=None):
        super(HealthDialog, self).__init__(parent, '系统体检 · 共享服务', mode, 720, 520)
        self.mode = mode
        self.items = items
        self.on_fix = on_fix

        head = QHBoxLayout()
        score = samba.health_score(items)
        self.score_label = QLabel()
        self.score_label.setTextFormat(Qt.RichText)
        color = c(mode, 'ok') if score >= 85 else (c(mode, 'accent') if score >= 60 else c(mode, 'danger'))
        self.score_label.setText(
            '<span style="font-size:26px;font-weight:600;color:%s">%d</span>'
            '<span style="color:%s;font-size:12px">&nbsp;健康分</span>' % (color, score, c(mode, 'text2')))
        head.addWidget(self.score_label)
        head.addSpacing(14)
        summary = QLabel('共 %d 项检查，%d 项正常，%d 项需关注' % (
            len(items), len([i for i in items if i['level'] == 'ok']),
            len([i for i in items if i['level'] != 'ok'])))
        summary.setObjectName('SubTitle')
        head.addWidget(summary)
        head.addStretch(1)
        fix_all = QPushButton('一键修复')
        fix_all.setObjectName('Primary')
        fix_all.clicked.connect(self._fix_all)
        head.addWidget(fix_all)
        self.root.addLayout(head)

        self.table = _table(['检查项', '状态', '详情', ''], mode)
        self.root.addWidget(self.table, 1)
        self.fill()
        row = QHBoxLayout()
        refresh = QPushButton('重新检查')
        refresh.clicked.connect(self._refresh)
        row.addWidget(refresh)
        row.addStretch(1)
        close = QPushButton('关闭')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        self.root.addLayout(row)

    def fill(self):
        self.table.setRowCount(len(self.items))
        for r, it in enumerate(self.items):
            self.table.setItem(r, 0, QTableWidgetItem(it['title']))
            state = {'ok': '正常', 'warn': '建议处理', 'err': '异常'}[it['level']]
            item = QTableWidgetItem(state)
            from PyQt5.QtGui import QColor
            item.setForeground(QColor(c(self.mode, 'ok' if it['level'] == 'ok' else
                                       ('accent' if it['level'] == 'warn' else 'danger'))))
            self.table.setItem(r, 1, item)
            self.table.setItem(r, 2, QTableWidgetItem(it['detail']))
            if it.get('fix'):
                btn = QPushButton(it.get('fix_label', '修复'))
                fit_button(btn)
                btn.clicked.connect(lambda _=False, key=it['key']: self._fix(key))
                self.table.setCellWidget(r, 3, btn)
        self.table.setColumnWidth(0, 190)
        self.table.setColumnWidth(1, 80)
        self.table.setColumnWidth(2, 300)
        self.table.setColumnWidth(3, 96)
        from PyQt5.QtWidgets import QHeaderView
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def _refresh(self):
        self.items = samba.health_check()
        self.fill()

    def _fix(self, key):
        ok, msg = samba.fix_item(key)
        core.audit('体检修复', msg, ok, key)
        if self.on_fix:
            self.on_fix(key, ok, msg)
        QMessageBox.information(self, '完成' if ok else '失败', msg)
        self._refresh()

    def _fix_all(self):
        fixed = []
        for it in list(self.items):
            if it.get('fix'):
                ok, msg = samba.fix_item(it['key'])
                core.audit('体检修复', msg, ok, it['key'])
                fixed.append('%s：%s' % (it['title'], msg))
                if self.on_fix:
                    self.on_fix(it['key'], ok, msg)
        if not fixed:
            QMessageBox.information(self, '无需修复', '当前没有可以自动修复的项目。')
        else:
            QMessageBox.information(self, '修复完成', '\n'.join(fixed))
        self._refresh()
