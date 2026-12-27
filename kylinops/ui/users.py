# -*- coding: utf-8 -*-
"""用户管理页面与对话框（效仿 Windows「计算机管理 → 本地用户和组」）。"""

import os
import time

from PyQt5.QtCore import QDate, Qt
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QFileDialog, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                             QSpinBox, QVBoxLayout, QWidget)

from .. import core, users
from .dialogs import BaseDialog
from .modules import BaseModule


# ---------------------------------------------------------------- 对话框
class UserAddDialog(BaseDialog):
    def __init__(self, parent, mode):
        super(UserAddDialog, self).__init__(parent, '添加用户', mode, 560, 600)
        tip = QLabel('新用户会写入系统账号库（useradd），并设置密码、用户组与生效时间。')
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.name = QLineEdit()
        self.name.setObjectName('Plain')
        self.name.setPlaceholderText('小写字母 / 数字 / 下划线，例如 zhangsan')
        form.addRow('用户名', self.name)

        self.gecos = QLineEdit()
        self.gecos.setObjectName('Plain')
        self.gecos.setPlaceholderText('全名或备注（可选）')
        form.addRow('全名 / 备注', self.gecos)

        self.pwd = QLineEdit()
        self.pwd.setObjectName('Plain')
        self.pwd.setEchoMode(QLineEdit.Password)
        self.pwd.setPlaceholderText(users.password_hint())
        form.addRow('密码', self.pwd)

        self.pwd2 = QLineEdit()
        self.pwd2.setObjectName('Plain')
        self.pwd2.setEchoMode(QLineEdit.Password)
        self.pwd2.setPlaceholderText('再输入一次')
        form.addRow('确认密码', self.pwd2)

        self.primary = QComboBox()
        self.primary.addItem('自动创建同名主组', '')
        for g in users.list_groups(include_system=False):
            self.primary.addItem('%s（GID %d）' % (g['name'], g['gid']), g['name'])
        form.addRow('主组', self.primary)

        self.groups = QListWidget()
        self.groups.setMaximumHeight(112)
        prim_name = ''
        for g in users.list_groups(include_system=True):
            if g['gid'] >= 1000 or g['name'] in ('sudo', 'users', 'adm', 'lpadmin', 'sambashare'):
                it = QListWidgetItem(g['name'])
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                want = g['name'] in users.DEFAULT_EXTRA_GROUPS
                it.setCheckState(Qt.Checked if want else Qt.Unchecked)
                it.setToolTip('GID %d ｜ 成员：%s' % (g['gid'], '、'.join(g['members']) or '无'))
                self.groups.addItem(it)
        form.addRow('附加组', self.groups)

        self.home = QLineEdit()
        self.home.setObjectName('Plain')
        self.home.setPlaceholderText('留空自动创建 /home/用户名')
        form.addRow('主目录', self.home)

        self.shell = QComboBox()
        for path, desc in users.SHELLS:
            self.shell.addItem('%s — %s' % (path, desc), path)
        form.addRow('登录 Shell', self.shell)

        self.must_change = QCheckBox('下次登录时必须修改密码')
        form.addRow('账户选项', self.must_change)

        self.pw_never = QCheckBox('密码永不过期')
        self.pw_never.setChecked(True)
        form.addRow('', self.pw_never)

        self.disabled = QCheckBox('创建后禁用该账户')
        form.addRow('', self.disabled)

        exp_row = QWidget()
        el = QHBoxLayout(exp_row)
        el.setContentsMargins(0, 0, 0, 0)
        self.exp_never = QCheckBox('永不过期')
        self.exp_never.setChecked(True)
        self.exp_date = QDateEdit(QDate.currentDate().addYears(1))
        self.exp_date.setCalendarPopup(True)
        self.exp_date.setDisplayFormat('yyyy-MM-dd')
        self.exp_date.setEnabled(False)
        self.exp_never.toggled.connect(lambda on: self.exp_date.setEnabled(not on))
        el.addWidget(self.exp_never)
        el.addWidget(self.exp_date)
        el.addStretch(1)
        form.addRow('账户到期', exp_row)

        self.root.addLayout(form)
        self.add_buttons('创建用户').clicked.connect(self._ok)

    def _ok(self):
        v = self.values()
        if not v['name']:
            QMessageBox.warning(self, '添加用户', '请填写用户名')
            return
        err = users.check_username(v['name'])
        if err:
            QMessageBox.warning(self, '添加用户', err)
            return
        err = users.check_password(v['password'])
        if err:
            QMessageBox.warning(self, '添加用户', err)
            return
        if v['password'] != self.pwd2.text():
            QMessageBox.warning(self, '添加用户', '两次输入的密码不一致')
            return
        if v['expire_date']:
            err = users.check_date(v['expire_date'])
            if err:
                QMessageBox.warning(self, '添加用户', err)
                return
        self.accept()

    def values(self):
        extras = []
        for i in range(self.groups.count()):
            it = self.groups.item(i)
            if it.checkState() == Qt.Checked:
                extras.append(it.text())
        return {
            'name': self.name.text().strip(),
            'gecos': self.gecos.text().strip(),
            'password': self.pwd.text(),
            'primary_group': self.primary.currentData() or None,
            'extra_groups': extras,
            'home': self.home.text().strip(),
            'shell': self.shell.currentData(),
            'must_change': self.must_change.isChecked(),
            'disabled': self.disabled.isChecked(),
            'pw_max_days': 99999 if self.pw_never.isChecked() else 90,
            'expire_date': '' if self.exp_never.isChecked() else self.exp_date.date().toString('yyyy-MM-dd'),
        }


class UserPasswordDialog(BaseDialog):
    def __init__(self, parent, mode, name):
        super(UserPasswordDialog, self).__init__(parent, '修改密码 - %s' % name, mode, 440, 260)
        self.name = name
        tip = QLabel('为「%s」设置新密码（chpasswd 写入，不经过交互式密码提示）。' % name)
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.pwd = QLineEdit()
        self.pwd.setObjectName('Plain')
        self.pwd.setEchoMode(QLineEdit.Password)
        self.pwd.setPlaceholderText(users.password_hint())
        form.addRow('新密码', self.pwd)
        self.pwd2 = QLineEdit()
        self.pwd2.setObjectName('Plain')
        self.pwd2.setEchoMode(QLineEdit.Password)
        form.addRow('确认密码', self.pwd2)
        self.must_change = QCheckBox('下次登录时必须修改密码')
        form.addRow('', self.must_change)
        self.unlock = QCheckBox('同时启用 / 解锁该账户')
        self.unlock.setChecked(True)
        form.addRow('', self.unlock)
        self.root.addLayout(form)
        self.add_buttons('修改密码').clicked.connect(self._ok)

    def _ok(self):
        err = users.check_password(self.pwd.text())
        if err:
            QMessageBox.warning(self, '修改密码', err)
            return
        if self.pwd.text() != self.pwd2.text():
            QMessageBox.warning(self, '修改密码', '两次输入的密码不一致')
            return
        self.accept()

    def values(self):
        return {'password': self.pwd.text(), 'must_change': self.must_change.isChecked(),
                'unlock': self.unlock.isChecked()}


class UserGroupsDialog(BaseDialog):
    def __init__(self, parent, mode, row):
        super(UserGroupsDialog, self).__init__(parent, '用户组 - %s' % row['name'], mode, 460, 480)
        self.row = row
        tip = QLabel('主组（-g，每个文件只属于一个主组）与附加组（-G，可多选，用于 sudo、共享、打印等授权）。')
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.primary = QComboBox()
        for g in users.list_groups(include_system=True):
            self.primary.addItem('%s（GID %d）' % (g['name'], g['gid']), g['name'])
        idx = self.primary.findData(row.get('primary') or '')
        if idx >= 0:
            self.primary.setCurrentIndex(idx)
        form.addRow('主组', self.primary)
        self.root.addLayout(form)
        lb = QLabel('附加组（勾选即加入）')
        lb.setObjectName('Muted')
        self.root.addWidget(lb)
        self.list = QListWidget()
        cur = set(row.get('groups') or []) - {row.get('primary')}
        for g in users.list_groups(include_system=True):
            if not (g['gid'] >= 1000 or g['name'] in ('sudo', 'users', 'adm', 'lpadmin', 'sambashare')):
                continue
            it = QListWidgetItem(g['name'])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if g['name'] in cur else Qt.Unchecked)
            it.setToolTip('GID %d ｜ 成员：%s' % (g['gid'], '、'.join(g['members']) or '无'))
            self.list.addItem(it)
        self.root.addWidget(self.list, 1)
        self.add_buttons('应用').clicked.connect(self.accept)

    def values(self):
        extras = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                extras.append(it.text())
        return {'primary': self.primary.currentData(), 'extra_groups': extras}


class UserExpiryDialog(BaseDialog):
    """生效时间：账户到期日 + 密码有效期 + 登录策略（chage）。"""

    def __init__(self, parent, mode, row):
        super(UserExpiryDialog, self).__init__(parent, '生效时间 - %s' % row['name'], mode, 500, 430)
        self.row = row
        info = row.get('info') or {}
        cur = QLabel('当前：账号登录 %s ｜ 账户到期 %s ｜ 密码有效期 %s ｜ 最近改密 %s' % (
            row.get('status', '—'), info.get('expire_date') or '永不过期',
            ('%d 天' % info['max_days']) if info.get('max_days', 0) and 0 < info.get('max_days', 0) < 99999 else '永不过期',
            info.get('last_change') or '—'))
        cur.setObjectName('SubTitle')
        cur.setWordWrap(True)
        self.root.addWidget(cur)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        exp_row = QWidget()
        el = QHBoxLayout(exp_row)
        el.setContentsMargins(0, 0, 0, 0)
        self.never = QCheckBox('永不过期')
        self.never.setChecked(not bool(info.get('expire_date')))
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat('yyyy-MM-dd')
        if info.get('expire_date'):
            qd = QDate.fromString(info['expire_date'], 'yyyy-MM-dd')
            self.date.setDate(qd if qd.isValid() else QDate.currentDate().addMonths(6))
        else:
            self.date.setDate(QDate.currentDate().addMonths(6))
        self.date.setEnabled(not self.never.isChecked())
        self.never.toggled.connect(lambda on: self.date.setEnabled(not on))
        el.addWidget(self.never)
        el.addWidget(self.date)
        el.addStretch(1)
        form.addRow('账户到期时间', exp_row)

        self.max_days = QSpinBox()
        self.max_days.setRange(0, 3650)
        self.max_days.setSpecialValueText('永不过期')
        self.max_days.setSuffix(' 天')
        md = info.get('max_days', -1)
        self.max_days.setValue(0 if (md <= 0 or md >= 99999) else min(md, 3650))
        form.addRow('密码有效期', self.max_days)

        self.warn_days = QSpinBox()
        self.warn_days.setRange(0, 90)
        self.warn_days.setSuffix(' 天')
        self.warn_days.setValue(max(0, info.get('warn_days', 7)) if info.get('warn_days', -1) >= 0 else 7)
        form.addRow('到期前提醒', self.warn_days)

        self.inactive = QSpinBox()
        self.inactive.setRange(-1, 365)
        self.inactive.setSpecialValueText('不限制')
        self.inactive.setSuffix(' 天')
        ia = info.get('inactive_days', -1)
        self.inactive.setValue(ia if ia >= 0 else -1)
        form.addRow('过期后宽限', self.inactive)

        self.must_change = QCheckBox('下次登录时必须修改密码')
        form.addRow('登录策略', self.must_change)
        self.root.addLayout(form)
        self.root.addStretch(1)
        self.add_buttons('应用').clicked.connect(self.accept)

    def values(self):
        md = self.max_days.value()
        return {
            'expire_date': '' if self.never.isChecked() else self.date.date().toString('yyyy-MM-dd'),
            'max_days': 99999 if md == 0 else md,
            'warn_days': self.warn_days.value(),
            'inactive_days': self.inactive.value(),
            'must_change': self.must_change.isChecked(),
        }


class PasswordPolicyDialog(BaseDialog):
    """全局密码规则：最小长度、字符类别、有效期、最短使用天数、到期提醒、历史密码次数。"""

    def __init__(self, parent, mode):
        super(PasswordPolicyDialog, self).__init__(parent, '密码规则（全局生效）', mode, 600, 650)
        self.policy = users.get_password_policy()
        cur = QLabel('当前规则：%s' % users.password_policy_summary(self.policy))
        cur.setObjectName('SubTitle')
        cur.setWordWrap(True)
        self.root.addWidget(cur)
        tip = QLabel('保存后写入 login.defs、pwquality.conf 与 PAM common-password，对所有本地账号生效：'
                     '登录界面 / passwd / sudo 改密和本工具添加 / 修改密码都校验长度与字符类别；'
                     '历史密码由 PAM 在普通用户自助改密时校验（管理员重置与本工具改密不校验历史）。'
                     '修改前自动备份原配置。')
        tip.setObjectName('SubTitle')
        tip.setWordWrap(True)
        self.root.addWidget(tip)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.minlen = QSpinBox()
        self.minlen.setRange(6, 64)
        self.minlen.setSuffix(' 位')
        self.minlen.setValue(max(6, min(64, int(self.policy.get('minlen', 6) or 6))))
        self.minlen.setToolTip('密码最小长度，写入 pwquality.conf 的 minlen 与 login.defs 的 PASS_MIN_LEN')
        form.addRow('最小密码长度', self.minlen)

        self.minclass = QSpinBox()
        self.minclass.setRange(0, 4)
        self.minclass.setSpecialValueText('不限制')
        self.minclass.setSuffix(' 类')
        self.minclass.setValue(max(0, min(4, int(self.policy.get('minclass', 0) or 0))))
        self.minclass.setToolTip('至少包含几类字符：大写字母、小写字母、数字、符号；0 表示不限制类别')
        form.addRow('最少字符类别', self.minclass)

        cls_tip = QLabel('字符类别 = 大写字母 / 小写字母 / 数字 / 符号（如 ! @ # 等）；'
                         '例如选 3 类时，密码需同时包含其中任意 3 类。')
        cls_tip.setObjectName('Muted')
        cls_tip.setWordWrap(True)
        form.addRow('', cls_tip)

        self.max_days = QSpinBox()
        self.max_days.setRange(0, 3650)
        self.max_days.setSpecialValueText('永不过期')
        self.max_days.setSuffix(' 天')
        self.max_days.setValue(max(0, min(3650, int(self.policy.get('max_days', 0) or 0))))
        self.max_days.setToolTip('对应 login.defs 的 PASS_MAX_DAYS；0 表示永不过期')
        form.addRow('密码最长有效期', self.max_days)

        self.min_days = QSpinBox()
        self.min_days.setRange(0, 365)
        self.min_days.setSpecialValueText('不限制')
        self.min_days.setSuffix(' 天')
        self.min_days.setValue(max(0, min(365, int(self.policy.get('min_days', 0) or 0))))
        self.min_days.setToolTip('两次改密的最小间隔天数，对应 login.defs 的 PASS_MIN_DAYS；0 表示不限制')
        form.addRow('最短使用天数', self.min_days)

        self.warn_days = QSpinBox()
        self.warn_days.setRange(0, 90)
        self.warn_days.setSuffix(' 天')
        self.warn_days.setValue(max(0, min(90, int(self.policy.get('warn_days', 0) or 0))))
        self.warn_days.setToolTip('密码到期前多少天开始提醒，对应 login.defs 的 PASS_WARN_AGE')
        form.addRow('到期前提醒', self.warn_days)

        self.remember = QSpinBox()
        self.remember.setRange(0, 24)
        self.remember.setSpecialValueText('不限制')
        self.remember.setSuffix(' 次')
        self.remember.setValue(max(0, min(24, int(self.policy.get('remember', 0) or 0))))
        self.remember.setToolTip('最近多少次使用过的密码不能再次使用，对应 pam_unix 的 remember=N；0 表示不限制。'
                                 '普通用户自助改密时生效，管理员重置或本工具改密不校验历史')
        form.addRow('历史密码不重复', self.remember)

        self.apply_existing = QCheckBox('同时应用到已有普通账号的密码有效期')
        self.apply_existing.setChecked(True)
        self.apply_existing.setToolTip('勾选后会对每个已有普通账号（UID 1000–60000，不含 root 与系统账号）执行 chage -M/-m/-W 同步密码有效期；不勾选只影响新账号和后续改密')
        form.addRow('生效范围', self.apply_existing)
        self.root.addLayout(form)

        foot = QLabel('写入位置：/etc/login.defs（有效期/最小长度）、/etc/security/pwquality.conf（复杂度）、'
                      '/etc/pam.d/common-password（启用 pam_pwquality.so 与 remember）。'
                      '已有账号若密码使用时间已超过新有效期，下次登录会提示改密。')
        foot.setObjectName('Muted')
        foot.setWordWrap(True)
        self.root.addWidget(foot)
        self.root.addStretch(1)
        self.add_buttons('保存并全局生效').clicked.connect(self._ok)

    def values(self):
        return {
            'minlen': self.minlen.value(),
            'minclass': self.minclass.value(),
            'max_days': self.max_days.value(),
            'min_days': self.min_days.value(),
            'warn_days': self.warn_days.value(),
            'remember': self.remember.value(),
            'apply_existing': self.apply_existing.isChecked(),
        }

    def _ok(self):
        v = dict(self.values())
        v.pop('apply_existing', None)
        try:
            _clean, err = users.validate_password_policy(**v)
        except Exception as exc:  # noqa
            err = str(exc)
        if err:
            QMessageBox.warning(self, '密码规则', err)
            return
        self.accept()


class UserDeleteDialog(BaseDialog):
    def __init__(self, parent, mode, row):
        super(UserDeleteDialog, self).__init__(parent, '删除用户 - %s' % row['name'], mode, 460, 220)
        lb = QLabel('将删除系统账号「%s」（userdel）。此操作不可撤销。' % row['name'])
        lb.setWordWrap(True)
        self.root.addWidget(lb)
        self.rm_home = QCheckBox('同时删除主目录 %s 与邮件池' % row.get('home', ''))
        self.root.addWidget(self.rm_home)
        self.root.addStretch(1)
        self.add_buttons('删除', with_cancel=True).clicked.connect(self.accept)

    def values(self):
        return {'remove_home': self.rm_home.isChecked()}


# ---------------------------------------------------------------- 页面
class UserModule(BaseModule):
    key = 'users'
    title = '用户管理'
    subtitle = '系统账号一览：添加 / 删除 / 修改密码 / 用户组 / 生效时间 / 全局密码规则（useradd · usermod · chpasswd · chage · pwquality）'
    columns = ['用户名', '全名 / 备注', 'UID', '用户组', '状态', '生效时间']
    widths = [104, 124, 62, 206, 150]

    def build_actions(self):
        self.show_system = False
        self._rows = {}
        self.add_action('刷新', self.refresh, primary=True)
        self.add_action('添加用户', self._add)
        self.add_action('修改密码', self._password)
        self.add_action('用户组', self._groups)
        self.add_action('生效时间', self._expiry)
        btn_policy = self.add_action('密码规则', self._policy)
        btn_policy.setToolTip('全局密码规则：最小长度、字符类别、有效期、最短使用天数、历史密码次数；对所有本地账号生效')
        self.add_action('加入 sudo 组', lambda: self._sudo(True))
        self.add_action('移出 sudo 组', lambda: self._sudo(False))
        self.add_action('禁用账户', self._lock)
        self.add_action('启用账户', self._unlock)
        self.add_action('批量导入', self._import_csv)
        self.add_action('删除用户', self._delete, danger=True)
        self.btn_sys = self.add_action('显示系统账号', self._toggle_sys)
        self.btn_sys.setCheckable(True)
        self.btn_sys.setToolTip('勾选后把 UID < 1000 的系统服务账号也列出来')

    def _toggle_sys(self):
        self.show_system = self.btn_sys.isChecked()
        self.refresh()

    def refresh(self):
        try:
            data = users.list_users(include_system=self.show_system)
        except Exception as exc:  # noqa
            self.logi('读取账号失败：%s' % exc, 'err')
            data = []
        self._rows = dict((r['name'], r) for r in data)
        rows = []
        for r in data:
            name = r['name'] + ('（系统）' if r['is_system'] and r['name'] != 'root' else '')
            gs = list(r['groups'])
            if r['primary'] and r['primary'] in gs:
                gs.remove(r['primary'])
                gtxt = r['primary'] + ('、' + '、'.join(gs) if gs else '')
            else:
                gtxt = '、'.join(gs)
            rows.append([name, r['gecos'] or '—', r['uid'], gtxt, r['status'], r['effective']])
        self.set_rows(rows, '没有账号')
        normal = [x for x in data if not x['is_system']]
        locked = [x for x in data if x['locked'] and x['name'] != 'root']
        expiring = [x for x in data if x['expire_days'] > 0]
        self.logi('账号 %d 个（普通用户 %d，已禁用 %d，设了到期时间 %d）' % (
            len(data), len(normal), len(locked), len(expiring)))

    def _selected(self):
        if not self.table:
            return None
        items = self.table.selectionModel().selectedRows()
        if not items:
            return None
        label = self.table.item(items[0].row(), 0).text()
        name = label.replace('（系统）', '').strip()
        return self._rows.get(name)

    def _require(self):
        row = self._selected()
        if not row:
            self.logi('请先在列表里选中一个账号', 'warn')
        return row

    # ---- 操作
    def _sudo(self, enable):
        row = self._require()
        if not row:
            return
        name = row.get('name', '')
        if name == 'root':
            self.logi('root 本身就是超级用户，无需加入 sudo 组', 'info')
            return
        if enable:
            if not self.ask('把用户 %s 加入 sudo 组？\n\n加入后该账号可用 sudo 执行管理员命令（需重新登录生效），请确认是可信账号。' % name):
                return
        else:
            if not self.ask('把用户 %s 移出 sudo 组？\n\n移出后该账号重新登录将失去管理员权限（主组不受影响）。' % name):
                return
        ok, msg = users.modify_sudo(name, enable)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            self.refresh()

    def _import_csv(self):
        if not core.is_root():
            self.logi('批量导入需要管理员权限（请以管理员身份运行麒麟运管）', 'warn')
            return
        path, _ = QFileDialog.getOpenFileName(self, '选择用户批量导入 CSV', os.path.expanduser('~/'),
                                              'CSV 文件 (*.csv);;所有文件 (*)')
        if not path:
            return
        try:
            rows = users.parse_users_csv(path)
        except Exception as exc:  # noqa
            self.logi('解析 CSV 失败：%s' % exc, 'err')
            return
        if not rows:
            self.logi('CSV 里没有数据行。列顺序：用户名,全名/备注,密码,主组,附加组,到期日（附加组用分号隔开，主组留空=自动创建）', 'warn')
            return
        preview = []
        for r in rows[:10]:
            preview.append('· %s（备注：%s，主组：%s，附加组：%s，到期：%s）' % (
                r['name'] or '（空）', r['gecos'] or '—', r['primary'] or '自动', r['extras'] or '—', r['expire'] or '永不过期'))
        if len(rows) > 10:
            preview.append('……共 %d 行' % len(rows))
        if not self.ask('将按以下 CSV 批量新建 %d 个账号：\n\n%s\n\n'
                        '· 已存在的用户名会跳过并报错；\n'
                        '· 带密码的账号首次登录会要求改密（可在「修改密码」里关闭）；\n'
                        '· 列顺序：用户名,全名/备注,密码,主组,附加组,到期日（YYYY-MM-DD）。\n\n继续导入？'
                        % (len(rows), '\n'.join(preview))):
            return
        results = users.import_users_csv(path)
        ok_n = 0
        for it in results:
            if it.get('ok'):
                ok_n += 1
            self.logi(('[%s] %s' % (it.get('name') or 'CSV', it.get('msg') or '')), 'ok' if it.get('ok') else 'err')
        self.logi('批量导入完成：成功 %d 个，失败 %d 个' % (ok_n, len(results) - ok_n),
                  'ok' if ok_n == len(results) else 'warn')
        self.refresh()

    def _add(self):
        dlg = UserAddDialog(self, self.mode)
        if dlg.exec_() != UserAddDialog.Accepted:
            return
        v = dlg.values()
        ok, msg = users.add_user(**v)
        core.audit('新建用户', msg, ok, v.get('name', ''))
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _password(self):
        row = self._require()
        if not row:
            return
        dlg = UserPasswordDialog(self, self.mode, row['name'])
        if dlg.exec_() != UserPasswordDialog.Accepted:
            return
        v = dlg.values()
        ok, msg = users.set_password(row['name'], v['password'], v['must_change'], v['unlock'])
        core.audit('修改用户密码', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _groups(self):
        row = self._require()
        if not row:
            return
        dlg = UserGroupsDialog(self, self.mode, row)
        if dlg.exec_() != UserGroupsDialog.Accepted:
            return
        v = dlg.values()
        ok, msg = users.set_groups(row['name'], v['primary'], v['extra_groups'])
        core.audit('修改用户组', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _expiry(self):
        row = self._require()
        if not row:
            return
        dlg = UserExpiryDialog(self, self.mode, row)
        if dlg.exec_() != UserExpiryDialog.Accepted:
            return
        v = dlg.values()
        ok, msg = users.set_expiry(row['name'], v['expire_date'], v['max_days'], v['warn_days'],
                                   v['inactive_days'], v['must_change'])
        core.audit('修改生效时间', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _policy(self):
        if not core.is_root():
            self.logi('修改全局密码规则需要管理员权限（请以管理员身份运行麒麟运管）', 'warn')
            return
        dlg = PasswordPolicyDialog(self, self.mode)
        if dlg.exec_() != PasswordPolicyDialog.Accepted:
            return
        v = dlg.values()
        desc = ('最小长度 %d 位；最少字符类别 %s；密码最长有效期 %s；最短使用 %s；到期前提醒 %d 天；'
                '历史密码不重复 %s') % (
            v['minlen'], ('%d 类' % v['minclass']) if v['minclass'] else '不限制',
            ('%d 天' % v['max_days']) if v['max_days'] else '永不过期',
            ('%d 天' % v['min_days']) if v['min_days'] else '不限制',
            v['warn_days'], ('最近 %d 次' % v['remember']) if v['remember'] else '不限制')
        if v.get('apply_existing'):
            desc += '；同时同步到已有普通账号'
        if not self.ask('将全局修改密码规则（写入 login.defs / pwquality.conf / PAM common-password）：\n\n'
                        '%s\n\n'
                        '保存后登录界面、passwd、sudo 改密以及本工具添加/修改密码会校验长度与字符类别；'
                        '历史密码由 PAM 在普通用户自助改密时校验（管理员重置/本工具改密不校验）。'
                        '修改前自动备份原配置。确认应用？' % desc):
            return
        ok, msg = users.set_password_policy(**v)
        core.audit('修改全局密码规则', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            self.refresh()

    def _lock(self):
        row = self._require()
        if not row:
            return
        if not self.ask('禁用账户「%s」？\n禁用后该用户不能登录（密码被锁定），可随时用「启用账户」恢复。' % row['name']):
            return
        ok, msg = users.lock_user(row['name'])
        core.audit('禁用用户', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _unlock(self):
        row = self._require()
        if not row:
            return
        ok, msg = users.unlock_user(row['name'])
        core.audit('启用用户', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _delete(self):
        row = self._require()
        if not row:
            return
        if row['name'] == 'root':
            self.logi('不能删除 root 账号', 'warn')
            return
        dlg = UserDeleteDialog(self, self.mode, row)
        if dlg.exec_() != UserDeleteDialog.Accepted:
            return
        v = dlg.values()
        ok, msg = users.delete_user(row['name'], v['remove_home'])
        core.audit('删除用户', msg, ok, row['name'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    # 双击行 → 在日志里给出详情（chage / id / 最后登录 / Samba）
    def build_extra(self):
        if self.table:
            self.table.doubleClicked.connect(self._detail)

    def _detail(self, *_):
        row = self._require()
        if not row:
            return
        info = users.user_info(row['name'])
        if not info:
            return
        self.logi('—— %s（UID %s，主目录 %s，Shell %s）——' % (info['name'], info['uid'], info['home'], info['shell']), 'info')
        self.logi('用户组：%s' % '、'.join(info['groups']), 'info')
        self.logi('状态：%s ｜ 生效：%s ｜ Samba 账号：%s' % (info['status'], info['effective'],
                                                     '有' if info['samba'] else '无'), 'info')
        for line in (info.get('chage') or '').splitlines():
            if line.strip():
                self.logi('  ' + line.strip(), 'info')
        if info.get('lastlog'):
            self.logi('最后登录：%s' % info['lastlog'], 'info')