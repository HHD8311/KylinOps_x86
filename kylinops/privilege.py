# -*- coding: utf-8 -*-
"""启动即取最高权限（root）。

策略（按顺序尝试，成功一个就退出当前进程，把界面交给 root 进程）：

1. 已经是 root —— 直接运行；
2. sudo 已配置免密（NOPASSWD）—— 静默 `sudo -n` 重启，用户完全无感；
3. pkexec（麒麟自带 polkit，桌面会话里有认证代理）—— 弹麒麟认证框；
4. 图形化 sudo 密码框 —— 自己画一个 Qt 输入框，用 `sudo -S` 拿到 root；
   （这一步专治 pkexec 报 `Error creating textual authentication agent ... /dev/tty`
    的情况，比如从 systemd-run / 终端无 tty 环境启动时）
5. 以上全部失败 —— 给出明确原因，允许用户选择「以标准权限继续」或退出。

测试 / 无人值守场景可以用环境变量 KYLINOPS_NO_ELEVATE=1 或参数 --no-elevate 跳过提权。
"""

import os
import shutil
import subprocess
import sys
import time

ENV_KEYS = (
    'DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'XDG_SESSION_TYPE',
    'XDG_CURRENT_DESKTOP', 'DESKTOP_SESSION', 'DBUS_SESSION_BUS_ADDRESS',
    'LANG', 'LANGUAGE', 'LC_ALL',
    'QT_QPA_PLATFORM', 'QT_AUTO_SCREEN_SCALE_FACTOR', 'QT_ENABLE_HIGHDPI_SCALING',
    'QT_SCALE_FACTOR', 'GDK_SCALE',
)

# 提权后新进程带上的标记：避免二次提权死循环
ELEVATED_FLAG = '--elevated'
WAIT_OK = 2.6          # 子进程存活超过这个秒数，视为「界面已拉起」
LAST_ERROR = ''
CHILD = None           # 提权成功后的子进程（父进程留着当「监护人」，避免 systemd cgroup 把子进程一起收掉）


def _watch_child(timeout=None):
    """父进程留着等 root 子进程退出：既能让桌面环境把它当同一个任务，也避免被 cgroup 连带杀掉。"""
    if CHILD is None:
        return
    try:
        CHILD.wait(timeout=timeout)
    except Exception:
        pass


def is_root():
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def _env_pairs():
    pairs = []
    for key in ENV_KEYS:
        val = os.environ.get(key)
        if val:
            pairs.append('%s=%s' % (key, val))
    pairs.append('KYLINOPS_ELEVATED=1')
    return pairs


def _self_argv():
    """要重新执行自己的命令（打包后是单文件可执行程序，源码运行时是 python3 脚本）。"""
    if getattr(sys, 'frozen', False):
        base = [sys.executable]
    else:
        base = [sys.executable, os.path.abspath(sys.argv[0])]
    extra = [a for a in sys.argv[1:] if a not in (ELEVATED_FLAG,)]
    return base + extra + [ELEVATED_FLAG]


def _wait_launched(proc):
    """等待若干秒：进程还活着 = 界面已起来；提前退出 = 失败，返回输出。"""
    global CHILD
    deadline = time.time() + WAIT_OK
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        time.sleep(0.15)
    if proc.poll() is None:
        CHILD = proc
        return True, ''
    out = ''
    try:
        out = (proc.stdout.read() or b'').decode('utf-8', 'replace')
    except Exception:
        pass
    return False, out.strip()


def _try_sudo_nopasswd():
    """sudo 免密：静默重启自己的图形界面（安装脚本写入 sudoers 后，打开即 root，无任何弹窗）。"""
    if not shutil.which('sudo'):
        return False, '未找到 sudo'
    args = [a for a in sys.argv[1:] if a != ELEVATED_FLAG] + [ELEVATED_FLAG]
    candidates = []
    wrapper = '/usr/local/bin/kylinops-root'
    if os.path.exists(wrapper):
        candidates.append(['sudo', '-n', '-E', wrapper] + args)
    candidates.append(['sudo', '-n', 'env'] + _env_pairs() + _self_argv())
    last = ''
    for cmd in candidates:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        except Exception as exc:  # noqa
            last = 'sudo 启动失败：%s' % exc
            continue
        ok, out = _wait_launched(proc)
        if ok:
            return True, ''
        last = out or 'sudo 免密启动被拒绝'
    return False, last


def _try_pkexec():
    """pkexec：桌面会话里有 polkit 认证代理时会弹麒麟原生认证框。"""
    pk = shutil.which('pkexec')
    if not pk:
        return False, '未安装 pkexec'
    if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        return False, '当前没有图形显示，pkexec 无法弹认证框'
    try:
        proc = subprocess.Popen([pk, 'env'] + _env_pairs() + _self_argv(),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)
    except Exception as exc:  # noqa
        return False, 'pkexec 启动失败：%s' % exc
    ok, out = _wait_launched(proc)
    if ok:
        return True, ''
    return False, out or 'pkexec 退出（错误码 %s）' % proc.returncode


def _quick(cmd, input_text=None, timeout=12):
    try:
        p = subprocess.run(cmd, input=(input_text.encode() if input_text else None),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.returncode, (p.stdout or b'').decode('utf-8', 'replace')
    except Exception as exc:  # noqa
        return 1, str(exc)


def verify_sudo_password(password):
    """校验 sudo 密码（不会在系统里留下可见提示）。"""
    rc, out = _quick(['sudo', '-S', '-p', '', '-v'], input_text=password + '\n', timeout=20)
    return rc == 0, out


def _relaunch_with_sudo(password):
    try:
        proc = subprocess.Popen(['sudo', '-S', '-p', '', 'env'] + _env_pairs() + _self_argv(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except Exception as exc:  # noqa
        return False, 'sudo 启动失败：%s' % exc
    try:
        proc.stdin.write((password + '\n').encode('utf-8'))
        proc.stdin.flush()
    except Exception:
        pass
    return _wait_launched(proc)


# ------------------------------------------------------------------ 界面
def _ask_password(app, reason):
    """图形化 sudo 密码框（不依赖 polkit 代理，当前用户有 sudo 权限即可）。"""
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                                 QPushButton, QVBoxLayout)

    class _Dialog(QDialog):
        def __init__(self):
            super(_Dialog, self).__init__()
            self.setWindowTitle('麒麟运管 · 需要管理员权限')
            self.setMinimumWidth(460)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(22, 18, 22, 16)
            lay.setSpacing(10)

            title = QLabel('麒麟运管需要管理员（root）权限运行')
            title.setWordWrap(True)
            f = title.font()
            f.setPixelSize(18)
            f.setBold(True)
            title.setFont(f)
            lay.addWidget(title)

            tip = QLabel('共享、服务、防火墙、防火墙放行、打印队列等操作都要改系统文件。\n'
                         '请输入当前用户 %s 的登录密码，程序会以 root 身份重新启动。\n'
                         '（若想彻底免密码，见「使用说明」里的 sudoers / polkit 一节）'
                         % (os.environ.get('USER') or os.environ.get('LOGNAME') or '当前用户'))
            tip.setWordWrap(True)
            lay.addWidget(tip)

            if reason:
                why = QLabel('提示：自动提权未成功（%s），改为手动输入密码。' % reason)
                why.setWordWrap(True)
                why.setStyleSheet('color:#E9932F;')
                lay.addWidget(why)

            self.edit = QLineEdit()
            self.edit.setEchoMode(QLineEdit.Password)
            self.edit.setPlaceholderText('登录密码')
            self.edit.setMinimumHeight(32)
            self.edit.returnPressed.connect(self.accept)
            lay.addWidget(self.edit)

            row = QHBoxLayout()
            row.addStretch(1)
            cancel = QPushButton('取消并退出')
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel)
            ok = QPushButton('以管理员身份启动')
            ok.setObjectName('Primary')
            ok.setDefault(True)
            ok.clicked.connect(self.accept)
            row.addWidget(ok)
            lay.addLayout(row)

        def password(self):
            return self.edit.text()

    dlg = _Dialog()
    dlg.setAttribute(Qt.WA_DeleteOnClose, False)
    for _ in range(3):
        if dlg.exec_() != QDialog.Accepted:
            return None
        pwd = dlg.password()
        if not pwd:
            continue
        ok, out = verify_sudo_password(pwd)
        if ok:
            return pwd
        low = (out or '').lower()
        if 'not in the sudoers' in low or '不在 sudoers' in (out or ''):
            QMessageBox.critical(dlg, '无法提权', '当前用户不在 sudoers 里，无法获得管理员权限。\n%s' % out)
            return None
        QMessageBox.warning(dlg, '密码不正确', '密码校验失败，请重新输入。')
    return None


def ensure_root(app, argv=None, interactive=True):
    """确保以 root 运行。

    返回 True  —— 继续以当前身份跑界面（已经是 root，或用户选择标准权限继续）；
    返回 False —— 已经成功拉起 root 进程 / 用户取消，当前进程应直接退出。
    """
    global LAST_ERROR
    if is_root():
        return True
    if os.environ.get('KYLINOPS_NO_ELEVATE') == '1' or '--no-elevate' in (argv or sys.argv):
        return True
    if ELEVATED_FLAG in (argv or sys.argv):
        # 已经提权过一次还是普通用户，说明提权链路有问题，避免死循环
        return True

    reasons = []

    ok, out = _try_sudo_nopasswd()
    if ok:
        _watch_child()
        return False
    reasons.append(out or 'sudo 免密不可用')

    ok, out = _try_pkexec()
    if ok:
        _watch_child()
        return False
    reasons.append(out or 'pkexec 不可用')

    reason = '；'.join([r for r in reasons if r])[:180]
    LAST_ERROR = reason

    if not interactive:
        return True

    pwd = _ask_password(app, reason)
    if not pwd:
        from PyQt5.QtWidgets import QMessageBox
        box = QMessageBox()
        box.setWindowTitle('未获得管理员权限')
        box.setIcon(QMessageBox.Warning)
        box.setText('没有以管理员身份启动，程序将无法修改共享、服务、防火墙等系统配置。')
        box.setInformativeText('要退出程序吗？\n（选「否」则用标准权限继续，只能查看）')
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.Yes)
        return box.exec_() == QMessageBox.No

    ok, out = _relaunch_with_sudo(pwd)
    if ok:
        _watch_child()
        return False
    from PyQt5.QtWidgets import QMessageBox
    QMessageBox.critical(None, '提权失败', '以 root 启动失败：\n%s' % (out or '未知原因'))
    return False


def describe_elevation():
    """给「设置与关于」页用的说明文字。"""
    if is_root():
        via = 'sudo 免密' if os.environ.get('KYLINOPS_ELEVATED') else '直接以 root 启动'
        return '已获得最高权限（root，%s）' % via
    return '当前为标准权限（可查看，不能修改系统配置）'
