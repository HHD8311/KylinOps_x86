# -*- coding: utf-8 -*-
"""系统信息、命令执行、审计日志、后台任务等基础设施。"""

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time

APP_NAME = '麒麟运管'
APP_VERSION = 'v2.6'

STATE_DIR = '/var/lib/kylinops' if os.geteuid() == 0 else os.path.expanduser('~/.local/share/kylinops')
AUDIT_FILE = os.path.join(STATE_DIR, 'audit.jsonl')
USER_AUDIT_FILE = os.path.expanduser('~/.local/share/kylinops/audit.jsonl')
BACKUP_DIR = os.path.join(STATE_DIR, 'backups')
CONFIG_FILE = os.path.join(STATE_DIR, 'config.json')


# ---------------------------------------------------------------- 基础判定
def is_root():
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def has(cmd):
    return shutil.which(cmd) is not None


def refresh_state_paths():
    """按「当前真实身份」重算运行态目录（提权后调用一次，保证数据写进 /var/lib/kylinops）。"""
    global STATE_DIR, AUDIT_FILE, USER_AUDIT_FILE, BACKUP_DIR, CONFIG_FILE
    STATE_DIR = '/var/lib/kylinops' if is_root() else os.path.expanduser('~/.local/share/kylinops')
    AUDIT_FILE = os.path.join(STATE_DIR, 'audit.jsonl')
    USER_AUDIT_FILE = os.path.expanduser('~/.local/share/kylinops/audit.jsonl')
    BACKUP_DIR = os.path.join(STATE_DIR, 'backups')
    CONFIG_FILE = os.path.join(STATE_DIR, 'config.json')
    return STATE_DIR


def sh(cmd, timeout=120, cwd=None, input_text=None):
    """执行 shell 命令，返回 (returncode, 输出文本)。"""
    try:
        p = subprocess.Popen(
            cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if input_text else None, cwd=cwd,
            start_new_session=True,
        )
        out, _ = p.communicate(input=input_text.encode() if input_text else None, timeout=timeout)
        text = (out or b'').decode('utf-8', 'replace')
        return p.returncode, text
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except Exception:
            pass
        return 124, '命令执行超时（%s 秒）' % timeout
    except Exception as exc:  # noqa
        return 1, '命令执行失败：%s' % exc


def read_file(path, default=''):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as fp:
            return fp.read()
    except Exception:
        return default


def ensure_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        return True
    except Exception:
        return False


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return '-'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return ('%.0f%s' % (n, unit)) if unit == 'B' else ('%.1f%s' % (n, unit))
        n /= 1024.0
    return '-'


# ---------------------------------------------------------------- 审计日志
_audit_lock = threading.Lock()


def audit(action, detail='', ok=True, target=''):
    item = {
        'time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'user': os.environ.get('SUDO_USER') or _current_user(),
        'action': action,
        'target': target,
        'detail': detail,
        'ok': bool(ok),
        'risk': _risk_of(action),
    }
    line = json.dumps(item, ensure_ascii=False)
    with _audit_lock:
        for path in (AUDIT_FILE, USER_AUDIT_FILE):
            try:
                ensure_dir(os.path.dirname(path))
                with open(path, 'a', encoding='utf-8') as fp:
                    fp.write(line + '\n')
                try:
                    os.chmod(path, 0o640)
                except Exception:
                    pass
            except Exception:
                continue
    return item


def _risk_of(action):
    high = ('删除', '禁用', '停止', '还原', '清空', '卸载')
    mid = ('新建', '修改', '启用', '启动', '导入', '放行')
    for k in high:
        if k in action:
            return '高'
    for k in mid:
        if k in action:
            return '中'
    return '低'


def read_audit(limit=800):
    rows = []
    for path in (AUDIT_FILE, USER_AUDIT_FILE):
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as fp:
                for line in fp:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            continue
    rows.sort(key=lambda r: r.get('time', ''))
    return rows[-limit:]


def _current_user():
    for key in ('SUDO_USER', 'USER', 'LOGNAME'):
        val = os.environ.get(key)
        if val:
            return val
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:
        return 'unknown'


# ---------------------------------------------------------------- 以登录用户身份跑图形程序
def _uid_name(uid):
    try:
        import pwd
        return pwd.getpwuid(int(uid)).pw_name
    except Exception:
        return ''


def session_user():
    """图形会话的真正主人（普通用户）。以 root 运行时要靠它把 GUI 交还给用户。"""
    for key in ('SUDO_USER', 'PKEXEC_USER'):
        name = os.environ.get(key, '')
        if name and name != 'root':
            return name
    uid = os.environ.get('PKEXEC_UID', '')
    if uid:
        name = _uid_name(uid)
        if name and name != 'root':
            return name
    # 监护父进程若还是普通用户，直接拿它的身份
    for pid in (os.getppid(), os.getpid()):
        try:
            name = _uid_name(os.stat('/proc/%d' % pid).st_uid)
            if name and name != 'root':
                return name
        except Exception:
            continue
    return _uid_name(1000) or ''


def user_home(name):
    try:
        import pwd
        return pwd.getpwnam(name).pw_dir
    except Exception:
        return '/home/%s' % name


def user_uid(name):
    try:
        import pwd
        return pwd.getpwnam(name).pw_uid
    except Exception:
        return 0


_SESSION_MARKS = ('ukui-session', 'ksmserver', 'peony-qt-desktop', 'Xorg', 'Xwayland',
                  'gnome-session', 'startdde', 'xfce4-session')


def _session_env(user):
    """把该用户图形会话的整套环境变量捞出来（root 进程默认没有，缺 QT_QPA_PLATFORMTHEME 就会丢图标主题）。

    优先用桌面文件管理器（peony-qt-desktop）的环境，它的变量最全；其余会话进程只用来补缺。
    """
    uid = user_uid(user)
    cands = []
    try:
        pids = [p for p in os.listdir('/proc') if p.isdigit()]
    except Exception:
        pids = []
    for pid in pids:
        try:
            if os.stat('/proc/%s' % pid).st_uid != uid:
                continue
            with open('/proc/%s/cmdline' % pid, 'rb') as fp:
                cmdline = fp.read().decode('utf-8', 'replace')
        except Exception:
            continue
        if not any(m in cmdline for m in _SESSION_MARKS):
            continue
        try:
            with open('/proc/%s/environ' % pid, 'rb') as fp:
                raw = fp.read().decode('utf-8', 'replace')
        except Exception:
            continue
        env = {}
        for item in raw.split('\x00'):
            if '=' not in item:
                continue
            k, v = item.split('=', 1)
            if k and v:
                env[k] = v
        if not env.get('DISPLAY'):
            continue
        score = 3 if 'peony-qt-desktop' in cmdline else (2 if 'ukui-session' in cmdline else 1)
        cands.append((score, env))
    cands.sort(key=lambda x: -x[0])
    merged = {}
    for _, env in cands:          # 高分优先，后面的只补缺
        for k, v in env.items():
            merged.setdefault(k, v)
    return merged


def run_as_user(cmd, user=None, timeout=20):
    """以登录用户身份执行命令（GUI 程序必须这样起，否则会丢图标主题、权限也不对）。"""
    if not is_root():
        return sh(cmd, timeout=timeout)
    user = user or session_user()
    if not user or user == 'root' or not has('runuser'):
        return sh(cmd, timeout=timeout)
    env = dict(_session_env(user))
    home = user_home(user)
    # 身份相关的一定要改写成目标用户，其余（XDG_DATA_DIRS / QT / GTK / 主题变量）整份沿用
    env['HOME'] = home
    env['USER'] = user
    env['LOGNAME'] = user
    env.setdefault('PATH', '/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin')
    env.setdefault('LANG', 'zh_CN.UTF-8')
    env.setdefault('XDG_RUNTIME_DIR', '/run/user/%d' % user_uid(user))
    # 麒麟桌面靠 ukui 平台主题取图标；缺了它文件管理器就会弹「无法获取系统图标主题」
    env.setdefault('QT_QPA_PLATFORMTHEME', 'ukui')
    env.setdefault('XDG_CURRENT_DESKTOP', 'UKUI')
    env.setdefault('DESKTOP_SESSION', 'ukui')
    if env.get('XAUTHORITY', '').startswith('/root/'):
        env['XAUTHORITY'] = home + env['XAUTHORITY'][5:]
    if env.get('DISPLAY', '').split('.')[0].count(':') == 0 and env.get('DISPLAY'):
        env['DISPLAY'] = ':' + env['DISPLAY'].split(':')[-1]
    for k in ('SUDO_USER', 'SUDO_UID', 'SUDO_GID', 'SUDO_COMMAND', 'PKEXEC_UID'):
        env.pop(k, None)
    pairs = ['%s=%s' % (k, v) for k, v in env.items()]
    quoted = ' '.join(_quote(p) for p in pairs)
    rc, out = sh('runuser -u %s -- env -i %s sh -c %s' % (_quote(user), quoted, _quote(cmd)),
                 timeout=timeout)
    return rc, out


def _quote(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def open_in_file_manager(path):
    """用登录用户的文件管理器打开目录。

    以 root 直接跑 peony/xdg-open 会弹「无法获取系统图标主题」的警告（GTK 主题在 root 下取不到），
    这里统一降到会话用户身份启动。
    """
    if not path:
        return False, '路径为空'
    if not os.path.exists(path):
        return False, '路径不存在：%s' % path
    if is_root():
        user = session_user()
        if user and user != 'root':
            rc, out = run_as_user('xdg-open %s >/dev/null 2>&1 &' % _quote(path),
                                  user=user, timeout=8)
            if rc == 0:
                return True, '已以 %s 身份打开：%s' % (user, path)
            return False, '打开失败（%s）：%s' % (user, (out or '').strip()[:200])
    rc, out = sh('xdg-open %s >/dev/null 2>&1 &' % _quote(path), timeout=8)
    return rc == 0, ('打开目录：%s' % path) if rc == 0 else (out or '').strip()[:200]


# ---------------------------------------------------------------- 配置读写
def load_config():
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as fp:
            return json.load(fp)
    except Exception:
        return {}


def save_config(data):
    ensure_dir(os.path.dirname(CONFIG_FILE))
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- 系统信息
class SysInfo(object):
    def __init__(self):
        self.refresh()

    def refresh(self):
        self.hostname = socket.gethostname()
        self.user = _current_user()
        self.root = is_root()
        self.arch = platform.machine()
        self.kernel = platform.release()
        rel = {}
        for line in read_file('/etc/os-release').splitlines():
            if '=' in line:
                k, v = line.split('=', 1)
                rel[k.strip()] = v.strip().strip('"')
        self.os_name = rel.get('PRETTY_NAME') or rel.get('NAME') or '银河麒麟'
        self.os_id = rel.get('ID', 'kylin')
        self.ip = self._primary_ip()
        self.net_type = self._net_type()
        self.workgroup, self.server_string = self._samba_global()

    @staticmethod
    def _primary_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('223.5.5.5', 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return '127.0.0.1'

    def _net_type(self):
        """读取麒麟安全中心的网络位置：公用网络 / 专用（办公）网络。"""
        mode = ''
        for line in read_file('/etc/kylin-firewall/kylin-firewall.conf').splitlines():
            s = line.strip()
            if s.lower().startswith('mode='):
                mode = s.split('=', 1)[1].strip().lower()
        # 1) iptables 中当前网卡实际挂的 KSC 链（需要 root，最准确）
        if is_root() and has('iptables'):
            rc, out = sh('iptables -S INPUT 2>/dev/null')
            if rc == 0:
                if 'KSC_PUBLIC_INPUT' in out and 'KSC_PRIVATE_INPUT' not in out:
                    return '公用网络'
                if 'KSC_PRIVATE_INPUT' in out and 'KSC_PUBLIC_INPUT' not in out:
                    return '专用网络'
        # 2) 退回配置文件里启用的模式（标准权限下也能读）
        if mode == 'public':
            return '公用网络'
        if mode == 'private':
            return '专用网络'
        if mode == 'off':
            return '防火墙已关闭'
        if mode == 'all':
            return '公用+专用'
        return '未知'

    @staticmethod
    def _samba_global():
        wg, ss = 'WORKGROUP', ''
        for line in read_file('/etc/samba/smb.conf').splitlines():
            s = line.strip()
            if s.lower().startswith('workgroup'):
                wg = s.split('=', 1)[1].strip()
            elif s.lower().startswith('server string'):
                ss = s.split('=', 1)[1].strip()
        return wg, ss

    @property
    def unc_root(self):
        return '\\\\%s' % self.hostname.upper()

    def summary(self):
        return {
            'hostname': self.hostname, 'ip': self.ip, 'os': self.os_name,
            'kernel': self.kernel, 'arch': self.arch, 'net': self.net_type,
        }


# ---------------------------------------------------------------- 提权重启
def relaunch_as_root(argv=None):
    """兼容旧调用：提权并重启自身（走 privilege 里的 pkexec / sudo 链路）。"""
    from . import privilege
    ok, _ = privilege._try_pkexec()
    if ok:
        return True
    ok, _ = privilege._try_sudo_nopasswd()
    return ok


# ---------------------------------------------------------------- 后台任务
class Task(object):
    def __init__(self, tid, name, fn):
        self.id = tid
        self.name = name
        self.fn = fn
        self.state = 'queued'      # queued / running / done / failed
        self.result = None
        self.error = ''
        self.started = time.time()
        self.ended = None

    def elapsed(self):
        end = self.ended or time.time()
        return max(0.0, end - self.started)

    def as_row(self):
        state_cn = {'queued': '排队中', 'running': '执行中', 'done': '已完成', 'failed': '失败'}[self.state]
        return [time.strftime('%H:%M:%S', time.localtime(self.started)), self.name,
                state_cn, '%.1fs' % self.elapsed(), self.error or '']


class TaskCenter(object):
    """极简后台任务中心：线程池 + 进度查询，供「任务中心」页展示。"""

    def __init__(self):
        self.tasks = []
        self._seq = 0
        self._lock = threading.Lock()

    def submit(self, name, fn):
        with self._lock:
            self._seq += 1
            task = Task(self._seq, name, fn)
            self.tasks.append(task)
        threading.Thread(target=self._run, args=(task,), daemon=True).start()
        return task

    def _run(self, task):
        task.state = 'running'
        try:
            task.result = task.fn()
            task.state = 'done'
        except Exception as exc:  # noqa
            task.error = str(exc)
            task.state = 'failed'
        finally:
            task.ended = time.time()

    def rows(self, limit=80):
        with self._lock:
            return [t.as_row() for t in self.tasks[-limit:][::-1]]

    def running(self):
        with self._lock:
            return [t for t in self.tasks if t.state in ('queued', 'running')]
