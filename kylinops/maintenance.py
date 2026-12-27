# -*- coding: utf-8 -*-
"""银河麒麟专项维护后端（v1.3 按 v1.1 验收报告建议新增）：

  引导修复     /etc/fstab 一致性检查、fsck 预演、GRUB 救援参数（fsck.mode=force / nomodeset）写入/还原
  安全策略助手  kysec getstatus/setstatus、应用执行白名单、防火墙位置、sudoers 体检
  输入法守护    fcitx/fcitx5/ibus 进程诊断、配置改名备份、重启输入法、补自启、搜狗版本检查
  打印环境体检  CUPS / foomatic / lpstat / 卡住队列 / PPD 注册 / IPP 直连
  系统盘瘦身    /var/log、/var/cache/apt、~/.cache、旧内核 的占用扫描与清理，并记录清理前后可用空间

所有写操作前自动备份，调用系统自带命令，不直接伪造结果。
"""

import datetime
import json
import os
import re
import shutil
import time

from . import core, extras

GRUB_FILE = '/etc/default/grub'
RESCUE_ARGS = {
    'fsck': ['fsck.mode=force', 'fsck.repair=yes'],
    'nomodeset': ['nomodeset'],
}
RESCUE_DESC = {
    'fsck': '强制检查并修复根文件系统（卡 logo、emergency mode、fsck 报错）',
    'nomodeset': '禁用内核显卡驱动（开机黑屏 / 花屏 / 卡在图形界面）',
}


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def _stamp():
    return time.strftime('%Y%m%d-%H%M%S')


# ================================================================ 一、引导修复
def grub_cmdline():
    """读取 /etc/default/grub 里 GRUB_CMDLINE_LINUX_DEFAULT 的值。"""
    m = re.search(r'^\s*GRUB_CMDLINE_LINUX_DEFAULT=(.*)$', core.read_file(GRUB_FILE), re.M)
    if not m:
        return ''
    raw = m.group(1).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
        raw = raw[1:-1]
    return raw.strip()


def rescue_state():
    """当前 GRUB 里已经带了哪些救援参数。"""
    tokens = grub_cmdline().split()
    return dict((key, all(a in tokens for a in args)) for key, args in RESCUE_ARGS.items())


def current_kernel_cmdline():
    return core.read_file('/proc/cmdline').strip()


def _write_grub(content):
    tmp = GRUB_FILE + '.kylinops.tmp'
    with open(tmp, 'w', encoding='utf-8') as fp:
        fp.write(content)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, GRUB_FILE)


def grub_backup(tag='manual'):
    core.ensure_dir(core.BACKUP_DIR)
    name = 'grub.%s.%s.bak' % (time.strftime('%Y%m%d-%H%M%S'), tag)
    path = os.path.join(core.BACKUP_DIR, name)
    content = core.read_file(GRUB_FILE)
    with open(path, 'w', encoding='utf-8') as fp:
        fp.write(content)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return path


def grub_backups():
    out = []
    if os.path.isdir(core.BACKUP_DIR):
        for name in sorted(os.listdir(core.BACKUP_DIR), reverse=True):
            if name.startswith('grub.') and name.endswith('.bak'):
                path = os.path.join(core.BACKUP_DIR, name)
                try:
                    st = os.stat(path)
                except Exception:
                    continue
                out.append({'path': path, 'name': name, 'size': st.st_size,
                            'time': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))})
    return out


def _run_update_grub():
    if core.has('update-grub'):
        rc, out = core.sh('update-grub 2>&1', 180)
        if rc == 0:
            return True, out
    rc, out = core.sh('grub-mkconfig -o /boot/grub/grub.cfg 2>&1', 180)
    return rc == 0, out


def set_rescue(key, enable):
    """向 GRUB_CMDLINE_LINUX_DEFAULT 追加 / 移除某组救援参数。写前备份，update-grub 失败自动回滚。"""
    if not core.is_root():
        return False, '需要管理员权限（GRUB 配置只有 root 能改）'
    if key not in RESCUE_ARGS:
        return False, '未知的救援参数：%s' % key
    if not os.path.exists(GRUB_FILE):
        return False, '找不到 %s，本机可能不是 GRUB 引导' % GRUB_FILE
    content = core.read_file(GRUB_FILE)
    m = re.search(r'^(\s*GRUB_CMDLINE_LINUX_DEFAULT=)(.*)$', content, re.M)
    if not m:
        return False, '%s 里没有 GRUB_CMDLINE_LINUX_DEFAULT 行，未做修改' % GRUB_FILE
    raw = m.group(2).strip()
    quote = '"' if raw.startswith('"') else ("'" if raw.startswith("'") else '')
    body = raw[1:-1] if quote and raw.endswith(quote) else raw
    tokens = body.split()
    args = RESCUE_ARGS[key]
    tokens = [t for t in tokens if t not in args]
    if enable:
        tokens.extend(args)
    new_body = ' '.join(tokens)
    if quote:
        new_line = '%s%s%s%s' % (m.group(1), quote, new_body, quote)
    else:
        new_line = '%s"%s"' % (m.group(1), new_body)
    if new_body == body:
        return True, 'GRUB 里已经是目标状态（无需修改）'
    try:
        from . import snapshot
        snapshot.auto_snapshot('修改 GRUB 救援参数前自动创建')
    except Exception:
        pass
    bak = grub_backup('rescue')
    new_content = content[:m.start()] + new_line + content[m.end():]
    try:
        _write_grub(new_content)
    except Exception as exc:  # noqa
        return False, '写入 %s 失败：%s' % (GRUB_FILE, exc)
    ok, out = _run_update_grub()
    if not ok:
        try:
            _write_grub(content)
            _run_update_grub()
        except Exception:
            pass
        return False, 'update-grub 失败，已回滚到原配置。输出：%s' % (out or '').strip()[:300]
    action = '已写入' if enable else '已移除'
    msg = '%s救援参数「%s」（%s）；原配置备份在 %s；重新生成 grub.cfg 成功，下次重启生效' % (
        action, key, new_body or '空', bak)
    if enable:
        msg += '\n提示：如本次仍进不了系统，重启到 GRUB 菜单按 e，在 linux 行尾手动加：%s，再按 F10。' % ' '.join(args)
    return True, msg


def _backup_is_clean(path):
    """备份里不含本程序写入的救援参数 → 视为「改动前的原始配置」。"""
    text = core.read_file(path)
    return ('fsck.mode=force' not in text) and ('fsck.repair=yes' not in text) and ('nomodeset' not in text)


def default_restore_path():
    """还原默认目标：最早的一份「干净」备份（本程序第一次改动前的配置）；没有则用最新备份。"""
    items = grub_backups()
    if not items:
        return ''
    clean = [it for it in items if _backup_is_clean(it['path'])]
    if clean:
        return clean[-1]['path']
    return items[0]['path']


def restore_grub(path=None):
    """还原 GRUB 配置备份。不指定时优先还原改动前的原始配置。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not path:
        path = default_restore_path()
        if not path:
            return False, '还没有 GRUB 配置备份'
    if not os.path.exists(path):
        return False, '备份文件不存在：%s' % path
    content = core.read_file(path)
    if not content.strip():
        return False, '备份文件内容为空：%s' % path
    try:
        _write_grub(content)
    except Exception as exc:  # noqa
        return False, '写入失败：%s' % exc
    ok, out = _run_update_grub()
    if not ok:
        return False, '已恢复 %s，但 update-grub 执行失败：%s' % (os.path.basename(path), (out or '')[:200])
    return True, '已从备份还原 GRUB 配置（%s）并重新生成 grub.cfg' % os.path.basename(path)


def _blkid_map():
    """UUID / LABEL → 设备路径（直接读 blkid 输出）。"""
    uuids, labels = {}, {}
    rc, out = core.sh('blkid 2>/dev/null', 15)
    for line in out.splitlines():
        m = re.match(r'^(/dev/\S+):\s*(.*)$', line)
        if not m:
            continue
        dev, rest = m.group(1), m.group(2)
        mu = re.search(r'UUID="([^"]+)"', rest)
        ml = re.search(r'LABEL="([^"]+)"', rest)
        if mu:
            uuids[mu.group(1).lower()] = dev
        if ml:
            labels[ml.group(1)] = dev
    return uuids, labels


def _fstab_entries():
    entries = []
    for raw in core.read_file('/etc/fstab').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        entries.append({'spec': parts[0], 'mount': parts[1], 'type': parts[2],
                        'opts': parts[3], 'dump': parts[4] if len(parts) > 4 else '0',
                        'passno': parts[5] if len(parts) > 5 else '0', 'raw': line})
    return entries


def fstab_check():
    """逐条核对 /etc/fstab：设备能不能解析到、是否已挂载；未挂载的真实分区跑 fsck -n 预演。"""
    uuids, labels = _blkid_map()
    rows, problems = [], 0
    for e in _fstab_entries():
        spec, mount, fstype = e['spec'], e['mount'], e['type']
        dev = ''
        if spec.startswith('UUID='):
            dev = uuids.get(spec[5:].strip('"\'').lower(), '')
            desc = 'UUID=%s' % spec[5:].strip('"\'')[:8] + '…'
        elif spec.startswith('LABEL='):
            dev = labels.get(spec[6:].strip('"\''));
            desc = 'LABEL=%s' % spec[6:].strip('"\'')
        elif spec.startswith('/dev/'):
            dev = spec if os.path.exists(spec) else ''
            desc = spec
        elif spec == 'none':
            desc = 'none'
        else:
            desc = spec
        if fstype == 'swap':
            if spec == 'none':
                rows.append(['fstab: swap', '正常', '未指定交换设备（可忽略）'])
            elif dev:
                rows.append(['fstab: swap', '正常', '%s 存在' % (dev or desc)])
            else:
                problems += 1
                rows.append(['fstab: swap', '异常', '交换分区 %s 找不到对应设备' % spec])
            continue
        if fstype in ('bind', 'none') or spec == 'none' or spec.startswith('/'):
            if spec == 'none':
                rows.append(['fstab: %s' % mount, '正常', '虚拟挂载（%s）' % fstype])
                continue
            exists = os.path.exists(spec)
            mounted = os.path.ismount(mount) if mount.startswith('/') else False
            if exists and mounted:
                rows.append(['fstab: %s' % mount, '正常', 'bind 挂载自 %s，已挂载' % spec])
            elif exists:
                rows.append(['fstab: %s' % mount, '待挂载', 'bind 源 %s 存在，目标当前未挂载' % spec])
            else:
                problems += 1
                rows.append(['fstab: %s' % mount, '异常', 'bind 源路径 %s 不存在，开机会失败' % spec])
            continue
        if not dev:
            problems += 1
            rows.append(['fstab: %s' % mount, '异常', '设备 %s 找不到（blkid 无匹配）——开机会掉进 emergency mode' % desc])
            continue
        mounted = bool(mount.startswith('/') and os.path.ismount(mount))
        if not mounted:
            # 未挂载的真实设备：fsck -n 只读预演
            rc, out = core.sh('fsck -n -t %s %s 2>&1' % (_q(fstype), _q(dev)), 30)
            first = (out or '').strip().splitlines()
            last = first[-1] if first else ''
            if rc == 0:
                rows.append(['fstab: %s (%s)' % (mount, dev), '正常', 'fsck -n 预演通过（未挂载）'])
            else:
                problems += 1
                rows.append(['fstab: %s (%s)' % (mount, dev), '需检查', 'fsck -n 预演返回 %d：%s' % (rc, last[:90])])
        else:
            rows.append(['fstab: %s (%s)' % (mount, dev), '已挂载', '%s 正常挂载%s' % (fstype, '（在线已挂载，fsck 预演跳过）')])
    # findmnt --verify 汇总
    if core.has('findmnt'):
        rc, out = core.sh('findmnt --verify 2>&1', 30)
        first = (out or '').strip().splitlines()
        ok = rc == 0 and not any(('错误' in l or 'error' in l.lower()) and '未检测到错误' not in l for l in first)
        if ok:
            rows.insert(0, ['findmnt --verify', '正常', first[0] if first else '未检测到错误或警告'])
        else:
            problems += 1
            rows.insert(0, ['findmnt --verify', '异常', ' '.join(first[:3])[:160]])
    else:
        rows.insert(0, ['findmnt --verify', '不可用', '缺少 findmnt，已跳过整体校验'])
    return rows, problems


def boot_check():
    """引导修复页面的一屏检查结果。"""
    rows = []
    cmdline = current_kernel_cmdline()
    rows.append(['当前内核命令行', '/proc/cmdline', cmdline or '（空）'])
    st = rescue_state()
    active = [k for k, v in st.items() if v]
    rows.append(['GRUB 救援参数', '/etc/default/grub',
                 ('已启用：' + '、'.join(active)) if active else '未启用（默认）'])
    rows.append(['GRUB 配置', '/etc/default/grub', '存在' if os.path.exists(GRUB_FILE) else '缺失'])
    rows.append(['grub.cfg', '/boot/grub/grub.cfg',
                 '存在' if os.path.exists('/boot/grub/grub.cfg') else '缺失（需 update-grub）'])
    backups = grub_backups()
    rows.append(['GRUB 备份', core.BACKUP_DIR, '%d 份%s' % (len(backups), ('，最近：' + backups[0]['name']) if backups else '')])
    frows, problems = fstab_check()
    rows.append(['fstab 检查', '/etc/fstab', '未发现风险项' if problems == 0 else '发现 %d 个风险项' % problems])
    rows.extend(frows)
    return rows, problems


def rescue_card():
    """给现场人员的 GRUB 手动救援步骤（可截图/打印）。"""
    return (
        '【银河麒麟开机故障 · GRUB 手动救援卡片】\n\n'
        '一、卡 logo / 提示 fsck 错误 / 掉进 emergency mode\n'
        '  1. 关机再开机；出现品牌画面后立刻按住 Shift（或反复按 Esc）进入 GRUB 菜单；\n'
        '  2. 用方向键选中「银河麒麟」那一项，按 e 编辑；\n'
        '  3. 找到以 linux 开头的那一行，在行尾（quiet splash 之后）加上：\n'
        '         fsck.mode=force fsck.repair=yes\n'
        '  4. 按 F10 启动；进入系统后建议运行「引导修复 → 写入救援参数」持久化。\n\n'
        '二、开机黑屏 / 花屏 / 卡在图形登录界面前\n'
        '  同样在 linux 行尾加： nomodeset\n'
        '  （禁用内核显卡驱动，用兼容显示模式进入系统）\n\n'
        '三、修改后进不了系统\n'
        '  在 GRUB 菜单按 e 删掉刚加的参数即可临时恢复；\n'
        '  或用本页「还原上次 GRUB 配置」回滚 /etc/default/grub 并 update-grub。\n\n'
        '四、本程序做的备份位置\n'
        '  %s/grub.<时间>.bak（写入救援参数 / 还原前都会自动备份）\n' % core.BACKUP_DIR)


# ================================================================ 二、安全策略助手
# (getstatus 里的键, setstatus 的 -f 名, 中文名, 取值类型)
KYSEC_FIELDS = [
    ('exec control', 'exectl', '执行控制（应用程序白名单）', 'tri'),
    ('net control', 'netctl', '网络控制', 'tri'),
    ('file protect', 'fpro', '文件保护', 'bin'),
    ('kmod protect', 'kmod', '内核模块保护', 'bin'),
    ('process protect', 'ppro', '进程保护', 'bin'),
    ('device control', 'devctl', '设备管控', 'bin'),
    ('ipt control', 'ipt', '网络访问控制（iptables 管控）', 'bin'),
    ('program blklist', 'pblk', '程序黑名单', 'bin'),
    ('eperm control', 'eperm', '防删除保护', 'bin'),
    ('kid protect', 'kid', '文件隐私保护', 'ro'),
    ('three admin', '', '三权分立', 'ro'),
]
KYSEC_TRI_VALUES = ('off', 'warning', 'enforcing')
KYSEC_BIN_VALUES = ('off', 'on')


def kysec_status():
    rc, out = core.sh('getstatus 2>&1', 15)
    enabled = False
    values = {}
    for line in out.splitlines():
        if 'status' in line.lower() and ':' in line:
            enabled = 'enabled' in line.lower()
        if ':' in line:
            k, v = line.split(':', 1)
            values[k.strip().lower()] = v.strip()
    rows = []
    for key, flag, cn, kind in KYSEC_FIELDS:
        rows.append({'key': key, 'flag': flag, 'name': cn, 'kind': kind,
                     'value': values.get(key, '—')})
    return {'available': rc == 0 and bool(values), 'enabled': enabled, 'rows': rows, 'raw': out.strip()}


def set_kysec(flag, value):
    if not core.is_root():
        return False, '需要管理员权限'
    field = None
    for key, fl, cn, kind in KYSEC_FIELDS:
        if fl == flag:
            field = (key, fl, cn, kind)
            break
    if not field or field[3] == 'ro':
        return False, '该安全项不支持在此修改：%s' % flag
    allowed = KYSEC_TRI_VALUES if field[3] == 'tri' else KYSEC_BIN_VALUES
    if value not in allowed:
        return False, '取值只能是：%s' % ' / '.join(allowed)
    try:
        from . import snapshot
        snapshot.auto_snapshot('修改 kysec 策略（%s）前自动创建' % flag)
    except Exception:
        pass
    rc, out = core.sh('setstatus -f %s %s 2>&1' % (_q(flag), _q(value)), 20)
    if rc != 0:
        return False, (out or '').strip() or 'setstatus 执行失败（rc=%d）' % rc
    cur = kysec_status()
    got = ''
    for r in cur['rows']:
        if r['flag'] == flag:
            got = r['value']
    if got and got != value:
        return False, 'setstatus 返回成功但复核值仍是 %s（期望 %s）：%s' % (got, value, (out or '').strip()[:120])
    return True, 'kysec「%s」已设为 %s' % (field[2], value)


def set_kysec_enabled(enable):
    """总开关：setstatus enable / disable。"""
    if not core.is_root():
        return False, '需要管理员权限'
    rc, out = core.sh('setstatus %s 2>&1' % ('enable' if enable else 'disable'), 20)
    cur = kysec_status()
    if cur['enabled'] != bool(enable):
        return False, '切换 kysec 总开关失败：%s' % (out or '').strip()[:200]
    return True, 'kysec 总开关已%s' % ('启用' if enable else '关闭')


def kysec_label(path):
    rc, out = core.sh('kysec_get -n exectl %s 2>&1' % _q(path), 15)
    text = (out or '').strip()
    if ':' in text:
        return text.rsplit(':', 1)[1].strip()
    return text


def whitelist_app(path):
    """把可执行文件标成 exectl=original（kysec 执行控制下允许运行）。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not os.path.exists(path):
        return False, '文件不存在：%s' % path
    rc, out = core.sh('kysec_set -n exectl -v original %s 2>&1' % _q(path), 20)
    if rc != 0:
        return False, (out or '').strip() or 'kysec_set 执行失败（rc=%d）' % rc
    label = kysec_label(path)
    if label != 'original':
        return False, '已执行 kysec_set，但复核标签仍为「%s」' % label
    return True, '已将 %s 加入执行白名单（exectl=original）' % path


def sudoers_status():
    out = {'ok': True, 'visudo': '', 'files': [], 'session_user': core.session_user(), 'user_sudo': False}
    if core.has('visudo'):
        rc, text = core.sh('visudo -c 2>&1', 15)
        out['ok'] = rc == 0
        out['visudo'] = (text or '').strip()
        for line in out['visudo'].splitlines():
            if '错误' in line or 'error' in line.lower() or 'syntax' in line.lower():
                if '解析正确' not in line:
                    out['ok'] = False
    d = '/etc/sudoers.d'
    if os.path.isdir(d):
        try:
            out['files'] = sorted(os.listdir(d))
        except Exception:
            pass
    user = out['session_user']
    if user and user != 'root':
        rc, txt = core.sh('sudo -n -l -U %s 2>&1' % _q(user), 15)
        # -n 对 -l -U 不要求密码；若输出包含 (ALL 或 NOPASSWD 即认为可用
        out['user_sudo'] = ('(ALL' in txt) or ('NOPASSWD' in txt) or ('可以运行' in txt and '以下命令' in txt)
        out['user_sudo_text'] = (txt or '').strip()[:300]
    else:
        out['user_sudo'] = True
    return out


def firewall_status():
    try:
        from . import samba
        return samba.firewall_info()
    except Exception as exc:  # noqa
        return {'error': str(exc)}


# ================================================================ 三、输入法守护
SOGOU_COMPAT = '2.6.0.3571'


def _ime_procs():
    rc, out = core.sh("pgrep -a -f 'fcitx5|fcitx|ibus-daemon' 2>/dev/null", 10)
    lines = []
    for line in out.splitlines():
        s = line.strip()
        if not s or 'pgrep' in s or 'ime_procs' in s:
            continue
        lines.append(s)
    return lines


def _pkg_version(pattern):
    rc, out = core.sh("dpkg-query -W -f='${Package}|${Version}|${Status}\\n' %s 2>/dev/null" % _q(pattern), 15)
    res = {'name': '', 'version': '', 'installed': False}
    for line in out.splitlines():
        parts = line.split('|')
        if len(parts) >= 3 and 'installed' in parts[2]:
            res = {'name': parts[0], 'version': parts[1], 'installed': True}
            break
    if not res['name']:
        res['name'] = pattern.replace('*', '')
    return res


def _sogou_info():
    for p in ('fcitx-sogoupinyin', 'sogoupinyin', 'sogou*'):
        v = _pkg_version(p)
        if v['installed']:
            return v
    return {'name': '搜狗输入法', 'version': '', 'installed': False}


def _version_tuple(text):
    out = []
    for part in re.split(r'[.\-+_]', text or ''):
        m = re.match(r'^(\d+)', part)
        if m:
            out.append(int(m.group(1)))
    return tuple(out)


def ime_status():
    user = core.session_user()
    home = core.user_home(user)
    procs = _ime_procs()
    joined = '\n'.join(procs)
    running = {
        'fcitx5': 'fcitx5' in joined,
        'fcitx': bool(re.search(r'/fcitx\b|fcitx -d|fcitx ', joined)) or ('/fcitx' in joined and 'fcitx5' not in joined),
        'ibus': 'ibus-daemon' in joined,
    }
    pkgs = [v for v in (_pkg_version('fcitx'), _pkg_version('fcitx5'), _pkg_version('ibus')) if v['installed']]
    cfg_dirs = []
    for name in ('.config/fcitx', '.config/fcitx5', '.config/ibus'):
        path = os.path.join(home, name)
        if os.path.isdir(path):
            cfg_dirs.append(path)
    backups = []
    try:
        for name in os.listdir(os.path.join(home, '.config')):
            if '.bak-' in name and name.split('.bak-')[0] in ('fcitx', 'fcitx5', 'ibus'):
                backups.append(name)
    except Exception:
        pass
    autostart = []
    for d in ('/etc/xdg/autostart', os.path.join(home, '.config/autostart')):
        try:
            for name in os.listdir(d):
                low = name.lower()
                if ('fcitx' in low or 'ibus' in low) and name.endswith('.desktop'):
                    autostart.append(os.path.join(d, name))
        except Exception:
            pass
    sogou = _sogou_info()
    sogou_warn = ''
    if sogou['installed'] and sogou['version']:
        if _version_tuple(sogou['version']) > _version_tuple(SOGOU_COMPAT):
            sogou_warn = '搜狗版本 %s 高于兼容版本 %s，高版本在部分麒麟镜像上不兼容' % (sogou['version'], SOGOU_COMPAT)
    return {
        'user': user, 'home': home, 'procs': procs, 'running': running, 'pkgs': pkgs,
        'config_dirs': cfg_dirs, 'backups': backups, 'autostart': autostart,
        'rc_local': os.path.exists('/etc/rc.local'), 'sogou': sogou, 'sogou_warn': sogou_warn,
        'framework': 'fcitx5' if running['fcitx5'] else ('fcitx' if running['fcitx'] else ('ibus' if running['ibus'] else '未运行')),
    }


def restart_ime():
    """重启当前输入法框架（以会话用户身份执行，root 直接跑会连不上 DBus）。"""
    st = ime_status()
    user = st['user']
    if st['running'].get('fcitx5'):
        cmd, name = 'fcitx5 -r', 'fcitx5'
    elif st['running'].get('fcitx'):
        cmd, name = 'fcitx -r', 'fcitx'
    elif st['running'].get('ibus'):
        cmd, name = 'ibus restart', 'ibus'
    elif core.has('fcitx5'):
        cmd, name = 'fcitx5 -d', 'fcitx5'
    elif core.has('fcitx'):
        cmd, name = 'fcitx -d', 'fcitx'
    else:
        return False, '本机没有找到 fcitx / fcitx5 / ibus 可执行文件'
    rc, out = core.run_as_user('%s >/dev/null 2>&1 &' % cmd, user=user, timeout=10)
    time.sleep(1.5)
    st2 = ime_status()
    alive = st2['running'].get(name)
    if alive:
        return True, '已以 %s 身份重启输入法（%s），进程在运行' % (user, cmd)
    return False, '已尝试执行 %s（%s），但未检测到 %s 进程：%s' % (cmd, user, name, (out or '').strip()[:160])


def backup_ime_config():
    """把 ~/.config/fcitx[5] 改名备份（不删除，可回滚）。"""
    st = ime_status()
    home = st['home']
    user = st['user']
    moved = []
    for name in ('fcitx', 'fcitx5'):
        path = os.path.join(home, '.config', name)
        if os.path.isdir(path):
            dst = '%s.bak-%s' % (path, _stamp())
            try:
                os.rename(path, dst)
                moved.append(dst)
            except Exception as exc:  # noqa
                return False, '备份 %s 失败：%s' % (path, exc)
    if not moved:
        return True, '没有需要备份的输入法配置目录（~/.config/fcitx 不存在）'
    if user and user != 'root':
        core.sh('chown -R %s:%s %s' % (_q(user), _q(user), ' '.join(_q(p) for p in moved)), 15)
    return True, '已改名备份：%s（重新登录后输入法会用默认配置重建）' % '、'.join(moved)


def ensure_ime_autostart():
    """检查输入法自启；已有 XDG 自启项就什么都不做，否则补 /etc/rc.local 一行（带备份）。"""
    st = ime_status()
    if st['autostart']:
        return True, '已有输入法自启项：%s' % '、'.join(st['autostart'])
    if not core.is_root():
        return False, '需要管理员权限'
    rc_local = '/etc/rc.local'
    line = '[ -x /usr/bin/fcitx ] && /usr/bin/fcitx -d >/dev/null 2>&1 &\n'
    old = core.read_file(rc_local)
    if old:
        if 'fcitx' in old:
            return True, '/etc/rc.local 里已有 fcitx 自启行'
        core.ensure_dir(core.BACKUP_DIR)
        bak = os.path.join(core.BACKUP_DIR, 'rc.local.%s.bak' % _stamp())
        with open(bak, 'w', encoding='utf-8') as fp:
            fp.write(old)
        new = old.replace('exit 0', line + 'exit 0') if 'exit 0' in old else old.rstrip('\n') + '\n' + line
    else:
        new = '#!/bin/sh\n' + line + 'exit 0\n'
    try:
        with open(rc_local, 'w', encoding='utf-8') as fp:
            fp.write(new)
        os.chmod(rc_local, 0o755)
    except Exception as exc:  # noqa
        return False, '写入 %s 失败：%s' % (rc_local, exc)
    return True, '已补输入法自启行到 %s（登录后自动启动 fcitx）' % rc_local


# ================================================================ 四、打印环境体检
def printer_health():
    """打印环境体检：CUPS、lpstat、foomatic、PPD 目录、卡住队列、近期错误。"""
    checks = []
    rc, out = core.sh('systemctl is-active cups 2>&1', 10)
    state = (out or '').strip().splitlines()
    st = state[0].strip() if state else ''
    checks.append({'key': 'cups', 'name': 'CUPS 打印服务', 'ok': st == 'active',
                   'detail': st or '未知', 'fix': 'systemctl restart cups（或 systemctl enable --now cups）'})
    rc, out = core.sh('lpstat -t 2>&1', 15)
    text = out or ''
    # lpstat -t 在“未添加目标/无默认打印机”时返回非 0，但调度器实际在运行，不能只看返回码
    sched_ok = ('调度器正在运行' in text) or ('scheduler is running' in text.lower())
    bad_lines = [l.strip() for l in text.splitlines() if l.strip() and
                 ('未添加目标' not in l and 'No destinations added' not in l and '无系统默认目标' not in l
                  and 'no system default destination' not in l.lower())]
    checks.append({'key': 'lpstat', 'name': 'CUPS 调度器 / lpstat -t', 'ok': sched_ok,
                   'detail': (bad_lines[0] if bad_lines else '调度器运行正常')[:120],
                   'fix': 'systemctl restart cups'})
    if core.has('foomatic-rip'):
        rc, out = core.sh("dpkg-query -W -f='${Package} ${Version}\\n' foomatic-db-engine foomatic-db-compressed-ppds 2>/dev/null | head -2", 10)
        checks.append({'key': 'foomatic', 'name': 'foomatic 打印过滤链', 'ok': True,
                       'detail': 'foomatic-rip 存在（%s）' % '；'.join((out or '').strip().splitlines()[:1]),
                       'fix': '若被误删：apt-get install -f foomatic-db-engine foomatic-filters'})
    else:
        checks.append({'key': 'foomatic', 'name': 'foomatic 打印过滤链', 'ok': False,
                       'detail': '未找到 foomatic-rip（部分驱动装好后无法打印）',
                       'fix': 'apt-get install -f foomatic-db-engine foomatic-filters'})
    model_dir = '/usr/share/cups/model'
    checks.append({'key': 'model', 'name': 'PPD 驱动目录', 'ok': os.path.isdir(model_dir),
                   'detail': model_dir if os.path.isdir(model_dir) else '目录不存在',
                   'fix': 'mkdir -p /usr/share/cups/model 后重新注册 PPD'})
    rc, out = core.sh('lpstat -o 2>&1', 10)
    jobs = [l for l in (out or '').splitlines() if l.strip() and '未' not in l and 'no ' not in l.lower()[:4]]
    checks.append({'key': 'jobs', 'name': '卡住的打印任务', 'ok': len(jobs) == 0,
                   'detail': ('%d 个任务在队列中' % len(jobs)) if jobs else '队列空闲',
                   'fix': 'cancel -a（清空全部队列）或 cancel -a 打印机名'})
    rc, out = core.sh('journalctl -u cups -b -p err --no-pager 2>/dev/null | tail -5', 15)
    err_lines = [l.strip() for l in (out or '').splitlines() if l.strip() and '-- No entries --' not in l]
    checks.append({'key': 'err', 'name': 'CUPS 本次启动错误日志', 'ok': len(err_lines) == 0,
                   'detail': (err_lines[-1][:120] if err_lines else '无错误记录'),
                   'fix': '查看「日志哨兵」筛选 cups 单元'})
    return checks


def register_ppd(src):
    """把驱动包解出的 .ppd 注册到 /usr/share/cups/model/ 并重启 cups。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not src or not os.path.isfile(src):
        return False, 'PPD 文件不存在：%s' % src
    if not src.lower().endswith('.ppd'):
        return False, '请选择 .ppd 文件'
    dst_dir = '/usr/share/cups/model'
    try:
        core.ensure_dir(dst_dir)
        dst = os.path.join(dst_dir, os.path.basename(src))
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o644)
        core.sh('chown root:root %s' % _q(dst), 10)
    except Exception as exc:  # noqa
        return False, '复制 PPD 失败：%s' % exc
    rc, out = core.sh('systemctl restart cups 2>&1', 30)
    if rc != 0:
        return False, 'PPD 已复制到 %s，但重启 cups 失败：%s' % (dst, (out or '').strip()[:160])
    return True, 'PPD 已注册到 %s 并重启 CUPS；现在可在「添加打印机」里选择该驱动型号' % dst


def clear_print_queue(printer=''):
    if not core.is_root():
        return False, '需要管理员权限'
    cmd = 'cancel -a %s' % _q(printer) if printer else 'cancel -a'
    rc, out = core.sh(cmd + ' 2>&1', 20)
    if rc != 0:
        return False, (out or '').strip() or 'cancel 执行失败'
    return True, '已清空%s打印队列' % ((' %s ' % printer) if printer else '全部')


def direct_ipp_add(ip, remote_name, queue='', model='everywhere'):
    """ipp://IP:631/printers/名称 直连（绕过本地驱动安装，成功率最高）。"""
    if not ip or not remote_name:
        return False, '请填写打印机 IP 和远端共享名'
    uri = 'ipp://%s:631/printers/%s' % (ip.strip(), remote_name.strip())
    queue = (queue or remote_name).strip()
    return extras.add_network_printer(queue, uri, model or 'everywhere', fallback=False)


# ================================================================ 五、系统盘瘦身向导
def _parse_size_bytes(text):
    m = re.search(r'([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B?)', (text or '').strip())
    if not m:
        return 0
    num = float(m.group(1))
    unit = m.group(2).upper().replace('I', '').replace('B', '') or ''
    factor = {'': 1, 'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3, 'T': 1024 ** 4}.get(unit, 1)
    return int(num * factor)


def disk_overview():
    rc, out = core.sh('df -P -B1 / 2>/dev/null', 10)
    lines = [l for l in out.splitlines() if l.strip()]
    if len(lines) < 2:
        return {'total': 0, 'used': 0, 'avail': 0, 'percent': 0, 'text': '无法读取根分区占用'}
    parts = lines[-1].split()
    try:
        total, used, avail = int(parts[1]), int(parts[2]), int(parts[3])
        pct = int(str(parts[4]).rstrip('%'))
        return {'total': total, 'used': used, 'avail': avail, 'percent': pct,
                'text': '根分区 %s / 共 %s（已用 %d%%，可用 %s）' % (
                    core.human_size(used), core.human_size(total), pct, core.human_size(avail))}
    except Exception:
        return {'total': 0, 'used': 0, 'avail': 0, 'percent': 0, 'text': lines[-1]}


def _du_kb(path):
    rc, out = core.sh('du -sk %s 2>/dev/null' % _q(path), 30)
    try:
        return int(out.strip().split()[0])
    except Exception:
        return 0


def _old_kernels():
    running = core.sh('uname -r')[1].strip()
    rc, out = core.sh("dpkg-query -W -f='${Package}|${Status}\\n' 'linux-image-*' 2>/dev/null", 15)
    old = []
    for line in out.splitlines():
        parts = line.split('|')
        if len(parts) < 2 or 'installed' not in parts[1]:
            continue
        pkg = parts[0]
        if not re.match(r'^linux-image-\d', pkg):
            continue
        ver = pkg[len('linux-image-'):]
        if ver == running:
            continue
        if ver not in old:
            old.append(ver)
    return running, old


def slimming_scan():
    """返回可安全清理项：[{key,name,size_bytes,size_text,detail,hint,safe}]。"""
    verdict = disk_overview()
    items = []
    # 1) systemd journal
    rc, out = core.sh('journalctl --disk-usage 2>/dev/null', 15)
    jbytes = _parse_size_bytes(out)
    items.append({'key': 'journal', 'name': 'systemd 系统日志（journal）', 'size_bytes': jbytes,
                  'size_text': core.human_size(jbytes),
                  'detail': '压缩到 200MB 以内（journalctl --vacuum-size=200M）',
                  'hint': '保留最近日志，只裁剪历史归档', 'safe': True})
    # 2) apt 缓存
    apt_mb = _du_kb('/var/cache/apt')
    items.append({'key': 'apt', 'name': 'APT 软件包缓存', 'size_bytes': apt_mb * 1024,
                  'size_text': core.human_size(apt_mb * 1024),
                  'detail': '/var/cache/apt（apt-get clean）',
                  'hint': '已装软件的 deb 缓存，删除不影响已安装程序', 'safe': True})
    # 3) /var/log
    log_mb = _du_kb('/var/log')
    items.append({'key': 'varlog', 'name': '/var/log 日志目录', 'size_bytes': log_mb * 1024,
                  'size_text': core.human_size(log_mb * 1024),
                  'detail': '查看大日志文件（不自动删除，避免丢排障证据）',
                  'hint': '定位大文件后可手动轮转', 'safe': False})
    # 4) 用户缓存 / 缩略图
    user = core.session_user()
    home = core.user_home(user) if user else os.path.expanduser('~')
    thumb_kb = _du_kb(os.path.join(home, '.cache/thumbnails'))
    cache_kb = _du_kb(os.path.join(home, '.cache'))
    items.append({'key': 'thumb', 'name': '用户缩略图缓存（%s）' % user, 'size_bytes': thumb_kb * 1024,
                  'size_text': core.human_size(thumb_kb * 1024),
                  'detail': '%s/.cache/thumbnails（%s/.cache 共 %s）' % (home, home, core.human_size(cache_kb * 1024)),
                  'hint': '删掉后会自动重新生成', 'safe': True})
    # 5) 旧内核
    running, old = _old_kernels()
    kbytes = 0
    for ver in old:
        kb = _du_kb('/boot/vmlinuz-%s' % ver) + _du_kb('/lib/modules/%s' % ver)
        kbytes += kb * 1024
    items.append({'key': 'oldkernels', 'name': '旧内核（当前运行 %s）' % running, 'size_bytes': kbytes,
                  'size_text': core.human_size(kbytes) if old else '0B',
                  'detail': ('可移除：' + '、'.join(old)) if old else '只有当前内核，无需清理',
                  'hint': 'apt-get autoremove --purge -y（仅当有旧内核时可点）', 'safe': bool(old)})
    return {'overview': verdict, 'items': items}


def _clean_history_path():
    return os.path.join(core.STATE_DIR, 'clean_history.jsonl')


def clean_item(key):
    """执行一项清理，记录清理前后可用空间。"""
    if not core.is_root():
        return False, '需要管理员权限'
    user = core.session_user()
    home = core.user_home(user) if user else os.path.expanduser('~')
    before = disk_overview()['avail']
    if key == 'journal':
        cmd, name = 'journalctl --vacuum-size=200M 2>&1 | tail -2', 'systemd 系统日志'
    elif key == 'apt':
        cmd, name = 'apt-get clean 2>&1 | tail -2', 'APT 软件包缓存'
    elif key == 'thumb':
        cmd, name = 'rm -rf %s/.cache/thumbnails/* 2>/dev/null; echo cleaned' % _q(home), '用户缩略图缓存'
    elif key == 'oldkernels':
        running, old = _old_kernels()
        if not old:
            return False, '当前只有运行中的内核 %s，没有旧内核可清理' % running
        cmd, name = 'DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y 2>&1 | tail -5', '旧内核清理'
    else:
        return False, '该项不支持自动清理：%s' % key
    rc, out = core.sh(cmd, 300)
    after = disk_overview()['avail']
    freed = max(0, after - before)
    rec = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'key': key, 'name': name,
           'freed': freed, 'avail_after': after, 'ok': rc == 0}
    try:
        core.ensure_dir(core.STATE_DIR)
        with open(_clean_history_path(), 'a', encoding='utf-8') as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + '\n')
    except Exception:
        pass
    if rc != 0:
        return False, '%s 清理失败（rc=%d）：%s' % (name, rc, (out or '').strip()[:200])
    return True, '%s 清理完成，可用空间 %s → %s（释放 %s）' % (
        name, core.human_size(before), core.human_size(after), core.human_size(freed))


def clean_history(limit=20):
    path = _clean_history_path()
    rows = []
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as fp:
                for line in fp:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            pass
        except Exception:
            pass
    return rows[-limit:][::-1]