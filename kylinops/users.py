# -*- coding: utf-8 -*-
"""用户管理后端：系统账号的查看 / 新建 / 删除 / 改密 / 用户组 / 生效时间（chage）。

全部走银河麒麟（shadow-utils）自带的 useradd / usermod / userdel / chpasswd / chage / passwd，
不直接改 /etc/passwd、/etc/shadow。只有 root 才能执行写操作；读操作在标准权限下自动降级。
"""

import datetime
import glob
import grp
import os
import pwd
import re
import shlex
import shutil
import time

from . import core

LOGIN_DEFS = '/etc/login.defs'
PWQUALITY_CONF = '/etc/security/pwquality.conf'
PAM_COMMON_PASSWORD = '/etc/pam.d/common-password'
PASSWORD_POLICY_KEYS = ('minlen', 'minclass', 'max_days', 'min_days', 'warn_days', 'remember')

USERNAME_RE = re.compile(r'^[a-z_][a-z0-9_-]{0,31}$')
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
UID_MIN = 1000
UID_MAX = 60000
DEFAULT_SHELL = '/bin/bash'
SHELLS = [('/bin/bash', 'Bash（默认，桌面登录）'), ('/bin/sh', 'sh（兼容脚本）'),
          ('/usr/sbin/nologin', 'nologin（禁止登录）'), ('/sbin/nologin', 'nologin（/sbin 路径）')]
# 新用户默认附加组（桌面正常使用需要的组，取自本机 /etc/group 存在的项）
DEFAULT_EXTRA_GROUPS = ['users']


def _q(text):
    return shlex.quote(str(text))


def _today_days():
    return int(time.time() // 86400)


def _days_to_date(days):
    try:
        return (datetime.date(1970, 1, 1) + datetime.timedelta(days=int(days))).isoformat()
    except Exception:
        return ''


def _date_to_days(text):
    d = datetime.datetime.strptime(text, '%Y-%m-%d').date()
    return (d - datetime.date(1970, 1, 1)).days


# ---------------------------------------------------------------- 读取
def _read_shadow():
    """name -> [passwd, lastchg, min, max, warn, inactive, expire, reserved]"""
    out = {}
    for line in core.read_file('/etc/shadow').splitlines():
        parts = line.split(':')
        if len(parts) >= 9:
            out[parts[0]] = parts[1:9]
    return out


def _user_exists(name):
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False
    except Exception:
        return False


def _int_or(value, default=-1):
    try:
        return int(str(value).strip())
    except Exception:
        return default


def _shadow_status(name, shadow=None):
    info = {
        'locked': False, 'no_password': False, 'must_change': False, 'expired': False,
        'password_expired': False, 'expire_date': '', 'expire_days': -1,
        'last_change': '', 'max_days': -1, 'warn_days': -1, 'inactive_days': -1,
    }
    sh = shadow.get(name) if shadow is not None else _read_shadow().get(name)
    today = _today_days()
    if not sh:
        # 非 root 读不到 /etc/shadow：退回 passwd -S
        rc, out = core.sh('passwd -S %s 2>/dev/null' % _q(name), 10)
        parts = out.split()
        if len(parts) >= 7:
            info['locked'] = parts[1] == 'L'
            info['no_password'] = parts[1] == 'NP'
            info['last_change'] = parts[2]
            info['max_days'] = _int_or(parts[4], -1)
            info['warn_days'] = _int_or(parts[5], -1)
            info['inactive_days'] = _int_or(parts[6], -1)
            rc, out = core.sh('LC_ALL=C chage -l %s 2>/dev/null' % _q(name), 10)
            for line in out.splitlines():
                if ':' not in line:
                    continue
                k, v = [x.strip() for x in line.split(':', 1)]
                if k.startswith('Account expires') and v != 'never':
                    info['expire_date'] = v
                    try:
                        info['expire_days'] = _date_to_days(v)
                    except Exception:
                        pass
            if info['last_change'] == '0':
                info['must_change'] = True
        return info
    pw = sh[0]
    if pw == '':
        info['no_password'] = True
    elif pw.startswith('!') or pw.startswith('*'):
        info['locked'] = True
    last = _int_or(sh[1], 0)
    info['max_days'] = _int_or(sh[3], -1)
    info['warn_days'] = _int_or(sh[4], -1)
    info['inactive_days'] = _int_or(sh[5], -1)
    exp = _int_or(sh[6], -1)
    if last == 0:
        info['must_change'] = True
        info['last_change'] = '从未改密'
    else:
        info['last_change'] = _days_to_date(last)
    if exp > 0:
        info['expire_days'] = exp
        info['expire_date'] = _days_to_date(exp)
        info['expired'] = exp <= today
    if info['max_days'] > 0 and last > 0 and last + info['max_days'] <= today:
        info['password_expired'] = True
    return info


def _groups_of(name):
    rc, out = core.sh('id -nG %s 2>/dev/null' % _q(name), 10)
    return out.split() if rc == 0 else []


def _primary_group_of(name):
    try:
        p = pwd.getpwnam(name)
        return grp.getgrgid(p.pw_gid).gr_name
    except Exception:
        return ''


def status_text(name, info):
    if info.get('expired'):
        return '已过期'
    if info.get('locked'):
        return '已锁定（系统默认）' if name == 'root' else '已禁用'
    if info.get('no_password'):
        return '未设密码'
    if info.get('password_expired'):
        return '密码已过期'
    if info.get('must_change'):
        return '首次登录须改密'
    return '正常'


def effective_text(info):
    """生效时间列的展示：账户到期时间 + 密码有效期。"""
    parts = []
    if info.get('expire_date'):
        parts.append('到期 %s' % info['expire_date'])
    else:
        parts.append('永不过期')
    maxd = info.get('max_days', -1)
    if maxd and 0 < maxd < 99999:
        parts.append('密码 %d 天' % maxd)
    return ' · '.join(parts)


def list_groups(include_system=False):
    """返回 [{'name','gid','members'}]，默认只给普通组（GID >= 1000）加上常见系统组。"""
    out = []
    try:
        for g in grp.getgrall():
            if not include_system and g.gr_gid < 1000 and g.gr_name not in (
                    'sudo', 'users', 'adm', 'lpadmin', 'sambashare', 'plugdev', 'scanner', 'cdrom'):
                continue
            out.append({'name': g.gr_name, 'gid': g.gr_gid, 'members': list(g.gr_mem)})
    except Exception:
        pass
    out.sort(key=lambda x: (x['gid'], x['name']))
    return out


def list_users(include_system=False):
    """列出账号。普通账号 = UID 1000..60000；root 始终显示并标记为系统账号。"""
    shadow = _read_shadow()
    rows = []
    try:
        entries = pwd.getpwall()
    except Exception:
        entries = []
    for p in entries:
        is_normal = UID_MIN <= p.pw_uid <= UID_MAX
        if not include_system and not is_normal and p.pw_uid != 0:
            continue
        info = _shadow_status(p.pw_name, shadow)
        rows.append({
            'name': p.pw_name, 'uid': p.pw_uid, 'gecos': (p.pw_gecos or '').split(',')[0],
            'home': p.pw_dir, 'shell': p.pw_shell, 'groups': _groups_of(p.pw_name),
            'primary': _primary_group_of(p.pw_name),
            'is_system': not is_normal, 'locked': info['locked'], 'expired': info['expired'],
            'must_change': info['must_change'], 'expire_date': info['expire_date'],
            'expire_days': info['expire_days'], 'max_days': info['max_days'],
            'warn_days': info['warn_days'], 'inactive_days': info['inactive_days'],
            'last_change': info['last_change'],
            'status': status_text(p.pw_name, info), 'effective': effective_text(info),
            'info': info,
        })
    rows.sort(key=lambda r: (0 if r['uid'] == 0 else 1, r['uid']))
    return rows


def user_info(name):
    """单个用户的完整信息：shadow 状态、组、chage 文本、最后登录、Samba 账号。"""
    try:
        p = pwd.getpwnam(name)
    except KeyError:
        return None
    info = _shadow_status(name)
    rc, chage_out = core.sh('LC_ALL=C chage -l %s 2>/dev/null' % _q(name), 10)
    rc2, last_out = core.sh('lastlog -u %s 2>/dev/null | tail -1' % _q(name), 10)
    rc3, samba_out = core.sh('pdbedit -L 2>/dev/null', 10)
    samba = any(line.split(':', 1)[0] == name for line in samba_out.splitlines()) if rc3 == 0 else False
    return {
        'name': name, 'uid': p.pw_uid, 'gecos': (p.pw_gecos or ''), 'home': p.pw_dir,
        'shell': p.pw_shell, 'groups': _groups_of(name), 'primary': _primary_group_of(name),
        'status': status_text(name, info), 'effective': effective_text(info), 'info': info,
        'chage': chage_out.strip(), 'lastlog': last_out.strip().splitlines()[-1] if last_out.strip() else '',
        'samba': samba,
    }


# ---------------------------------------------------------------- 全局密码规则（login.defs + pwquality + PAM）
def _int_text(value, default=0):
    try:
        return int(str(value).strip())
    except Exception:
        return default


def _parse_login_defs(text):
    """解析 /etc/login.defs 中 PASS_* 配置（忽略 # 注释行）。"""
    out = {}
    for line in (text or '').splitlines():
        s = line.strip()
        if not s or s.startswith('#') or s.startswith(';'):
            continue
        parts = s.split(None, 1)
        if len(parts) == 2 and parts[0].startswith('PASS_'):
            out[parts[0]] = parts[1].strip()
    return out


def _parse_pwquality(text):
    """解析 /etc/security/pwquality.conf：key = value（兼容无空格写法）。"""
    out = {}
    for line in (text or '').splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        m = re.match(r'^([A-Za-z0-9_]+)\s*(?:=\s*(.*?))?\s*$', line)
        if m and m.group(2) is not None:
            out[m.group(1)] = m.group(2).strip()
    return out


def _parse_pam_common_password(text):
    """返回 (是否启用 pam_pwquality, pam_unix 的 remember 次数)。"""
    enabled = False
    remember = 0
    for line in (text or '').splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        toks = s.split()
        if any(t.endswith('pam_pwquality.so') for t in toks):
            enabled = True
        if any(t.endswith('pam_unix.so') for t in toks):
            for t in toks:
                if t.startswith('remember='):
                    remember = _int_text(t.split('=', 1)[1], 0)
    return enabled, max(0, remember)


def get_password_policy():
    """读取当前全局密码规则（只读）。"""
    ld = _parse_login_defs(core.read_file(LOGIN_DEFS))
    pw = _parse_pwquality(core.read_file(PWQUALITY_CONF))
    pam_enabled, remember = _parse_pam_common_password(core.read_file(PAM_COMMON_PASSWORD))

    max_raw = _int_text(ld.get('PASS_MAX_DAYS'), 99999)
    max_days = 0 if (max_raw <= 0 or max_raw >= 99999) else max_raw
    min_days = max(0, _int_text(ld.get('PASS_MIN_DAYS'), 0))
    warn_days = max(0, _int_text(ld.get('PASS_WARN_AGE'), 0))
    # 未配置过时保持工具原有「至少 6 位」；若 PAM 已启用但没写 minlen，则按 pwquality 默认 8 位显示
    default_minlen = 8 if pam_enabled else 6
    minlen = _int_text(pw.get('minlen'), default_minlen)
    if minlen < 1:
        minlen = default_minlen
    minclass = max(0, _int_text(pw.get('minclass'), 0))
    return {
        'minlen': minlen,
        'minclass': min(4, minclass),
        'max_days': max_days,
        'min_days': min_days,
        'warn_days': warn_days,
        'remember': remember,
        'pam_enabled': pam_enabled,
        'login_defs_minlen': _int_text(ld.get('PASS_MIN_LEN'), 0),
    }


def validate_password_policy(minlen, minclass, max_days, min_days, warn_days, remember):
    """校验并归一化全局密码规则；返回 (clean, err)。"""
    vals = {}
    names = {'minlen': '最小长度', 'minclass': '字符类别数', 'max_days': '最长有效期',
             'min_days': '最短使用天数', 'warn_days': '到期前提醒天数', 'remember': '历史密码次数'}
    raw = {'minlen': minlen, 'minclass': minclass, 'max_days': max_days,
           'min_days': min_days, 'warn_days': warn_days, 'remember': remember}
    for key, label in names.items():
        try:
            if isinstance(raw[key], bool):
                raise ValueError
            vals[key] = int(raw[key])
        except Exception:
            return None, '%s 必须是整数' % label
    if not (6 <= vals['minlen'] <= 64):
        return None, '最小密码长度应在 6~64 位之间'
    if not (0 <= vals['minclass'] <= 4):
        return None, '最少字符类别数应在 0~4 之间（0=不限制，最多 4 类：大写/小写/数字/符号）'
    if not (0 <= vals['max_days'] <= 3650):
        return None, '密码最长有效期应在 0~3650 天之间（0=永不过期）'
    if not (0 <= vals['min_days'] <= 365):
        return None, '密码最短使用天数应在 0~365 天之间'
    if vals['max_days'] > 0 and vals['min_days'] >= vals['max_days']:
        return None, '最短使用天数必须小于最长有效期'
    if not (0 <= vals['warn_days'] <= 90):
        return None, '到期前提醒天数应在 0~90 天之间'
    if vals['max_days'] > 0 and vals['warn_days'] > vals['max_days']:
        return None, '到期前提醒天数不能大于最长有效期'
    if not (0 <= vals['remember'] <= 24):
        return None, '历史密码不重复次数应在 0~24 之间（0=不限制）'
    return vals, ''


def _pam_pwquality_available():
    candidates = (glob.glob('/lib/*/security/pam_pwquality.so')
                  + glob.glob('/usr/lib/*/security/pam_pwquality.so')
                  + ['/lib/security/pam_pwquality.so', '/usr/lib/security/pam_pwquality.so'])
    return any(os.path.isfile(p) for p in candidates)


def password_policy_summary(policy=None):
    """把规则转成一句中文摘要，供日志/对话框显示。"""
    p = policy or get_password_policy()
    if p.get('pam_enabled'):
        complexity = '至少 %d 位、%d 类字符' % (p.get('minlen', 6), p.get('minclass', 0))
        if not p.get('minclass'):
            complexity = '至少 %d 位（字符类别不限）' % p.get('minlen', 6)
    else:
        complexity = '未启用（当前按 6 位检查）'
    age = ('%d 天' % p['max_days']) if p.get('max_days') else '永不过期'
    parts = ['复杂度：%s' % complexity, '密码有效期：%s' % age]
    if p.get('min_days'):
        parts.append('最短使用：%d 天' % p['min_days'])
    if p.get('warn_days'):
        parts.append('到期前提醒：%d 天' % p['warn_days'])
    if p.get('remember'):
        parts.append('最近 %d 次密码不重复' % p['remember'])
    parts.append('PAM 复杂度校验：%s' % ('已启用' if p.get('pam_enabled') else '未启用'))
    return ' ｜ '.join(parts)


def password_hint():
    """新建/修改密码输入框的占位提示。"""
    p = get_password_policy()
    if p.get('pam_enabled'):
        if p.get('minclass'):
            return '至少 %d 位，含 %d 类字符（当前全局规则）' % (p['minlen'], p['minclass'])
        return '至少 %d 位（当前全局规则）' % p['minlen']
    return '至少 6 位（当前全局规则）'


def _update_login_defs(text, values):
    """更新 login.defs 中指定键，保留其它行、注释与顺序；重复的活动键只保留一条。"""
    lines = (text or '').splitlines()
    out, seen = [], set()
    for line in lines:
        s = line.strip()
        if s and not s.startswith('#') and not s.startswith(';'):
            key = s.split(None, 1)[0]
            if key in values:
                if key in seen:
                    continue
                out.append('%s\t%s' % (key, values[key]))
                seen.add(key)
                continue
        out.append(line)
    for key in ('PASS_MAX_DAYS', 'PASS_MIN_DAYS', 'PASS_WARN_AGE', 'PASS_MIN_LEN'):
        if key in values and key not in seen:
            out.append('%s\t%s' % (key, values[key]))
    return '\n'.join(out) + '\n'


def _update_pwquality(text, values):
    """更新 pwquality.conf 的 minlen/minclass，保留其它配置与注释，不重复追加。"""
    lines = (text or '').splitlines()
    out, seen = [], set()
    for line in lines:
        s = line.strip()
        if s and not s.startswith('#'):
            m = re.match(r'^([A-Za-z0-9_]+)\s*(?:=\s*(.*?))?\s*$', line)
            if m and m.group(2) is not None and m.group(1) in values:
                key = m.group(1)
                if key in seen:
                    continue
                out.append('%s = %s' % (key, values[key]))
                seen.add(key)
                continue
        out.append(line)
    missing = [k for k in ('minlen', 'minclass') if k in values and k not in seen]
    if missing:
        out.append('# 麒麟运管：全局密码复杂度规则')
        for k in missing:
            out.append('%s = %s' % (k, values[k]))
    return '\n'.join(out) + '\n'


def _update_pam_password(text, remember):
    """确保 common-password 在 pam_unix 之前启用 pam_pwquality，并按需设置 remember=N。

    保留原 pam_unix 的哈希算法选项（Kylin 默认 sm3）与 [success=1 default=ignore]
    这类带空格的方括号控制字段，不改动 pam_deny/pam_permit。
    """
    lines = (text or '').splitlines()
    out = []
    q_done = False
    inserted = False
    # 行格式：类型 控制字段 模块 [选项...]；控制字段可能带空格（如 [success=1 default=ignore]）
    pat = re.compile(r'^(\s*\S+\s+(?:\[[^\]]*\]|\S+)\s+)(\S+)(?:\s+(.*?))?\s*$')
    for line in lines:
        s = line.strip()
        active = bool(s) and not s.startswith('#')
        m = pat.match(line) if active else None
        if not m:
            out.append(line)
            continue
        prefix, module, opt_text = m.group(1), m.group(2), (m.group(3) or '')
        opts = opt_text.split()
        if module.endswith('pam_pwquality.so'):
            if q_done:
                continue   # 去掉重复的 pwquality 行
            extra = [t for t in opts if not t.startswith('retry=') and t != 'enforce_for_root']
            new_opts = ['retry=3', 'enforce_for_root'] + extra
            out.append(prefix + module + (' ' + ' '.join(new_opts) if new_opts else ''))
            q_done = True
            continue
        if module.endswith('pam_unix.so'):
            if not q_done and not inserted:
                out.append('password\trequisite\tpam_pwquality.so retry=3 enforce_for_root')
                q_done = True
                inserted = True
            extra = [t for t in opts if not t.startswith('remember=')]
            if remember and remember > 0:
                extra.append('remember=%d' % remember)
            out.append(prefix + module + (' ' + ' '.join(extra) if extra else ''))
            continue
        out.append(line)
    if not q_done:
        out.append('password\trequisite\tpam_pwquality.so retry=3 enforce_for_root')
    return '\n'.join(out) + '\n'


def _write_text_preserving_mode(path, text):
    d = os.path.dirname(path)
    if d:
        core.ensure_dir(d)
    mode = None
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o7777
    tmp = '%s.kylinops.tmp.%d' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as fp:
        fp.write(text)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def _backup_policy_files():
    stamp = time.strftime('%Y%m%d-%H%M%S')
    base = os.path.join(core.BACKUP_DIR, 'password-policy-' + stamp)
    bdir, n = base, 1
    while os.path.exists(bdir):
        n += 1
        bdir = '%s-%d' % (base, n)
    core.ensure_dir(bdir)
    saved = {}
    for path in (LOGIN_DEFS, PWQUALITY_CONF, PAM_COMMON_PASSWORD):
        if os.path.isfile(path):
            dst = os.path.join(bdir, os.path.basename(path))
            shutil.copy2(path, dst)
            saved[path] = dst
        else:
            saved[path] = None
    return bdir, saved


def _restore_policy_files(saved):
    for path, bak in saved.items():
        try:
            if bak:
                shutil.copy2(bak, path)
            elif os.path.exists(path):
                os.remove(path)
        except Exception:
            pass


def _apply_policy_to_existing(max_days, min_days, warn_days):
    """把密码有效期规则同步到已有普通账号（UID 1000~60000，不含 root 与系统账号）。"""
    maxd = 99999 if not max_days else max_days
    done, failed = 0, []
    try:
        accounts = pwd.getpwall()
    except Exception:
        accounts = []
    for p in accounts:
        if not (UID_MIN <= p.pw_uid <= UID_MAX):
            continue
        rc, out = core.sh('chage -M %d -m %d -W %d %s' % (maxd, min_days, warn_days, _q(p.pw_name)), 20)
        if rc == 0:
            done += 1
        else:
            failed.append('%s(%s)' % (p.pw_name, (out or '').strip().splitlines()[-1][:40] if (out or '').strip() else 'rc=%d' % rc))
    return done, failed


def set_password_policy(minlen=None, minclass=None, max_days=None, min_days=None,
                        warn_days=None, remember=None, apply_existing=True):
    """写入全局密码规则，返回 (ok, msg)。

    同时修改三处：
      - /etc/login.defs：PASS_MAX_DAYS / PASS_MIN_DAYS / PASS_WARN_AGE / PASS_MIN_LEN
      - /etc/security/pwquality.conf：minlen / minclass
      - /etc/pam.d/common-password：在 pam_unix 之前启用 pam_pwquality.so retry=3 enforce_for_root，
        并在 pam_unix 行设置 remember=N（0 表示移除）
    修改前自动备份到 core.BACKUP_DIR/password-policy-时间戳/；任意写入失败自动回滚。
    apply_existing=True 时对已有普通账号执行 chage 同步密码有效期。
    """
    if not core.is_root():
        return False, '修改全局密码规则需要管理员权限'
    cur = get_password_policy()
    vals = {
        'minlen': cur['minlen'] if minlen is None else minlen,
        'minclass': cur['minclass'] if minclass is None else minclass,
        'max_days': cur['max_days'] if max_days is None else max_days,
        'min_days': cur['min_days'] if min_days is None else min_days,
        'warn_days': cur['warn_days'] if warn_days is None else warn_days,
        'remember': cur['remember'] if remember is None else remember,
    }
    clean, err = validate_password_policy(**vals)
    if err:
        return False, err
    if not _pam_pwquality_available():
        return False, '未找到 pam_pwquality 模块（libpam-pwquality），无法启用全局密码复杂度校验'
    bdir, saved = _backup_policy_files()
    try:
        login_text = _update_login_defs(core.read_file(LOGIN_DEFS), {
            'PASS_MAX_DAYS': 99999 if clean['max_days'] == 0 else clean['max_days'],
            'PASS_MIN_DAYS': clean['min_days'],
            'PASS_WARN_AGE': clean['warn_days'],
            'PASS_MIN_LEN': clean['minlen'],
        })
        pw_text = _update_pwquality(core.read_file(PWQUALITY_CONF), {
            'minlen': clean['minlen'],
            'minclass': clean['minclass'],
        })
        pam_text = _update_pam_password(core.read_file(PAM_COMMON_PASSWORD), clean['remember'])
        _write_text_preserving_mode(LOGIN_DEFS, login_text)
        _write_text_preserving_mode(PWQUALITY_CONF, pw_text)
        _write_text_preserving_mode(PAM_COMMON_PASSWORD, pam_text)
    except Exception as exc:  # noqa
        _restore_policy_files(saved)
        return False, '写入全局密码规则失败，已恢复原配置：%s' % exc
    policy = get_password_policy()
    msg = '已全局应用密码规则：%s' % password_policy_summary(policy)
    if apply_existing:
        done, failed = _apply_policy_to_existing(clean['max_days'], clean['min_days'], clean['warn_days'])
        msg += '；已同步 %d 个已有普通账号的密码有效期' % done
        if failed:
            msg += '（%d 个失败：%s）' % (len(failed), '、'.join(failed[:3]))
    msg += '；原配置备份：%s' % bdir
    return True, msg


def restore_password_policy_backup(backup_dir):
    """按备份目录恢复三份密码规则文件（用于手工/测试回滚）。"""
    if not core.is_root():
        return False, '恢复密码规则备份需要管理员权限'
    if not backup_dir or not os.path.isdir(backup_dir):
        return False, '备份目录不存在：%s' % (backup_dir or '')
    restored = []
    try:
        for path in (LOGIN_DEFS, PWQUALITY_CONF, PAM_COMMON_PASSWORD):
            bak = os.path.join(backup_dir, os.path.basename(path))
            if os.path.isfile(bak):
                shutil.copy2(bak, path)
                restored.append(os.path.basename(path))
    except Exception as exc:  # noqa
        return False, '恢复失败：%s' % exc
    if not restored:
        return False, '备份目录里没有可恢复的密码规则文件'
    return True, '已从备份恢复：%s' % '、'.join(restored)


# ---------------------------------------------------------------- 校验
def check_username(name):
    name = (name or '').strip()
    if not name:
        return '用户名不能为空'
    if not USERNAME_RE.match(name):
        return '用户名只能用小写字母、数字、下划线、连字符，且以字母或下划线开头（最长 32 位）'
    if name in ('root', 'daemon', 'bin', 'sys', 'sync', 'games', 'man', 'lp', 'mail', 'news',
                'uucp', 'proxy', 'www-data', 'backup', 'list', 'irc', 'gnats', 'nobody'):
        return '「%s」是系统保留账号名，请换一个' % name
    if _user_exists(name):
        return '用户「%s」已经存在' % name
    return ''


def check_password(password):
    if password is None or password == '':
        return '密码不能为空'
    if '\n' in password or '\r' in password:
        return '密码不能包含换行'
    if ':' in password:
        return '密码不能包含冒号'
    policy = get_password_policy()
    if policy.get('pam_enabled'):
        minlen = max(6, int(policy.get('minlen') or 6))
        minclass = max(0, min(4, int(policy.get('minclass') or 0)))
    else:
        minlen, minclass = 6, 0
    if len(password) < minlen:
        return '密码至少 %d 位（当前全局密码规则）' % minlen
    if len(password) > 128:
        return '密码过长'
    if minclass > 0:
        classes = 0
        if any(ch.islower() for ch in password):
            classes += 1
        if any(ch.isupper() for ch in password):
            classes += 1
        if any(ch.isdigit() for ch in password):
            classes += 1
        if any((not ch.isalnum()) and (not ch.isspace()) for ch in password):
            classes += 1
        if classes < minclass:
            return '密码至少需包含 %d 类字符（大写、小写、数字、符号，当前全局密码规则）' % minclass
    return ''


def check_date(text, allow_empty=True):
    text = (text or '').strip()
    if not text or text == '-1':
        return '' if allow_empty else '日期不能为空'
    if not DATE_RE.match(text):
        return '日期格式应为 YYYY-MM-DD（例如 2027-06-30）'
    try:
        datetime.datetime.strptime(text, '%Y-%m-%d')
    except ValueError:
        return '日期不存在：%s' % text
    return ''


# ---------------------------------------------------------------- 写操作
def add_user(name, password='', gecos='', primary_group=None, extra_groups=None,
             shell=DEFAULT_SHELL, home='', must_change=False, disabled=False,
             pw_max_days=None, expire_date=''):
    """新建账号。primary_group 为空时 useradd 自动建同名组。"""
    if not core.is_root():
        return False, '需要管理员权限'
    name = (name or '').strip()
    err = check_username(name)
    if err:
        return False, err
    if password:
        err = check_password(password)
        if err:
            return False, err
    if expire_date:
        err = check_date(expire_date, allow_empty=True)
        if err:
            return False, err
    extra_groups = [g for g in (extra_groups or []) if g]
    # 同名私有组已存在（例如上一个同名用户被删后留下空组）：直接用它作主组，避免 useradd 报「组已经存在」
    if not primary_group:
        try:
            existing = grp.getgrnam(name)
            if existing.gr_gid >= UID_MIN and not existing.gr_mem:
                primary_group = name
        except KeyError:
            pass
    args = ['useradd', '-m', '-s', shell or DEFAULT_SHELL]
    if home:
        args += ['-d', home]
    if gecos:
        args += ['-c', gecos]
    if primary_group:
        args += ['-g', primary_group]
    if extra_groups:
        args += ['-G', ','.join(extra_groups)]
    args.append(name)
    rc, out = core.sh(' '.join(_q(a) for a in args), 60)
    if rc != 0:
        return False, (out or '').strip() or 'useradd 失败（rc=%d）' % rc
    notes = ['已创建用户 %s' % name]
    if password:
        ok, msg = set_password(name, password, must_change=must_change, unlock=True)
        if not ok:
            return False, '用户已创建，但设置密码失败：%s' % msg
        notes.append('密码已设置')
    if pw_max_days is not None:
        try:
            days = int(pw_max_days)
            if days <= 0:
                days = 99999
            rc, out = core.sh('chage -M %d %s' % (days, _q(name)), 20)
            if rc == 0:
                notes.append('密码有效期 %s' % ('永不过期' if days >= 99999 else '%d 天' % days))
        except Exception:
            pass
    if expire_date:
        rc, out = core.sh('chage -E %s %s' % (_q(expire_date), _q(name)), 20)
        if rc == 0:
            notes.append('账号到期 %s' % expire_date)
    if disabled:
        core.sh('usermod -L %s' % _q(name), 20)
        notes.append('账号已禁用')
    return True, '；'.join(notes)


def delete_user(name, remove_home=False):
    if not core.is_root():
        return False, '需要管理员权限'
    if name == 'root':
        return False, '不能删除 root 账号'
    if name == core.session_user():
        return False, '不能删除当前登录使用的账号（%s），请换一个管理员账号操作' % name
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    try:
        uid = pwd.getpwnam(name).pw_uid
        if uid < UID_MIN:
            return False, '系统账号（UID %d）受保护，不能删除' % uid
    except KeyError:
        pass
    cmd = 'userdel -r %s' if remove_home else 'userdel %s'
    rc, out = core.sh(cmd % _q(name), 60)
    removed = not _user_exists(name)
    if removed:
        _cleanup_private_group(name)
    if rc == 0:
        return True, '已删除用户 %s%s' % (name, '（含主目录）' if remove_home else '（保留主目录）')
    # userdel -r 有时因邮件池删不掉返回非 0，但账号已经删掉
    if removed:
        return True, '已删除用户 %s（主目录有残留，请手动检查 %s）' % (name, out.strip()[:120])
    return False, (out or '').strip() or 'userdel 失败（rc=%d）' % rc


def _cleanup_private_group(name):
    """删除用户后，若仍残留同名空私有组（GID>=1000、无成员），一并删掉，避免下次同名建用户报错。"""
    try:
        g = grp.getgrnam(name)
    except KeyError:
        return
    if g.gr_gid < UID_MIN or g.gr_mem:
        return
    core.sh('groupdel %s' % _q(name), 20)


def set_password(name, password, must_change=False, unlock=True):
    if not core.is_root():
        return False, '需要管理员权限'
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    err = check_password(password)
    if err:
        return False, err
    rc, out = core.sh('chpasswd', 30, input_text='%s:%s\n' % (name, password))
    if rc != 0:
        return False, (out or '').strip() or 'chpasswd 失败（rc=%d）' % rc
    if unlock and name != 'root':
        core.sh('usermod -U %s' % _q(name), 20)
    if must_change:
        core.sh('chage -d 0 %s' % _q(name), 20)
    return True, '已修改 %s 的密码%s' % (name, '（下次登录必须修改）' if must_change else '')


def set_groups(name, primary=None, extra_groups=None):
    """修改主组(-g)与附加组(-G，全量覆盖)。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    extra_groups = [g for g in (extra_groups or []) if g]
    names = set(g.gr_name for g in grp.getgrall())
    if primary and primary not in names:
        return False, '主组不存在：%s' % primary
    bad = [g for g in extra_groups if g not in names]
    if bad:
        return False, '组不存在：%s' % '、'.join(bad)
    args = ['usermod']
    if primary:
        args += ['-g', primary]
    args += ['-G', ','.join(extra_groups)]
    args.append(name)
    rc, out = core.sh(' '.join(_q(a) for a in args), 30)
    if rc != 0:
        return False, (out or '').strip() or 'usermod 失败（rc=%d）' % rc
    msg = '已修改 %s 的用户组' % name
    if primary:
        msg += '：主组 %s' % primary
    msg += '；附加组 %s' % ('、'.join(extra_groups) if extra_groups else '（无）')
    return True, msg


def set_expiry(name, expire_date=None, max_days=None, warn_days=None, inactive_days=None,
               must_change=None):
    """生效时间：账户到期日（chage -E）、密码最大有效天数(-M)、到期前警告(-W)、
    过期后宽限(-I)、下次登录必须改密（chage -d 0）。传 None 表示该项不改。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    if expire_date is not None:
        err = check_date(expire_date, allow_empty=True)
        if err:
            return False, err
    args = ['chage']
    notes = []
    if expire_date is not None:
        val = expire_date.strip() or '-1'
        args += ['-E', val]
        notes.append('账户到期 %s' % (val if val != '-1' else '永不过期'))
    if max_days is not None:
        try:
            days = int(max_days)
            if days <= 0:
                days = 99999
        except Exception:
            return False, '密码有效期必须是整数天数'
        args += ['-M', str(days)]
        notes.append('密码有效期 %s' % ('永不过期' if days >= 99999 else '%d 天' % days))
    if warn_days is not None:
        try:
            args += ['-W', str(max(0, int(warn_days)))]
            notes.append('到期前 %d 天提醒' % max(0, int(warn_days)))
        except Exception:
            return False, '警告天数必须是整数'
    if inactive_days is not None:
        try:
            args += ['-I', str(max(-1, int(inactive_days)))]
            notes.append('过期后宽限 %s' % ('不限' if int(inactive_days) < 0 else '%d 天' % int(inactive_days)))
        except Exception:
            return False, '宽限天数必须是整数'
    if must_change:
        args += ['-d', '0']
        notes.append('下次登录必须改密')
    args.append(name)
    if len(args) == 2:
        return True, '未修改任何项'
    rc, out = core.sh(' '.join(_q(a) for a in args), 30)
    if rc != 0:
        return False, (out or '').strip() or 'chage 失败（rc=%d）' % rc
    return True, '已更新 %s 的生效时间：%s' % (name, '；'.join(notes))


def lock_user(name):
    if not core.is_root():
        return False, '需要管理员权限'
    if name == 'root':
        return False, '不能禁用 root 账号'
    if name == core.session_user():
        return False, '不能禁用当前登录使用的账号（%s）' % name
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    try:
        uid = pwd.getpwnam(name).pw_uid
        if uid < UID_MIN:
            return False, '系统账号（UID %d）受保护，不能禁用' % uid
    except KeyError:
        pass
    rc, out = core.sh('usermod -L %s' % _q(name), 20)
    if rc != 0:
        return False, (out or '').strip() or 'usermod -L 失败'
    return True, '已禁用账户 %s（锁定密码，不能登录）' % name


def unlock_user(name):
    if not core.is_root():
        return False, '需要管理员权限'
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    rc, out = core.sh('usermod -U %s' % _q(name), 20)
    if rc != 0:
        return False, (out or '').strip() or 'usermod -U 失败'
    return True, '已启用账户 %s' % name


# ---------------------------------------------------------------- v1.4：sudo 快捷开关 / CSV 批量导入
def modify_sudo(name, enable):
    """把账号加入 / 移出 sudo 组（保留原主组与其它附加组）。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not _user_exists(name):
        return False, '用户不存在：%s' % name
    if name == 'root':
        return True, 'root 本身即超级用户，无需加入 sudo 组'
    try:
        grp.getgrnam('sudo')
    except KeyError:
        return False, '系统里没有 sudo 组（请确认 /etc/group）'
    row = user_info(name)
    if not row:
        return False, '用户不存在：%s' % name
    primary = row.get('primary') or ''
    extras = [g for g in row.get('groups', []) if g != primary]
    if enable:
        if 'sudo' in extras or primary == 'sudo':
            return True, '用户 %s 已在 sudo 组中' % name
        extras.append('sudo')
    else:
        if 'sudo' not in extras and primary != 'sudo':
            return True, '用户 %s 不在 sudo 组中' % name
        extras = [g for g in extras if g != 'sudo']
        if primary == 'sudo':
            return False, '用户 %s 的主组是 sudo，不能通过移出附加组取消；请先修改主组' % name
    ok, msg = set_groups(name, primary=primary, extra_groups=extras)
    if ok:
        core.audit('修改 sudo 权限', '%s → %s' % (name, '加入 sudo 组' if enable else '移出 sudo 组'), True, name)
        return True, ('已将 %s 加入 sudo 组（重新登录后可用 sudo）' if enable else '已将 %s 移出 sudo 组（重新登录后失去 sudo 权限）') % name
    return False, msg


CSV_HEADERS = ['用户名', '全名/备注', '密码', '主组', '附加组', '到期日']


def parse_users_csv(path):
    """解析批量导入 CSV。列顺序：用户名,全名/备注,密码,主组,附加组,到期日。

    第一行可以是表头（含「用户名」或 username）也可直接是数据；# 开头为注释；
    附加组用分号 ; 或中文分号 ； 分隔；主组留空 = 自动创建同名主组；到期日 YYYY-MM-DD 或留空。
    返回 [{'name','gecos','password','primary','extras','expire'}]。
    """
    rows = []
    raw = None
    for enc in ('utf-8-sig', 'utf-8', 'gbk', 'gb18030'):
        try:
            with open(path, 'r', encoding=enc) as fp:
                raw = fp.read()
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if raw is None:
        raise ValueError('无法识别文件编码（请另存为 UTF-8 或 GBK 的 CSV）')
    first = True
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        parts = [p.strip() for p in s.split(',')]
        if first and parts and parts[0].lower() in ('username', '用户名', 'user', 'name'):
            first = False
            continue
        first = False
        while len(parts) < 6:
            parts.append('')
        rows.append({'name': parts[0], 'gecos': parts[1], 'password': parts[2],
                     'primary': parts[3], 'extras': parts[4], 'expire': parts[5]})
    return rows


def import_users_csv(path, must_change=True):
    """按 CSV 批量新建账号。返回 [{'name','ok','msg'}]。"""
    results = []
    if not core.is_root():
        return [{'name': '', 'ok': False, 'msg': '需要管理员权限'}]
    try:
        rows = parse_users_csv(path)
    except Exception as exc:  # noqa
        return [{'name': '', 'ok': False, 'msg': str(exc)}]
    if not rows:
        return [{'name': '', 'ok': False, 'msg': 'CSV 里没有数据行（列：用户名,全名/备注,密码,主组,附加组,到期日）'}]
    for r in rows:
        name = (r['name'] or '').strip()
        extras = [g.strip() for g in (r['extras'] or '').replace('；', ';').replace(',', ';').split(';')
                  if g.strip() and g.strip() not in ('-', '无', 'none', 'never', '—')]
        primary = (r['primary'] or '').strip()
        if primary in ('自动', '自动创建', '-', 'auto', '无', 'none', '—'):
            primary = ''
        expire = (r['expire'] or '').strip()
        if expire in ('-', '永不过期', 'never'):
            expire = ''
        pw = r['password'] or ''
        ok, msg = add_user(name, password=pw, gecos=r['gecos'] or '', primary_group=primary or None,
                           extra_groups=extras, expire_date=expire, must_change=bool(pw and must_change))
        results.append({'name': name, 'ok': ok, 'msg': msg})
    ok_n = len([x for x in results if x['ok']])
    core.audit('批量导入用户', '共 %d 条，成功 %d 条' % (len(results), ok_n), ok_n == len(results), os.path.basename(path))
    return results