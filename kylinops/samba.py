# -*- coding: utf-8 -*-
"""共享管家后端：完全基于银河麒麟自带的 Samba（smb.conf + usershare + CUPS）实现。

对应关系（Windows 习惯 -> 麒麟实现）：
    共享文件夹          -> /etc/samba/smb.conf 中的共享段 / net usershare（文件管理器「共享」）
    共享权限            -> read only / valid users / guest ok
    Samba 用户          -> pdbedit / smbpasswd（独立于系统用户的 Samba 账号库）
    在线会话 / 打开文件 -> smbstatus -b / -L
    共享打印机          -> CUPS（lpstat/lpadmin）+ smb.conf 的 [printers]
    网络发现            -> smbd + nmbd + avahi-daemon（麒麟安全中心需放行 139/445）
    映射网络驱动器      -> gio mount smb://  /  mount.cifs
"""

import os
import re
import shutil
import subprocess
import time

from . import core

SMB_CONF = '/etc/samba/smb.conf'
SYSTEM_SECTIONS = ('global', 'homes', 'printers', 'print$')
PRINT_SECTIONS = ('printers', 'print$')


# ---------------------------------------------------------------- 配置模型
class Section(object):
    def __init__(self, name, lines):
        self.name = name          # 原始段名，global 为 'global'
        self.lines = lines        # 原始行（含段头）

    def option(self, key, default=''):
        key = key.lower()
        for line in self.lines[1:]:
            s = line.strip()
            if not s or s[0] in '#;':
                continue
            if '=' in s:
                k, v = s.split('=', 1)
                if k.strip().lower() == key:
                    return v.strip()
        return default

    def set_option(self, key, value):
        key_l = key.lower()
        for idx in range(1, len(self.lines)):
            s = self.lines[idx].strip()
            if not s or s[0] in '#;':
                continue
            if '=' in s:
                k = s.split('=', 1)[0].strip()
                if k.lower() == key_l:
                    self.lines[idx] = '   %s = %s\n' % (key, value)
                    return
        if not self.lines[-1].endswith('\n'):
            self.lines[-1] += '\n'
        self.lines.append('   %s = %s\n' % (key, value))

    def remove_option(self, key):
        key_l = key.lower()
        keep = [self.lines[0]]
        for line in self.lines[1:]:
            s = line.strip()
            if s and s[0] not in '#;' and '=' in s and s.split('=', 1)[0].strip().lower() == key_l:
                continue
            keep.append(line)
        self.lines = keep

    def text(self):
        return ''.join(self.lines)


class SmbConf(object):
    def __init__(self, path=SMB_CONF):
        self.path = path
        self.raw = core.read_file(path)
        self.sections = []
        self._parse()

    def _parse(self):
        cur = None
        for line in self.raw.splitlines(True):
            s = line.strip()
            if s.startswith('[') and s.endswith(']'):
                cur = Section(s[1:-1].strip(), [line])
                self.sections.append(cur)
            elif cur is None:
                if not self.sections:
                    cur = Section('__preamble__', [line])
                    self.sections.append(cur)
                else:
                    cur.lines.append(line)
            else:
                cur.lines.append(line)

    # -- 查询
    @property
    def global_section(self):
        for sec in self.sections:
            if sec.name.lower() == 'global':
                return sec
        return None

    def section(self, name):
        for sec in self.sections:
            if sec.name.lower() == name.lower():
                return sec
        return None

    def real_shares(self):
        return [s for s in self.sections
                if s.name != '__preamble__' and s.name.lower() not in SYSTEM_SECTIONS]

    def text(self):
        return ''.join(s.text() for s in self.sections)

    # -- 修改
    def add_section(self, name, options):
        if self.sections and not self.sections[-1].text().endswith('\n'):
            self.sections[-1].lines[-1] += '\n'
        lines = ['\n[%s]\n' % name]
        for k, v in options:
            lines.append('   %s = %s\n' % (k, v))
        self.sections.append(Section(name, lines))

    def remove_section(self, name):
        self.sections = [s for s in self.sections if s.name.lower() != name.lower()]


def _bool(v, default=False):
    if v is None:
        return default
    return str(v).strip().lower() in ('yes', 'true', '1', 'on')


class Share(object):
    """一条共享记录（smb.conf 或 usershare）。"""

    def __init__(self, name, options, source='conf', raw_acl=''):
        self.name = name
        self.options = dict(options or {})
        self.source = source      # conf / usershare
        self.raw_acl = raw_acl

    # 字段
    @property
    def path(self):
        return self.options.get('path', '')

    @property
    def comment(self):
        return self.options.get('comment', '')

    @property
    def read_only(self):
        return _bool(self.options.get('read only', 'yes'), True)

    @property
    def guest_ok(self):
        return _bool(self.options.get('guest ok', 'no'), False)

    @property
    def valid_users(self):
        return self.options.get('valid users', '')

    @property
    def printable(self):
        return _bool(self.options.get('printable', 'no'), False)

    @property
    def available(self):
        return _bool(self.options.get('available', 'yes'), True)

    @property
    def is_system(self):
        low = self.name.lower()
        if low in SYSTEM_SECTIONS:
            return True
        return self.printable or self.path in ('/var/spool/samba', '/var/lib/samba/printers')

    @property
    def is_hidden(self):
        return self.name.endswith('$')

    @property
    def perm_text(self):
        mode = '只读' if self.read_only else '读写'
        if self.valid_users:
            who = '指定用户'
        elif self.guest_ok:
            who = '所有人(免密)'
        else:
            who = '所有账号'
        return '%s · %s' % (mode, who)

    @property
    def type_text(self):
        if self.printable or self.name.lower() in PRINT_SECTIONS:
            return '打印机'
        if self.source == 'usershare':
            return '用户共享'
        return '磁盘' if not self.is_system else '系统'

    def to_row(self, sessions_count=0):
        return [
            self.name,
            self.path,
            self.perm_text,
            self.type_text,
            ('%d 个连接' % sessions_count) if sessions_count else '—',
            self.comment or ('%s共享' % ('系统隐藏 ' if self.is_hidden else '')),
        ]


# ---------------------------------------------------------------- 服务操作
def service_state(name):
    rc, out = core.sh('systemctl is-active %s 2>/dev/null' % name)
    active = out.strip().splitlines()[0] if out.strip() else 'inactive'
    rc2, out2 = core.sh('systemctl is-enabled %s 2>/dev/null' % name)
    enabled = out2.strip().splitlines()[0] if out2.strip() else 'disabled'
    return active, enabled


def restart_samba():
    if not core.is_root():
        return False, '需要管理员权限'
    rc, out = core.sh('systemctl enable smbd >/dev/null 2>&1; systemctl reload smbd 2>/dev/null || systemctl restart smbd', 90)
    active, _ = service_state('smbd')
    if active != 'active':
        rc2, out2 = core.sh('systemctl restart smbd 2>&1', 90)
        active, _ = service_state('smbd')
        out = out + out2
    # nmbd 用于局域网名称广播，跟着 smbd 一起拉起（存在时才操作）
    if core.has('nmbd'):
        core.sh('systemctl enable nmbd >/dev/null 2>&1; systemctl restart nmbd 2>/dev/null')
    return active == 'active', out.strip() or ('smbd 已重新加载' if active == 'active' else 'smbd 未能启动')


def validate_conf(text=None):
    """用 testparm 校验配置语法。"""
    path = SMB_CONF
    tmp = None
    if text is not None:
        tmp = '/tmp/kylinops-smbcheck-%d.conf' % os.getpid()
        try:
            with open(tmp, 'w', encoding='utf-8') as fp:
                fp.write(text)
            path = tmp
        except Exception as exc:  # noqa
            return False, '临时文件写入失败：%s' % exc
    rc, out = core.sh('testparm -s %s 2>&1' % path, 30)
    if tmp:
        try:
            os.remove(tmp)
        except Exception:
            pass
    ok = ('Loaded services file OK' in out) or (rc == 0 and 'Error' not in out and '错误' not in out)
    return ok, out.strip()


def backup_conf():
    core.ensure_dir(core.BACKUP_DIR)
    dst = os.path.join(core.BACKUP_DIR, 'smb.conf.%s.bak' % time.strftime('%Y%m%d-%H%M%S'))
    try:
        shutil.copy2(SMB_CONF, dst)
        return dst
    except Exception:
        return ''


def write_conf(text):
    """备份 -> 校验 -> 原子写入。返回 (ok, message, backup_path)"""
    ok, msg = validate_conf(text)
    if not ok:
        return False, '配置校验未通过，已放弃写入：\n%s' % msg, ''
    bak = backup_conf()
    tmp = SMB_CONF + '.kylinops.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fp:
            fp.write(text)
        os.chmod(tmp, 0o644)
        shutil.move(tmp, SMB_CONF)
    except Exception as exc:  # noqa
        return False, '写入 %s 失败：%s' % (SMB_CONF, exc), bak
    return True, '配置已保存' + ('（备份：%s）' % bak if bak else ''), bak


# ---------------------------------------------------------------- 用户共享（usershare）
def list_usershares():
    items = []
    rc, out = core.sh('net usershare list -l 2>/dev/null')
    if rc != 0:
        return items
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        name, path, acl = parts[0], parts[1], parts[-1]
        comment = ' '.join(parts[2:-1])
        opts = {'path': path, 'comment': comment}
        if acl.lower().startswith('everyone:f') or ':f' in acl.lower():
            opts['read only'] = 'no'
        else:
            opts['read only'] = 'yes'
        if 'guest_ok=y' in line or 'guest_ok = y' in line:
            opts['guest ok'] = 'yes'
        items.append(Share(name, opts, source='usershare', raw_acl=acl))
    return items


def add_usershare(name, path, comment, read_only, guest_ok, valid_users=''):
    who = valid_users or 'Everyone'
    acl = '%s:%s' % (who, 'R' if read_only else 'F')
    cmd = 'net usershare add %s %s %s %s %s' % (
        _q(name), _q(path), _q(comment or ''), _q(acl), 'guest_ok=%s' % ('y' if guest_ok else 'n'))
    rc, out = core.sh(cmd, 30)
    return rc == 0, out.strip()


def del_usershare(name):
    rc, out = core.sh('net usershare delete %s' % _q(name), 30)
    return rc == 0, out.strip()


def usershare_enabled():
    conf = SmbConf()
    g = conf.global_section
    if not g:
        return False
    path = g.option('usershare path', '/var/lib/samba/usershares')
    return os.path.isdir(path)


# ---------------------------------------------------------------- 共享 CRUD
def load_shares(include_system=False):
    conf = SmbConf()
    shares = []
    for sec in conf.real_shares():
        options = {}
        for line in sec.lines[1:]:
            s = line.strip()
            if not s or s[0] in '#;' or '=' not in s:
                continue
            k, v = s.split('=', 1)
            options[k.strip().lower()] = v.strip()
        share = Share(sec.name, options, source='conf')
        shares.append(share)
    shares.extend(list_usershares())
    if include_system:
        for name in ('homes', 'printers', 'print$'):
            sec = conf.section(name)
            if sec:
                options = {}
                for line in sec.lines[1:]:
                    s = line.strip()
                    if not s or s[0] in '#;' or '=' not in s:
                        continue
                    k, v = s.split('=', 1)
                    options[k.strip().lower()] = v.strip()
                shares.append(Share(name, options, source='conf'))
    return shares


def ensure_share_perms(path, read_only):
    """读写共享至少要给目录组写权限，否则 Windows 上能进不能写。"""
    if read_only or not path or not os.path.isdir(path):
        return
    try:
        core.sh('chgrp users %s 2>/dev/null; chmod 2775 %s 2>/dev/null' % (_q(path), _q(path)))
    except Exception:
        pass


def create_share(name, path, comment, read_only, guest_ok, valid_users, hidden=False,
                 source='conf', browseable=True):
    """新建共享：source=conf 写 smb.conf；source=usershare 走 net usershare（与文件管理器一致）。"""
    if not name:
        return False, '共享名不能为空'
    if not path or not os.path.isdir(path):
        return False, '本地路径不存在：%s' % path
    if source == 'usershare':
        return add_usershare(name, path, comment, read_only, guest_ok, valid_users)

    conf = SmbConf()
    if conf.section(name):
        return False, '已存在同名共享：%s' % name
    options = [
        ('comment', comment or ''),
        ('path', path),
        ('browseable', 'yes' if (browseable and not hidden) else 'no'),
        ('read only', 'yes' if read_only else 'no'),
        ('guest ok', 'yes' if guest_ok else 'no'),
    ]
    if valid_users and not guest_ok:
        options.append(('valid users', valid_users))
    options += [('create mask', '0664'), ('directory mask', '0775'), ('available', 'yes')]
    conf.add_section(name, options)
    ok, msg, _ = write_conf(conf.text())
    if not ok:
        return False, msg
    ensure_share_perms(path, read_only)
    ok2, msg2 = restart_samba()
    return True, '共享「%s」已创建。%s' % (name, msg2 if not ok2 else '')


def update_share(orig_name, name, path, comment, read_only, guest_ok, valid_users, hidden=False,
                 source='conf', browseable=True):
    if source == 'usershare':
        if orig_name and orig_name != name:
            del_usershare(orig_name)
        return add_usershare(name, path, comment, read_only, guest_ok, valid_users)
    conf = SmbConf()
    sec = conf.section(orig_name)
    if not sec:
        return False, '找不到共享：%s' % orig_name
    if name and name.lower() != orig_name.lower():
        if conf.section(name):
            return False, '已存在同名共享：%s' % name
        sec.name = name
        sec.lines[0] = '[%s]\n' % name
    sec.set_option('comment', comment or '')
    sec.set_option('path', path)
    sec.set_option('browseable', 'yes' if (browseable and not hidden) else 'no')
    sec.set_option('read only', 'yes' if read_only else 'no')
    sec.set_option('guest ok', 'yes' if guest_ok else 'no')
    if valid_users and not guest_ok:
        sec.set_option('valid users', valid_users)
    else:
        sec.remove_option('valid users')
    ok, msg, _ = write_conf(conf.text())
    if not ok:
        return False, msg
    ensure_share_perms(path, read_only)
    ok2, msg2 = restart_samba()
    return True, '共享「%s」已更新。%s' % (name, msg2 if not ok2 else '')


def delete_share(share):
    if share.source == 'usershare':
        return del_usershare(share.name)
    conf = SmbConf()
    if not conf.section(share.name):
        return False, '找不到共享：%s' % share.name
    conf.remove_section(share.name)
    ok, msg, _ = write_conf(conf.text())
    if not ok:
        return False, msg
    ok2, msg2 = restart_samba()
    return True, '共享「%s」已删除。%s' % (share.name, msg2 if not ok2 else '')


# ---------------------------------------------------------------- Samba 用户
def list_samba_users():
    rc, out = core.sh('pdbedit -L 2>/dev/null')
    users = []
    if rc != 0:
        return users
    for line in out.splitlines():
        line = line.strip()
        if not line or ':' not in line:
            continue
        parts = line.split(':')
        users.append({'name': parts[0], 'uid': parts[1] if len(parts) > 1 else '',
                      'fullname': parts[2] if len(parts) > 2 else ''})
    return users


def list_unix_users():
    rc, out = core.sh("awk -F: '$3>=1000 && $3<65000 && $7!~/nologin|false/ {print $1\":\"$3\":\"$5}' /etc/passwd")
    users = []
    if rc == 0:
        for line in out.splitlines():
            parts = line.split(':')
            if len(parts) >= 3:
                users.append({'name': parts[0], 'uid': parts[1], 'fullname': parts[2]})
    return users


def add_samba_user(username, password):
    """新建/更新 Samba 账号：smbpasswd -s -a 从标准输入读密码（需系统用户已存在）。"""
    if not username or not password:
        return False, '用户名和密码不能为空'
    rc, out = core.sh('id -u %s >/dev/null 2>&1' % _q(username))
    if rc != 0:
        return False, '系统中不存在用户「%s」，请先创建系统账号（控制面板→用户账户）' % username
    cmd = "printf '%%s\\n%%s\\n' %s %s | smbpasswd -s -a %s" % (_q(password), _q(password), _q(username))
    rc, out = core.sh(cmd, 30)
    if rc != 0:
        return False, out.strip() or '设置 Samba 密码失败'
    core.sh('smbpasswd -e %s >/dev/null 2>&1' % _q(username))
    return True, 'Samba 用户「%s」已就绪' % username


def set_samba_password(username, password):
    cmd = "printf '%%s\\n%%s\\n' %s %s | smbpasswd -s %s" % (_q(password), _q(password), _q(username))
    rc, out = core.sh(cmd, 30)
    return rc == 0, out.strip() or ('密码已更新' if rc == 0 else '修改失败')


def delete_samba_user(username):
    rc, out = core.sh('smbpasswd -x %s 2>&1' % _q(username), 30)
    return rc == 0, out.strip()


def toggle_samba_user(username, enable):
    flag = '-e' if enable else '-d'
    rc, out = core.sh('smbpasswd %s %s 2>&1' % (flag, _q(username)), 30)
    return rc == 0, out.strip()


# ---------------------------------------------------------------- 会话 / 连接
def sessions():
    """smbstatus -b: pid, username, group, machine, protocol"""
    rc, out = core.sh('smbstatus -b 2>/dev/null')
    rows = []
    if rc != 0:
        return rows
    started = False
    for line in out.splitlines():
        if line.startswith('-----'):
            started = True
            continue
        if not started:
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[0].isdigit():
            rows.append({'pid': parts[0], 'user': parts[1], 'group': parts[2],
                         'machine': parts[3], 'proto': parts[-1]})
    return rows


def open_files():
    """smbstatus -L: 打开的文件 / 锁"""
    rc, out = core.sh('smbstatus -L 2>/dev/null')
    rows = []
    if rc != 0:
        return rows
    started = False
    for line in out.splitlines():
        if line.startswith('-----'):
            started = True
            continue
        if not started:
            continue
        parts = line.split(None, 5)
        if len(parts) >= 5 and parts[0].isdigit():
            rows.append({'pid': parts[0], 'user': parts[1], 'mode': parts[2],
                         'oplock': parts[3], 'file': parts[-1]})
    return rows


def share_session_count():
    counts = {}
    for s in sessions():
        counts[s['user']] = counts.get(s['user'], 0) + 1
    return counts


# ---------------------------------------------------------------- 打印机
def cups_printers():
    rc, out = core.sh('lpstat -p 2>/dev/null')
    printers = []
    if rc == 0:
        for line in out.splitlines():
            m = re.match(r'printer (\S+) (.*)', line.strip())
            if m:
                printers.append({'name': m.group(1), 'state': m.group(2).strip()})
    return printers


def printer_shared_in_samba(printer):
    conf = SmbConf()
    if conf.section(printer):
        return True
    sec = conf.section('printers')
    return bool(sec) and _bool(sec.option('printable', 'no'))


def samba_printer_count():
    n = 0
    conf = SmbConf()
    for pr in cups_printers():
        if conf.section(pr['name']):
            n += 1
    return n


def enable_printer_sharing(enable):
    """通过 Samba 共享本机 CUPS 打印机：确保 [printers] 段 + printing=cups。"""
    if not core.is_root():
        return False, '需要管理员权限'
    conf = SmbConf()
    g = conf.global_section
    if g is None:
        return False, 'smb.conf 缺少 [global] 段'
    sec = conf.section('printers')
    if enable:
        g.set_option('printing', 'cups')
        g.set_option('load printers', 'yes')
        if sec is None:
            conf.add_section('printers', [
                ('comment', 'All Printers'), ('path', '/var/spool/samba'),
                ('browseable', 'yes'), ('guest ok', 'no'), ('printable', 'yes'),
            ])
        else:
            sec.set_option('printable', 'yes')
            sec.set_option('browseable', 'yes')
        ok, msg, _ = write_conf(conf.text())
        if not ok:
            return False, msg
        restart_samba()
        return True, '已开启打印机共享（CUPS 打印机将出现在网络共享中）'
    # 关闭
    if sec is not None:
        sec.set_option('printable', 'no')
        sec.set_option('browseable', 'no')
    if g is not None:
        g.set_option('load printers', 'no')
    ok, msg, _ = write_conf(conf.text())
    if not ok:
        return False, msg
    restart_samba()
    return True, '已关闭打印机共享'


# ---------------------------------------------------------------- 挂载远程共享
def mount_remote(host, share, user='', password='', mountpoint=''):
    """优先用 gio（用户空间，等同文件管理器，以登录用户身份执行），失败再用 mount.cifs。"""
    if not host or not share:
        return False, '请先填写服务器和共享名'
    uri = 'smb://%s%s/%s' % ((user + '@') if user else '', host, share)
    if core.has('gio'):
        # 以登录用户身份挂载：root 的 gvfs 会话文件管理器里看不到
        rc, out = core.run_as_user('gio mount %s 2>&1' % _q(uri), timeout=25)
        if rc == 0:
            rc2, out2 = core.run_as_user('gio mount -l 2>/dev/null | grep -A1 %s' % _q(uri),
                                         timeout=15)
            loc = ''
            for line in (out2 or '').splitlines():
                line = line.strip()
                if line.startswith('mount:') or 'smb-share' in line:
                    loc = line
                    break
            return True, '已挂载：%s\n%s\n在「文件管理器 → 其他位置 → 网络」里可以直接打开。' % (
                uri, loc or (out or '').strip()[:200])
        gio_err = (out or '').strip()[:300]
    else:
        gio_err = '系统没有 gio'
    if not mountpoint:
        return False, '挂载失败：%s\n如果对方需要账号密码，请填「挂载点」（如 /mnt/share）改用 mount.cifs。' % gio_err
    if not core.is_root():
        return False, '使用 mount.cifs 需要管理员权限'
    if not user:
        return False, 'mount.cifs 需要填写用户名'
    core.ensure_dir(mountpoint)
    opts = 'username=%s,password=%s,iocharset=utf8,vers=3.0' % (user, password)
    rc, out = core.sh('mount -t cifs -o %s //%s/%s %s 2>&1' % (_q(opts), host, share, _q(mountpoint)), 40)
    return rc == 0, out.strip() or ('已挂载到 %s' % mountpoint)


# ---------------------------------------------------------------- 网络位置（麒麟安全中心 KSC）
FIREWALL_CONF = '/etc/kylin-firewall/kylin-firewall.conf'
NET_ZONES = (('private', '专用网络', '办公/可信网络：允许多播发现、IPP 打印、ICMP，共享与打印机更容易被发现'),
             ('public', '公用网络', '公共场所：只放行必要端口，SMB 139/445 需另外放行'),
             ('all', '公用+专用', '两种模式同时生效（麒麟默认）'),
             ('off', '关闭防火墙', '不推荐：共享端口全开，仅用于内网调试'))


def net_zone_label(zone):
    for key, label, _ in NET_ZONES:
        if key == zone:
            return label
    return '未知'


def _default_iface():
    rc, out = core.sh("ip route 2>/dev/null | awk '/^default/{print $5; exit}'")
    iface = (out or '').strip()
    if iface:
        return iface
    rc, out = core.sh("ip -4 -br a 2>/dev/null | awk '$1!=\"lo\" && $3 ~ /^[0-9.]+\\// {print $1; exit}'")
    return (out or '').strip()


def firewall_info():
    """读取网络位置：conf 里的 Mode + iptables 里网卡实际挂的 KSC 链 + 安全中心 CLI 状态。"""
    mode = ''
    for line in core.read_file(FIREWALL_CONF).splitlines():
        s = line.strip()
        if s.lower().startswith('mode='):
            mode = s.split('=', 1)[1].strip().lower()
    iface, chain = _default_iface(), ''
    rc, out = core.sh('iptables -S INPUT 2>/dev/null')
    if rc == 0:
        for line in (out or '').splitlines():
            if 'KSC_PUBLIC_INPUT' in line and '-A INPUT' in line:
                chain = 'public'
            elif 'KSC_PRIVATE_INPUT' in line and '-A INPUT' in line:
                chain = 'private'
    info = {'mode': mode or 'unknown', 'iface': iface, 'chain': chain,
            'public_on': None, 'private_on': None, 'text': ''}
    rc, out = core.sh('kylin-firewall -g 2>&1')
    if rc == 0:
        for line in (out or '').splitlines():
            low = line.lower()
            if 'public' in low:
                info['public_on'] = low.rstrip().endswith('on')
            elif 'private' in low:
                info['private_on'] = low.rstrip().endswith('on')
    info['text'] = '模式 %s · 网卡 %s 绑 %s' % (
        mode or '?', iface or '?',
        '公用链' if chain == 'public' else ('专用链' if chain == 'private' else '未绑定'))
    return info


REMOTE_COMMENT = 'kylinops-remote'


def _remote_rules(add=True):
    """公用/关闭防火墙时额外放行 22 端口与 ICMP，避免远程管理（SSH / Ping）失联。"""
    specs = ('-p tcp --dport 22 -m comment --comment %s' % REMOTE_COMMENT,
             '-p icmp -m comment --comment %s' % REMOTE_COMMENT)
    for spec in specs:
        if add:
            rc, _ = core.sh('iptables -C INPUT %s -j ACCEPT 2>/dev/null' % spec)
            if rc != 0:
                core.sh('iptables -I INPUT 1 %s -j ACCEPT 2>&1' % spec)
        else:
            core.sh('iptables -D INPUT %s -j ACCEPT 2>/dev/null' % spec)


def remote_rules_on():
    rc, _ = core.sh('iptables -C INPUT -p tcp --dport 22 -m comment --comment %s -j ACCEPT 2>/dev/null'
                    % REMOTE_COMMENT)
    return rc == 0


def set_net_zone(zone, keep_remote=False):
    """切换网络位置：写 conf 的 Mode + 把默认网卡重绑到对应的 KSC 链（与安全中心同一套机制）。"""
    zone = (zone or '').strip().lower()
    if zone not in [k for k, _, _ in NET_ZONES]:
        return False, '不支持的网络位置：%s' % zone
    if not core.is_root():
        return False, '切换网络位置需要管理员权限'
    if not core.has('iptables'):
        return False, '缺少 iptables，无法切换网络位置'
    iface = _default_iface()
    if not iface:
        return False, '找不到默认网卡，无法切换网络位置'
    old = firewall_info()
    # 1) 备份配置
    try:
        core.ensure_dir(core.BACKUP_DIR)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        core.sh('cp -f %s %s/kylin-firewall.conf.%s.bak' % (FIREWALL_CONF, core.BACKUP_DIR, stamp))
    except Exception:
        pass
    # 2) 网卡重绑（先删两条，再按需要加一条）
    core.sh('iptables -D INPUT -i %s -j KSC_PUBLIC_INPUT 2>/dev/null' % iface)
    core.sh('iptables -D INPUT -i %s -j KSC_PRIVATE_INPUT 2>/dev/null' % iface)
    if zone in ('private', 'all'):
        rc, out = core.sh('iptables -A INPUT -i %s -j KSC_PRIVATE_INPUT 2>&1' % iface)
    elif zone == 'public':
        rc, out = core.sh('iptables -A INPUT -i %s -j KSC_PUBLIC_INPUT 2>&1' % iface)
    else:
        rc, out = 0, ''
    if rc != 0:
        _restore_zone(old)
        return False, '重绑网卡失败：%s' % (out or '').strip()[:200]
    # 2.5) 公用/关闭时按需保留远程管理通道（22 + ICMP）
    _remote_rules(bool(keep_remote) and zone in ('public', 'off'))
    # 3) 写 Mode + 让安全中心 CLI 同步状态
    new_mode = 'all' if zone == 'all' else zone
    content = core.read_file(FIREWALL_CONF)
    if content:
        lines = []
        hit = False
        for line in content.splitlines():
            if line.strip().lower().startswith('mode='):
                lines.append('Mode=%s' % new_mode)
                hit = True
            else:
                lines.append(line)
        if not hit:
            lines.append('Mode=%s' % new_mode)
        try:
            with open(FIREWALL_CONF, 'w', encoding='utf-8') as fp:
                fp.write('\n'.join(lines) + '\n')
        except Exception as exc:  # noqa
            _restore_zone(old)
            return False, '写入防火墙配置失败：%s' % exc
    if core.has('kylin-firewall'):
        if zone == 'off':
            core.sh('kylin-firewall -s off 2>&1', 30)
        else:
            core.sh('kylin-firewall -s on -m %s 2>&1' % new_mode, 30)
    # 4) 校验
    now = firewall_info()
    ok = (now['mode'] == new_mode) and (
        (zone == 'off' and not now['chain']) or
        (zone == 'public' and now['chain'] == 'public') or
        (zone in ('private', 'all') and now['chain'] == 'private'))
    if not ok:
        return False, '已提交但复核不一致：%s' % now['text']
    tip = ''
    if keep_remote and zone in ('public', 'off'):
        tip = '；已保留 22 端口与 ICMP（远程管理不断开）'
    return True, '网络位置已切换为「%s」（%s）%s' % (net_zone_label(zone), now['text'], tip)


def _restore_zone(old):
    try:
        iface = old.get('iface') or _default_iface()
        if iface:
            core.sh('iptables -D INPUT -i %s -j KSC_PUBLIC_INPUT 2>/dev/null' % iface)
            core.sh('iptables -D INPUT -i %s -j KSC_PRIVATE_INPUT 2>/dev/null' % iface)
            if old.get('chain') == 'public':
                core.sh('iptables -A INPUT -i %s -j KSC_PUBLIC_INPUT' % iface)
            elif old.get('chain') == 'private':
                core.sh('iptables -A INPUT -i %s -j KSC_PRIVATE_INPUT' % iface)
        if old.get('mode') and old['mode'] != 'unknown':
            core.sh("sed -i 's/^Mode=.*/Mode=%s/' %s" % (old['mode'], FIREWALL_CONF))
    except Exception:
        pass


# ---------------------------------------------------------------- 局域网共享（网络发现）
def discovery_state():
    smbd, _ = service_state('smbd')
    nmbd, _ = service_state('nmbd')
    avahi, _ = service_state('avahi-daemon')
    return {'smbd': smbd, 'nmbd': nmbd, 'avahi': avahi,
            'ok': smbd == 'active' and (nmbd == 'active' or avahi == 'active')}


def enable_discovery(enable):
    if not core.is_root():
        return False, '需要管理员权限'
    if enable:
        core.sh('systemctl enable --now smbd 2>&1')
        if core.has('nmbd'):
            core.sh('systemctl enable --now nmbd 2>&1')
        if core.has('avahi-daemon'):
            core.sh('systemctl enable --now avahi-daemon 2>&1')
        restart_samba()
        return True, '已开启局域网共享发现（smbd + nmbd + avahi）'
    core.sh('systemctl stop nmbd 2>/dev/null')
    return True, '已停止 nmbd，局域网中的「网络邻居」将不再自动发现本机（smbd 保持运行以提供已有共享）'


# ---------------------------------------------------------------- 端口放行（麒麟安全中心）
SMB_RULE_XML = """<?xml version="1.0" encoding="utf-8"?>
<rule><policy direction="all" action="allow" mode="all" status="on"/><filter program="all" protocol="tcp" local_ip="all" local_ports="139,445" remote_ip="all" remote_ports="all"/></rule>
"""

SMB_ALLOW_UNIT = """[Unit]
Description=Allow SMB (139/445) inbound for Kylin KSC firewall
After=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash -c 'for ch in KSC_IN_PRIVATE_ALLOW KSC_IN_PUBLIC_ALLOW; do iptables -C $ch -p tcp -m multiport --dports 139,445 -j ACCEPT 2>/dev/null || iptables -I $ch 1 -p tcp -m multiport --dports 139,445 -j ACCEPT; done'

[Install]
WantedBy=multi-user.target
"""


def smb_ports_open():
    rc, out = core.sh('iptables -S KSC_IN_PRIVATE_ALLOW 2>/dev/null; iptables -S KSC_IN_PUBLIC_ALLOW 2>/dev/null')
    if rc != 0 or not out.strip():
        # 没有 KSC 链（防火墙未启用）视为放行
        rc2, out2 = core.sh('iptables -S INPUT 2>/dev/null')
        return 'KSC' not in out2, out.strip()
    opened = ('--dport 445' in out) or ('--dports 139,445' in out) or ('445' in out)
    return opened, out.strip()


def open_smb_ports():
    if not core.is_root():
        return False, '需要管理员权限'
    msgs = []
    try:
        rule_dir = '/etc/kylin-firewall/custom_rules'
        if os.path.isdir(rule_dir):
            with open(os.path.join(rule_dir, 'SMB.xml'), 'w', encoding='utf-8') as fp:
                fp.write(SMB_RULE_XML)
            msgs.append('已写入麒麟安全中心规则 SMB.xml（139/445）')
    except Exception as exc:  # noqa
        msgs.append('写入安全中心规则失败：%s' % exc)
    try:
        with open('/etc/systemd/system/kylin-smb-allow.service', 'w', encoding='utf-8') as fp:
            fp.write(SMB_ALLOW_UNIT)
        core.sh('systemctl daemon-reload')
        core.sh('systemctl enable --now kylin-smb-allow.service 2>&1')
        msgs.append('已创建开机放行服务 kylin-smb-allow.service 并立即生效')
    except Exception as exc:  # noqa
        msgs.append('创建开机放行服务失败：%s' % exc)
    rc, out = core.sh('systemctl restart kylin-firewall 2>/dev/null || true')
    ok, _ = smb_ports_open()
    msgs.append('当前 139/445 状态：%s' % ('已放行' if ok else '仍被拦截'))
    return ok, '\n'.join(msgs)


def port_listening(port=445):
    rc, out = core.sh("ss -ltn 2>/dev/null | grep -c ':%d '" % port)
    try:
        return int(out.strip() or 0) > 0
    except Exception:
        return False


# ---------------------------------------------------------------- 系统体检
def health_check():
    items = []
    # 1 服务
    smbd, smbd_en = service_state('smbd')
    ok = smbd == 'active'
    items.append({
        'key': 'smbd', 'title': 'Samba 服务（smbd）', 'level': 'ok' if ok else 'err', 'fix': not ok,
        'detail': '运行中，开机自启：%s' % ('是' if smbd_en == 'enabled' else '否') if ok else '未运行',
        'fix_label': '启动服务',
    })
    # 2 配置语法
    vok, vmsg = validate_conf()
    items.append({
        'key': 'conf', 'title': '配置文件 /etc/samba/smb.conf', 'level': 'ok' if vok else 'err', 'fix': False,
        'detail': '语法正确（testparm 校验通过）' if vok else vmsg.splitlines()[0] if vmsg else '校验失败',
    })
    # 3 端口
    opened, _ = smb_ports_open()
    listen = port_listening(445)
    items.append({
        'key': 'port', 'title': 'SMB 端口（139/445）', 'level': 'ok' if (opened and listen) else 'warn',
        'fix': not opened, 'fix_label': '放行端口',
        'detail': ('已放行，445 正在监听' if (opened and listen) else
                   ('端口未放行（麒麟安全中心会拦截 Windows 访问）' if not opened else '端口已放行，但 445 未监听')),
    })
    # 4 共享目录
    shares = load_shares()
    bad = [s for s in shares if not s.printable and s.path and not os.path.isdir(s.path)]
    items.append({
        'key': 'path', 'title': '共享目录可用性', 'level': 'ok' if not bad else 'err', 'fix': False,
        'detail': '全部 %d 个共享目录均存在' % len([s for s in shares if s.path]) if not bad
        else '目录缺失：' + '、'.join(s.name for s in bad[:5]),
    })
    # 5 Samba 用户
    users = list_samba_users()
    if not core.is_root() and not users:
        items.append({
            'key': 'user', 'title': 'Samba 账号', 'level': 'warn', 'fix': False,
            'detail': '标准权限下读不到 pdbedit 账号库，用「管理员权限」运行可查看',
        })
    else:
        items.append({
            'key': 'user', 'title': 'Samba 账号', 'level': 'ok' if users else 'warn', 'fix': False,
            'detail': '已启用 %d 个 Samba 账号' % len(users) if users else '还没有 Samba 账号，Windows 将无法登录访问',
        })
    # 5.1 读写共享的目录写权限
    rw = [s for s in shares if not s.printable and not s.read_only and s.path and os.path.isdir(s.path)]
    nowrite = []
    for s in rw:
        try:
            mode = os.stat(s.path).st_mode
            if not (mode & 0o222):
                nowrite.append(s.name)
        except Exception:
            continue
    items.append({
        'key': 'perm', 'title': '读写共享的目录权限', 'level': 'ok' if not nowrite else 'warn',
        'fix': bool(nowrite), 'fix_label': '修复权限',
        'detail': '读写共享均可写入' if not nowrite
        else '%s 缺少写权限，客户端会「能进不能写」（可执行 sudo chmod 2775 目录）' % '、'.join(nowrite[:4]),
    })
    # 6 网络发现
    disc = discovery_state()
    items.append({
        'key': 'disc', 'title': '局域网发现（nmbd / avahi）', 'level': 'ok' if disc['ok'] else 'warn',
        'fix': not disc['ok'], 'fix_label': '开启发现',
        'detail': 'nmbd：%s，avahi：%s' % (disc['nmbd'], disc['avahi']),
    })
    # 7 磁盘空间
    try:
        usage = shutil.disk_usage('/')
        free_pct = usage.free * 100.0 / usage.total
        items.append({
            'key': 'disk', 'title': '系统盘剩余空间', 'level': 'ok' if free_pct > 10 else 'warn', 'fix': False,
            'detail': '剩余 %s（%.0f%%）' % (core.human_size(usage.free), free_pct),
        })
    except Exception:
        pass
    # 8 kysec 执行控制
    rc, out = core.sh('getstatus 2>/dev/null | grep -i "exec control"')
    if out.strip():
        items.append({
            'key': 'kysec', 'title': 'kysec 执行控制', 'level': 'ok' if 'off' in out.lower() else 'warn',
            'fix': False, 'detail': out.strip() + '（开启时会拦截未签名程序的执行）',
        })
    # 9 会话
    ses = sessions()
    if not core.is_root() and not ses:
        items.append({
            'key': 'session', 'title': '当前在线连接', 'level': 'ok', 'fix': False,
            'detail': '标准权限下 smbstatus 不可用，管理员权限运行可查看实时会话',
        })
    else:
        items.append({
            'key': 'session', 'title': '当前在线连接', 'level': 'ok', 'fix': False,
            'detail': '无客户端连接' if not ses else '%d 个客户端正在使用共享' % len(ses),
        })
    return items


def health_score(items):
    total = len(items) or 1
    good = len([i for i in items if i['level'] == 'ok'])
    warn = len([i for i in items if i['level'] == 'warn'])
    return max(0, int(100 * (good + 0.5 * warn) / total))


def fix_item(key):
    if key == 'smbd':
        ok, msg = restart_samba()
        return ok, msg
    if key == 'port':
        return open_smb_ports()
    if key == 'disc':
        return enable_discovery(True)
    if key == 'perm':
        fixed = []
        for s in load_shares():
            if not s.printable and not s.read_only and s.path and os.path.isdir(s.path):
                ensure_share_perms(s.path, False)
                fixed.append(s.name)
        return (True, '已为 %s 设置组写权限（2775）' % '、'.join(fixed)) if fixed else (True, '没有需要处理的读写共享')
    return False, '该项无需自动修复'


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"
