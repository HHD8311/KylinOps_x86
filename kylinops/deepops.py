# -*- coding: utf-8 -*-
"""v1.4 深度运维后端：共享联调诊断、体检增强、网络自检、USB 排障、dpkg 审计、
安全基线检查、故障报修包、APT 更新记录与回滚。全部基于银河麒麟系统自带命令与文件。"""

import glob
import grp
import os
import pwd
import re
import shutil
import time
import tarfile

from . import core, extras, maintenance, samba

LOCK_FILES = [
    '/var/lib/dpkg/lock',
    '/var/lib/dpkg/lock-frontend',
    '/var/cache/apt/archives/lock',
    '/var/lib/apt/lists/lock',
]


def _q(text):
    return samba._q(text)


def _perm(path):
    """返回 '属主:属组 权限' 文本，如 root:root 755。"""
    try:
        st = os.stat(path)
        try:
            u = pwd.getpwuid(st.st_uid).pw_name
        except KeyError:
            u = str(st.st_uid)
        try:
            g = grp.getgrgid(st.st_gid).gr_name
        except KeyError:
            g = str(st.st_gid)
        return '%s:%s %s' % (u, g, oct(st.st_mode & 0o7777)[-4:].replace('o', ''))
    except Exception:
        return '—'


# ================================================================ 1. 共享管家：Windows 侧联调向导
def share_diagnose():
    """一条命令看全：testparm / smbd+nmbd / 139+445 / 防火墙 / 目录权限 / Samba 账号 / 会话。

    返回 {'rows': [[项目, 状态, 说明]], 'problems': int, 'warns': int}
    状态取值：正常 / 关注 / 异常
    """
    rows = []
    warns = 0
    problems = 0

    def add(item, level, detail):
        nonlocal warns, problems
        rows.append([item, level, detail])
        if level == '异常':
            problems += 1
        elif level == '关注':
            warns += 1

    # 1) 服务
    smbd, smbd_en = samba.service_state('smbd')
    add('smbd 服务', '正常' if smbd == 'active' else '异常',
        '运行中（开机自启：%s）' % ('是' if smbd_en == 'enabled' else '否') if smbd == 'active'
        else '未运行 → 点「系统体检」可一键启动，或 systemctl start smbd')
    nmbd, nmbd_en = samba.service_state('nmbd')
    if nmbd == 'active':
        add('nmbd 服务', '正常', '运行中（局域网按计算机名浏览可用）')
    else:
        add('nmbd 服务', '关注', '未运行：Windows 资源管理器里「网络」可能看不到本机，但用 \\\\IP 地址仍可访问')
    # 2) 配置语法
    vok, vmsg = samba.validate_conf()
    add('Samba 配置语法（testparm）', '正常' if vok else '异常',
        '语法正确' if vok else ((vmsg or '').strip().splitlines() or ['校验失败'])[0][:160])
    # 3) 端口：放行 + 监听
    opened, fwraw = samba.smb_ports_open()
    lis445 = samba.port_listening(445)
    lis139 = samba.port_listening(139)
    if opened and lis445:
        add('SMB 端口 139/445', '正常', '防火墙已放行，445 正在监听%s' % ('，139 也在监听' if lis139 else ''))
    elif not opened:
        add('SMB 端口 139/445', '关注', '麒麟安全中心未放行 139/445（Windows 会报「找不到网络路径」）→ 系统体检里点「放行端口」')
    else:
        add('SMB 端口 139/445', '异常', '防火墙已放行但 445 未监听 → 先确认 smbd 是否运行')
    fw = samba.firewall_info() or {}
    mode = fw.get('mode', '')
    if mode == 'private':
        add('防火墙网络位置（KSC）', '正常', '专用网络：默认放行 SMB')
    elif mode == 'public':
        add('防火墙网络位置（KSC）', '关注', '公用网络：默认拦截局域网共享（含 22/ICMP）→ 在共享管家右上角点网络徽标切到「专用」或「公用+专用」')
    elif mode == 'all':
        add('防火墙网络位置（KSC）', '正常', '公用+专用（Mode=all）')
    elif mode == 'off':
        add('防火墙网络位置（KSC）', '关注', '防火墙已关闭（Mode=off）')
    else:
        add('防火墙网络位置（KSC）', '正常', fw.get('text', '—'))
    # 4) Samba 账号
    su = [u['name'] for u in samba.list_samba_users()]
    if not core.is_root() and not su:
        add('Samba 账号库（pdbedit）', '关注', '标准权限读不到账号库；以管理员权限运行可查看')
    elif su:
        add('Samba 账号库（pdbedit）', '正常', '已启用 %d 个：%s' % (len(su), '、'.join(su[:8])))
    else:
        add('Samba 账号库（pdbedit）', '关注', '还没有 Samba 账号：Windows 输用户名密码会一直弹「拒绝访问」→ 用户管理里给账号设置 Samba 密码')
    # 5) 逐个共享
    shares = samba.load_shares()
    real = [s for s in shares if not s.is_system and not s.printable]
    if not real:
        add('磁盘共享', '关注', '当前没有磁盘共享（勾选「系统共享」可看系统隐藏共享）')
    for s in real:
        if not s.path or not os.path.isdir(s.path):
            add('共享「%s」' % s.name, '异常', '本地路径不存在：%s（Windows 会报「找不到网络路径」）' % (s.path or '未设置'))
            continue
        st = os.stat(s.path)
        writable = bool(st.st_mode & 0o222)
        notes = []
        lvl = '正常'
        if not s.available:
            notes.append('available=no（共享已停用）')
            lvl = '关注'
        if not s.read_only and not writable:
            notes.append('读写共享但目录对组/其他人不可写 → Windows「能打开但不能新建」；系统体检点「修复权限」')
            lvl = '关注'
        if s.valid_users:
            names = [x.strip() for x in s.valid_users.replace(',', ' ').split() if x.strip()]
            missing = [n for n in names if not n.startswith('@') and n not in su] if su else []
            if missing:
                notes.append('valid users 里的 %s 不是 Samba 账号 → 会「拒绝访问」' % '、'.join(missing))
                lvl = '异常'
        elif s.guest_ok:
            notes.append('免密访客（guest ok=yes）')
        add('共享「%s」%s' % (s.name, s.read_only and '只读' or '读写'),
            lvl, '%s ｜ %s%s' % (s.path, _perm(s.path), (' ｜ ' + '；'.join(notes)) if notes else ' ｜ 权限正常'))
    # 6) 会话
    try:
        ses = samba.sessions()
        if not core.is_root() and not ses:
            add('当前客户端连接', '正常', '标准权限下 smbstatus 不可用')
        else:
            add('当前客户端连接', '正常', '无客户端连接' if not ses else '%d 个客户端在线' % len(ses))
    except Exception:
        pass
    return {'rows': rows, 'problems': problems, 'warns': warns}


def share_report(diag=None):
    """把联调诊断结果整理成可发给对方 IT 的一页 Markdown 报告。"""
    if diag is None:
        diag = share_diagnose()
    lines = ['# 共享管家 · Windows 访问联调报告', '',
             '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
             '- 主机名：%s' % core.sh('hostname 2>/dev/null')[1].strip(),
             '- 本机地址：%s' % (samba_shares_hint()),
             '- 结论：异常 %d 项，关注 %d 项' % (diag.get('problems', 0), diag.get('warns', 0)),
             '', '| 检查项 | 状态 | 说明 |', '| --- | --- | --- |']
    for r in diag['rows']:
        lines.append('| %s |' % ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ') for x in r))
    lines += ['', '## 共享清单', '', '| 共享名 | 本地路径 | 权限 | 说明 |', '| --- | --- | --- | --- |']
    try:
        for s in samba.load_shares():
            if s.is_system or s.printable:
                continue
            lines.append('| %s | %s | %s | %s |' % (s.name, s.path, s.perm_text, (s.comment or '').replace('|', '/')))
    except Exception:
        pass
    lines += ['', '## Windows 侧常见报错对症', '',
              '| Windows 报错 / 现象 | 多半原因 | 处理 |',
              '| --- | --- | --- |',
              '| 拒绝访问（0x80070005） | 没有 Samba 账号 / 密码错 / valid users 不含该账号 | 给账号设置 Samba 密码；把用户加进 valid users；核对该共享是否只读 |',
              '| 拒绝访问，能看不能写 | 目录缺少组写权限（读写共享要求 2775 且属组 users） | 点「系统体检 → 修复权限」，或 `chgrp users 目录 && chmod 2775 目录` |',
              '| 找不到网络路径（0x80070035） | 139/445 被麒麟安全中心拦截、smbd 未运行、或网络位置是「公用」 | 系统体检 → 放行端口；确认 smbd 运行；右上角网络徽标切「专用」 |',
              '| 能在「网络」里看到主机名但打不开 | nmbd 未运行（名字浏览）或 SMB 协议版本 | 试试 `\\\\IP\\共享名`；确认 smbd 运行即可 |',
              '| 反复提示输入密码 / 凭据冲突 | Windows 记住了旧密码 | 在 Windows 命令行执行 `net use * /delete` 后重试 |',
              '| 能进目录但看不到文件 | 共享目录里没有该用户可读文件，或共享为隐藏共享（名字以 $ 结尾） | 检查目录内容与权限；隐藏共享只能通过 `\\\\IP\\共享名$` 访问 |',
              '', '> 由麒麟运管 v%s 生成；本报告只读取状态，不会改动任何配置。' % getattr(core, 'APP_VERSION', '')]
    return '\n'.join(lines)


def samba_shares_hint():
    rc, out = core.sh("ip -4 -br a show scope global 2>/dev/null | awk '{print $3}' | cut -d/ -f1 | tr '\\n' ' '")
    return out.strip() or '—'


def export_share_report():
    """生成并存档联调报告到 STATE_DIR/reports/，返回 (ok, path, text)。"""
    diag = share_diagnose()
    text = share_report(diag)
    d = os.path.join(core.STATE_DIR, 'reports')
    core.ensure_dir(d)
    path = os.path.join(d, 'share-guide-%s.md' % time.strftime('%Y%m%d-%H%M%S'))
    try:
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write(text)
        core.audit('共享联调向导', '生成报告 %s（异常 %d，关注 %d）' % (os.path.basename(path), diag['problems'], diag['warns']),
                   diag['problems'] == 0, os.path.basename(path))
        return True, path, text
    except Exception as exc:  # noqa
        return False, '', text + '\n\n（报告存档失败：%s）' % exc


# ================================================================ 2. 一键体检 2.0（登录环境 / 体验指标 / 激活状态）
def _df_root():
    rc, out = core.sh("df -P / 2>/dev/null | tail -1")
    parts = out.split()
    try:
        return int(parts[4].rstrip('%')), parts[2], parts[1]
    except Exception:
        return 0, '', ''


# ---------------------------------------------------------------- 根目录空间分析
def _fmt_kb(kb):
    try:
        kb = float(kb)
    except Exception:
        return '—'
    if kb >= 1024 ** 3:
        return '%.1f TB' % (kb / 1024 ** 3)
    if kb >= 1024 ** 2:
        return '%.1f GB' % (kb / 1024 ** 2)
    if kb >= 1024:
        return '%.0f MB' % (kb / 1024.0)
    return '%d KB' % int(kb)


def _df_space(path='/'):
    """解析 df -PT -k 单行，返回 {fs,type,total_kb,used_kb,avail_kb,pct,mount}。"""
    try:
        rc, out = core.sh('df -PT -k %s 2>/dev/null' % _q(path))
        lines = [l for l in out.strip().splitlines() if l.strip()]
        if not lines:
            return None
        parts = lines[-1].split()
        if len(parts) >= 7:
            fs, fstype = parts[0], parts[1]
            total, used, avail = int(parts[2]), int(parts[3]), int(parts[4])
            pct = int(parts[5].rstrip('%'))
            mnt = parts[6]
        elif len(parts) >= 6:
            fs, fstype = parts[0], ''
            total, used, avail = int(parts[1]), int(parts[2]), int(parts[3])
            pct = int(parts[4].rstrip('%'))
            mnt = parts[5]
        else:
            return None
        return {'fs': fs, 'type': fstype, 'total_kb': total, 'used_kb': used,
                'avail_kb': avail, 'pct': pct, 'mount': mnt}
    except Exception:
        return None


def _df_inode(path='/'):
    """解析 df -P -i 单行，返回 {total,used,avail,pct,mount}。"""
    try:
        rc, out = core.sh('df -P -i %s 2>/dev/null' % _q(path))
        lines = [l for l in out.strip().splitlines() if l.strip()]
        if not lines:
            return None
        parts = lines[-1].split()
        if len(parts) < 6:
            return None
        return {'fs': parts[0], 'total': int(parts[1]), 'used': int(parts[2]),
                'avail': int(parts[3]), 'pct': int(parts[4].rstrip('%')), 'mount': parts[5]}
    except Exception:
        return None


def _du_kb(path, timeout=30):
    try:
        rc, out = core.sh('du -skx %s 2>/dev/null' % _q(path), timeout=timeout)
        parts = out.strip().split(None, 1)
        return int(parts[0]) if parts else 0
    except Exception:
        return 0


def _journal_kb():
    """读取 systemd journal 实际占用（KB）。"""
    try:
        rc, out = core.sh('journalctl --disk-usage 2>/dev/null')
        m = re.search(r'([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?)i?B', out)
        if m:
            val = float(m.group(1))
            unit = m.group(2)
            mult = {'': 1.0 / 1024.0, 'K': 1.0, 'M': 1024.0, 'G': 1024.0 ** 2, 'T': 1024.0 ** 3}.get(unit, 1.0)
            return int(val * mult)
    except Exception:
        pass
    return _du_kb('/var/log/journal', timeout=10)


def _top_dirs(timeout=45):
    """扫描根分区顶层目录占用（du -x -k --max-depth=1 /），返回按大小倒序列表。"""
    rc, out = core.sh('du -x -k --max-depth=1 / 2>/dev/null', timeout=timeout)
    rows = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        try:
            kb = int(parts[0])
        except Exception:
            continue
        path = parts[1].strip()
        if not path or path == '/':
            continue
        rows.append({'path': path, 'kb': kb})
    rows.sort(key=lambda x: -x['kb'])
    return rows[:12]


def root_analysis(full=False):
    """根目录空间分析：根分区/inode/boot 使用率 + 重点增长目录 + 可回收空间。

    full=False 时只做快速分析（df + 少量 du），适合一键体检自动调用；
    full=True 时额外执行 du --max-depth=1 / 列出顶层目录占用，供「根目录分析」按钮查看。
    返回 dict；不修改任何文件。
    """
    root = _df_space('/')
    inode = _df_inode('/')
    if not root:
        return {'ok': False, 'level': 'warn', 'full': full, 'root': {}, 'inode': {},
                'boot': None, 'dirs': [], 'hotspots': [], 'reclaim_kb': 0,
                'risks': ['无法读取根分区信息（df 执行失败）'],
                'summary': '根目录空间分析失败：读不到根分区信息',
                'health_detail': '读不到根分区信息（df 失败）',
                'dirs_detail': '未采集',
                'text': '# 根目录空间分析\n\n无法读取根分区信息（df 执行失败）。'}
    user = core.session_user()
    home = core.user_home(user) if user else ''
    thumbs = os.path.join(home, '.cache', 'thumbnails') if home else ''
    journal_kb = _journal_kb()
    apt_kb = _du_kb('/var/cache/apt', timeout=15)
    varlog_kb = _du_kb('/var/log', timeout=15)
    tmp_kb = _du_kb('/tmp', timeout=15)
    thumbs_kb = _du_kb(thumbs, timeout=10) if thumbs and os.path.isdir(thumbs) else 0
    reclaim_kb = journal_kb + apt_kb + thumbs_kb

    hotspots = [
        {'key': 'journal', 'label': 'systemd 日志（journal）', 'path': '/var/log/journal', 'kb': journal_kb,
         'hint': '目录管家 → 系统盘瘦身向导（journalctl --vacuum-size=200M）'},
        {'key': 'apt', 'label': 'APT 软件包缓存', 'path': '/var/cache/apt', 'kb': apt_kb,
         'hint': '目录管家 → 清理日志 / APT / 缩略图（apt-get clean）'},
        {'key': 'varlog', 'label': '/var/log 日志目录', 'path': '/var/log', 'kb': varlog_kb,
         'hint': '只提示不自动删：先在日志哨兵确认无异常，再手工清理旧日志'},
        {'key': 'tmp', 'label': '/tmp 临时目录', 'path': '/tmp', 'kb': tmp_kb,
         'hint': '重启后仍存在的大文件多为程序临时文件，确认无程序使用后可清理'},
        {'key': 'thumbs', 'label': '用户缩略图缓存', 'path': thumbs or '~/.cache/thumbnails', 'kb': thumbs_kb,
         'hint': '目录管家 → 清理日志 / APT / 缩略图'},
    ]

    # /boot 单独分区时也纳入检查（/boot 满会导致无法更新内核/initramfs，进而无法开机）
    boot = None
    for mp in ('/boot', '/boot/efi'):
        b = _df_space(mp)
        if b and b.get('mount') == mp:
            bi = _df_inode(mp) or {}
            b['inode_pct'] = bi.get('pct', 0)
            if mp == '/boot':
                boot = b
            hotspots.append({'key': 'boot', 'label': '启动分区 %s' % mp, 'path': mp,
                             'kb': b['used_kb'], 'hint': '清理旧内核，勿直接删除 /boot 文件'})

    risks = []
    suggestions = []
    level = 'ok'

    def _raise(lvl):
        nonlocal level
        order = {'ok': 0, 'warn': 1, 'err': 2}
        if order[lvl] > order[level]:
            level = lvl

    if root['pct'] >= 90:
        _raise('err')
        risks.append('根分区已用 %d%%，随时可能因磁盘写满导致无法登录/无法开机' % root['pct'])
        suggestions.append('立即到「目录管家 → 系统盘瘦身向导」清理；把大目录用「迁移目录」搬到其它磁盘')
    elif root['pct'] >= 80:
        _raise('warn')
        risks.append('根分区已用 %d%%，建议尽快清理，避免继续增长后无法开机' % root['pct'])
        suggestions.append('到「目录管家 → 系统盘瘦身向导」清理 journal / APT 缓存 / 缩略图')
    if inode and inode.get('pct', 0) >= 90:
        _raise('err')
        risks.append('根分区 inode 已用 %d%%（小文件过多），同样会导致无法写入和无法开机' % inode['pct'])
        suggestions.append('查找并清理大量小文件（重点看 ~/.cache、/var/spool、/var/tmp、邮件与缩略图）')
    elif inode and inode.get('pct', 0) >= 80:
        _raise('warn')
        risks.append('根分区 inode 已用 %d%%，小文件偏多' % inode['pct'])
        suggestions.append('检查 ~/.cache、/var/spool、/var/tmp 下的小文件数量')
    if boot:
        if boot['pct'] >= 90:
            _raise('err')
            risks.append('/boot 启动分区已用 %d%%，可能导致内核/initramfs 无法更新，重启后无法开机' % boot['pct'])
            suggestions.append('到「目录管家 → 清理旧内核」释放 /boot 空间')
        elif boot['pct'] >= 80:
            _raise('warn')
            risks.append('/boot 启动分区已用 %d%%，建议清理旧内核' % boot['pct'])
            suggestions.append('到「目录管家 → 清理旧内核」释放 /boot 空间')
        if boot.get('inode_pct', 0) >= 90:
            _raise('warn')
            risks.append('/boot inode 已用 %d%%' % boot['inode_pct'])
    if varlog_kb >= 2 * 1024 * 1024:
        _raise('warn')
        risks.append('/var/log 已达 %s，日志增长过快' % _fmt_kb(varlog_kb))
        suggestions.append('用「日志哨兵」确认日志正常后，到「目录管家」清理 journal')
    if tmp_kb >= 2 * 1024 * 1024:
        _raise('warn')
        risks.append('/tmp 已达 %s，确认无程序占用后清理' % _fmt_kb(tmp_kb))
    if apt_kb >= 1024 * 1024:
        _raise('warn')
        risks.append('APT 缓存已达 %s，可在目录管家清理' % _fmt_kb(apt_kb))
    if root['avail_kb'] < 1024 * 1024 and level == 'ok':
        _raise('warn')
        risks.append('根分区可用空间不足 1 GB（%s）' % _fmt_kb(root['avail_kb']))
    if reclaim_kb >= 100 * 1024:
        suggestions.append('可快速回收约 %s（journal %s + APT 缓存 %s + 缩略图 %s）：目录管家 → 系统盘瘦身向导'
                           % (_fmt_kb(reclaim_kb), _fmt_kb(journal_kb), _fmt_kb(apt_kb), _fmt_kb(thumbs_kb)))
    if not risks:
        suggestions.append('根分区余量充足；仍建议定期体检，重点关注 /var/log、/tmp、~/.cache 的增长')

    dirs = _top_dirs() if full else []
    dirs_detail = ('、'.join('%s %s' % (d['path'], _fmt_kb(d['kb'])) for d in dirs[:6])
                   if dirs else '点「根目录分析」查看完整顶层目录占用')

    health_detail = '根分区 / 已用 %d%%（%s / %s，可用 %s）｜inode %d%%' % (
        root['pct'], _fmt_kb(root['used_kb']), _fmt_kb(root['total_kb']), _fmt_kb(root['avail_kb']),
        inode['pct'] if inode else 0)
    if boot:
        health_detail += '｜/boot %d%%（可用 %s）' % (boot['pct'], _fmt_kb(boot['avail_kb']))
    if risks:
        health_detail += '。' + '；'.join(risks) + ' → 到「目录管家 → 系统盘瘦身向导」清理'
    else:
        health_detail += '，余量充足'

    dirs_detail = '/var/log %s、APT 缓存 %s、/tmp %s、缩略图 %s；journal 占用 %s；可快速回收约 %s；%s' % (
        _fmt_kb(varlog_kb), _fmt_kb(apt_kb), _fmt_kb(tmp_kb), _fmt_kb(thumbs_kb),
        _fmt_kb(journal_kb), _fmt_kb(reclaim_kb), dirs_detail)
    dirs_level = level if risks else ('warn' if (varlog_kb >= 2 * 1024 * 1024 or tmp_kb >= 2 * 1024 * 1024
                                                  or apt_kb >= 1024 * 1024) else 'ok')

    summary = '根分区 / 已用 %d%%（%s / %s，可用 %s），inode %d%%%s%s' % (
        root['pct'], _fmt_kb(root['used_kb']), _fmt_kb(root['total_kb']), _fmt_kb(root['avail_kb']),
        inode['pct'] if inode else 0,
        '，/boot %d%%' % boot['pct'] if boot else '',
        '；' + '；'.join(risks) if risks else '，空间安全')

    lines = ['# 根目录空间分析', '',
             '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
             '- 主机：%s' % (core.sh('hostname 2>/dev/null')[1].strip() or '—'),
             '- 结论：%s' % {'ok': '正常', 'warn': '关注', 'err': '异常'}[level],
             '',
             '## 根分区 /',
             '- 文件系统：%s（%s）' % (root['fs'], root['type'] or '未知'),
             '- 空间：%s / %s 已用（%d%%），可用 %s' % (
                 _fmt_kb(root['used_kb']), _fmt_kb(root['total_kb']), root['pct'], _fmt_kb(root['avail_kb'])),
             '- inode：%s / %s 已用（%d%%），可用 %s' % (
                 '{:,}'.format(inode['used']) if inode else '—',
                 '{:,}'.format(inode['total']) if inode else '—',
                 inode['pct'] if inode else 0,
                 '{:,}'.format(inode['avail']) if inode else '—')]
    if boot:
        lines.append('- 启动分区 /boot：%s / %s 已用（%d%%），可用 %s' % (
            _fmt_kb(boot['used_kb']), _fmt_kb(boot['total_kb']), boot['pct'], _fmt_kb(boot['avail_kb'])))
    else:
        lines.append('- 启动分区 /boot：与根分区同盘或未单独分区')
    lines += ['', '## 顶层目录占用（Top %d）' % max(len(dirs), 1) if full else '## 顶层目录占用',
              ('- 本次为快速分析，未扫描全部顶层目录；点「根目录分析」可查看完整占用。' if not full else '')]
    if full and dirs:
        total_used = root['used_kb'] or 1
        for d in dirs:
            lines.append('- %-16s %10s  （约占根分区已用 %d%%）' % (
                d['path'], _fmt_kb(d['kb']), int(100 * d['kb'] / total_used)))
    lines += ['', '## 重点增长目录与可回收空间']
    for h in hotspots:
        if h['key'] in ('boot',):
            continue
        lines.append('- %s（%s）：%s ｜ %s' % (h['label'], h['path'], _fmt_kb(h['kb']), h['hint']))
    lines += ['', '可快速回收合计：约 %s（journal %s + APT 缓存 %s + 缩略图 %s）' % (
        _fmt_kb(reclaim_kb), _fmt_kb(journal_kb), _fmt_kb(apt_kb), _fmt_kb(thumbs_kb))]
    lines += ['', '## 风险与建议']
    if risks:
        lines += ['- [风险] %s' % r for r in risks]
    lines += ['- %s' % s for s in suggestions]
    lines += ['', '> 本页仅为只读分析，不会删除任何文件。清理请到「目录管家 → 系统盘瘦身向导」，并注意不要把系统盘塞满后再重启。']
    text = '\n'.join(lines)

    return {'ok': True, 'level': level, 'full': full, 'root': root, 'inode': inode or {},
            'boot': boot, 'dirs': dirs, 'hotspots': hotspots, 'reclaim_kb': reclaim_kb,
            'journal_kb': journal_kb, 'apt_kb': apt_kb, 'varlog_kb': varlog_kb,
            'tmp_kb': tmp_kb, 'thumbs_kb': thumbs_kb, 'risks': risks, 'suggestions': suggestions,
            'summary': summary, 'health_detail': health_detail, 'dirs_detail': dirs_detail,
            'dirs_level': dirs_level, 'text': text}


def _mutter_cpu():
    rc, out = core.sh("ps -eo pcpu,comm 2>/dev/null | awk '$2 ~ /^mutter/ {s+=$1} END {print s+0}'")
    try:
        return float(out.strip() or 0)
    except Exception:
        return 0.0


def _swap_text():
    rc, out = core.sh("free -m 2>/dev/null | awk '/Swap:/{print $3\" \"$2}'")
    try:
        used, total = [int(x) for x in out.split()[:2]]
        return used, total
    except Exception:
        return 0, 0


def _login_env_problems():
    """检查登录用户 ~/.config、~/.Xauthority、~/.ICEauthority 的属主与权限，返回问题列表。"""
    out = []
    user = core.session_user()
    if not user:
        return out
    try:
        uid = pwd.getpwnam(user).pw_uid
    except KeyError:
        return out
    home = core.user_home(user) or ('/home/%s' % user)
    cfg = os.path.join(home, '.config')
    if not os.path.isdir(cfg):
        out.append({'path': cfg, 'issue': '目录不存在'})
    else:
        st = os.stat(cfg)
        if st.st_uid != uid:
            out.append({'path': cfg, 'issue': '属主是 %s（应为 %s）' % (_perm(cfg).split(':')[0], user)})
        elif (st.st_mode & 0o002) != 0:
            out.append({'path': cfg, 'issue': '权限过宽（其他人可写）：%s' % _perm(cfg)})
    for name in ('.Xauthority', '.ICEauthority'):
        p = os.path.join(home, name)
        if not os.path.exists(p):
            continue
        st = os.stat(p)
        bad = []
        if st.st_uid != uid:
            bad.append('属主 %s' % _perm(p).split(':')[0])
        if (st.st_mode & 0o077) != 0:
            bad.append('权限 %s（应为 600）' % _perm(p).split()[-1])
        if bad:
            out.append({'path': p, 'issue': '，'.join(bad)})
    return out


def _face_problem():
    user = core.session_user()
    if not user:
        return ''
    p = os.path.join(core.user_home(user) or '', '.face')
    if os.path.exists(p):
        try:
            if os.path.getsize(p) == 0:
                return '头像文件 ~/.face 是空文件（0 字节），登录界面可能异常，可点「修复 ~/.face」改名备份'
            with open(p, 'rb') as fp:
                fp.read(16)
        except Exception as exc:  # noqa
            return '头像文件 ~/.face 无法读取（%s），可点「修复 ~/.face」改名备份' % exc
    return ''


def health_extra():
    """体检 2.0 追加项。返回 [{key,title,level,detail}]，level in ok / warn / err。"""
    items = []
    # 1) 根分区空间 + inode + /boot + 增长点（防止根目录爆满无法开机）
    ra = root_analysis(full=False)
    items.append({'key': 'rootpct', 'title': '根分区空间 / inode / 启动分区（>80% 关注 / >90% 异常）',
                  'level': ra.get('level', 'warn'), 'detail': ra.get('health_detail', '')})
    items.append({'key': 'rootdirs', 'title': '根目录增长点与可回收空间（/var/log、/tmp、APT 缓存等）',
                  'level': ra.get('dirs_level', 'ok'), 'detail': ra.get('dirs_detail', '')})
    # 2) 登录环境权限
    probs = _login_env_problems()
    if probs:
        items.append({'key': 'loginperm', 'title': '登录环境（~/.config、~/.Xauthority、~/.ICEauthority）', 'level': 'warn',
                      'detail': '；'.join('%s：%s' % (os.path.basename(p['path']), p['issue']) for p in probs)
                      + ' → 可点「修复登录环境」；这类问题会导致「输密码后闪回登录界面」'})
    else:
        items.append({'key': 'loginperm', 'title': '登录环境（~/.config、~/.Xauthority、~/.ICEauthority）', 'level': 'ok',
                      'detail': '属主与权限正常'})
    # 3) ~/.face
    fp = _face_problem()
    items.append({'key': 'face', 'title': '登录头像 ~/.face', 'level': 'warn' if fp else 'ok',
                  'detail': fp if fp else '正常（不存在或可读）'})
    # 4) 当前账号是否被锁定
    user = core.session_user()
    if user:
        rc, out = core.sh('LC_ALL=C passwd -S %s 2>/dev/null' % _q(user))
        parts = out.split()
        if len(parts) >= 2:
            st = parts[1]
            if st in ('L', 'LK'):
                items.append({'key': 'acct', 'title': '当前账号锁定状态（passwd -S %s）' % user, 'level': 'err',
                              'detail': '已锁定（%s）：将无法登录。忘记密码可进 recovery 用 passwd 重置：开机 GRUB 选第二项进入恢复模式 → passwd %s' % (out.strip(), user)})
            else:
                items.append({'key': 'acct', 'title': '当前账号锁定状态（passwd -S %s）' % user, 'level': 'ok',
                              'detail': '%s（%s）' % (out.strip(), '密码已设置' if st == 'P' else '未设密码')})
    # 5) 交换分区
    su, st = _swap_text()
    if st > 0:
        spct = int(100 * su / st)
        items.append({'key': 'swap', 'title': '交换分区（Swap）使用率', 'level': 'warn' if spct >= 50 else 'ok',
                      'detail': '%d MB / %d MB（%d%%）%s' % (su, st, spct, '，内存吃紧：关闭多余应用或加内存' if spct >= 50 else '')})
    else:
        items.append({'key': 'swap', 'title': '交换分区（Swap）', 'level': 'ok', 'detail': '未启用 Swap（桌面可用，内存需充足）'})
    # 6) mutter CPU
    cpu = _mutter_cpu()
    if cpu > 50:
        items.append({'key': 'mutter', 'title': '桌面合成器 mutter CPU 占用', 'level': 'warn',
                      'detail': '%.0f%%（偏高，桌面会卡顿）：到「设置 → 显示 → 高级 → 兼容模式」关闭合成特效，或更换为开源显卡驱动' % cpu})
    else:
        items.append({'key': 'mutter', 'title': '桌面合成器 mutter CPU 占用', 'level': 'ok',
                      'detail': '%.0f%%%s' % (cpu, '' if cpu > 0 else '（未检测到 mutter 进程）')})
    # 7) 启动耗时 Top5
    rc, out = core.sh("systemd-analyze blame 2>/dev/null | head -5")
    blame = '；'.join(l.strip() for l in out.splitlines()[:5] if l.strip())
    items.append({'key': 'blame', 'title': '启动耗时 Top5 服务', 'level': 'ok', 'detail': blame or '无数据'})
    # 8) 文件管理器崩溃次数
    rc, out = core.sh("journalctl -b --no-pager 2>/dev/null | grep -icE 'peony.*(segfault|core dumped|崩溃)'")
    try:
        cnt = int(out.strip() or 0)
    except Exception:
        cnt = 0
    items.append({'key': 'peony', 'title': '本次启动文件管理器（peony）崩溃次数', 'level': 'warn' if cnt > 0 else 'ok',
                  'detail': ('%d 次：可在日志哨兵查看；频繁崩溃先更新系统或重启 peony-qt-desktop' % cnt) if cnt > 0 else '0 次'})
    # 9) 系统激活状态
    act = activation_status()
    if act['installed']:
        items.append({'key': 'activation', 'title': '系统激活组件（kylin-activation）', 'level': 'ok' if act['ok'] else 'warn',
                      'detail': act['detail']})
    else:
        items.append({'key': 'activation', 'title': '系统激活组件（kylin-activation）', 'level': 'ok', 'detail': act['detail']})
    return items


def fix_health(key):
    """修复体检 2.0 里可一键处理的项：login（属主/权限）、face（改名备份）。"""
    if key == 'login':
        user = core.session_user()
        if not user or user == 'root':
            return False, '没有检测到普通登录用户'
        try:
            uid = pwd.getpwnam(user).pw_uid
            gid = pwd.getpwnam(user).pw_gid
        except KeyError:
            return False, '用户不存在：%s' % user
        home = core.user_home(user) or ('/home/%s' % user)
        msgs = []
        cfg = os.path.join(home, '.config')
        if os.path.isdir(cfg):
            core.sh('chown -R %d:%d %s && chmod go-w %s' % (uid, gid, _q(cfg), _q(cfg)), 60)
            msgs.append('已把 ~/.config 属主改回 %s 并去掉组/其他写权限' % user)
        for name in ('.Xauthority', '.ICEauthority'):
            p = os.path.join(home, name)
            if os.path.exists(p):
                core.sh('chown %d:%d %s && chmod 600 %s' % (uid, gid, _q(p), _q(p)))
                msgs.append('已修正 %s 属主/权限为 600' % name)
        if not msgs:
            return True, '登录环境无需修复'
        core.audit('修复登录环境权限', '；'.join(msgs), True, user)
        return True, '；'.join(msgs) + '。如仍闪回，请注销重新登录或重启'
    if key == 'face':
        user = core.session_user()
        if not user:
            return False, '没有检测到登录用户'
        home = core.user_home(user) or ('/home/%s' % user)
        p = os.path.join(home, '.face')
        if not os.path.exists(p):
            return True, '~/.face 不存在，无需处理'
        bak = '%s.kylinops.bak-%s' % (p, time.strftime('%Y%m%d-%H%M%S'))
        try:
            shutil.move(p, bak)
            core.audit('备份损坏的 ~/.face', bak, True, user)
            return True, '已把 ~/.face 改名备份为 %s（未删除，可随时改回）；重新登录后系统会重建默认头像' % os.path.basename(bak)
        except Exception as exc:  # noqa
            return False, '改名失败：%s' % exc
    return False, '该项无需自动修复'


def activation_status():
    """检测 kylin-activation 版本（微信提示「系统未激活」多与它版本异常有关，基线 1.3.11-23）。"""
    baseline = '1.3.11-23'
    rc, out = core.sh("dpkg-query -W -f='${Status}\\t${Version}' kylin-activation 2>/dev/null")
    line = (out or '').strip()
    if rc != 0 or not line or '\t' not in line:
        return {'installed': False, 'version': '', 'ok': True,
                'detail': '未检测到 kylin-activation 包（可能不是麒麟激活组件管理的镜像，或包名不同）'}
    status, ver = line.split('\t', 1)
    if 'installed' not in status:
        return {'installed': False, 'version': ver, 'ok': True, 'detail': 'kylin-activation 未安装'}
    ok = ver.strip() == baseline or ver.startswith(baseline)
    if ok:
        detail = 'kylin-activation %s（已知正常基线 %s）' % (ver.strip(), baseline)
    else:
        detail = ('kylin-activation %s（已知正常基线为 %s）：若微信提示「系统未激活」或激活异常，'
                  '可降级到 %s 后重启再试' % (ver.strip(), baseline, baseline))
    return {'installed': True, 'version': ver.strip(), 'ok': ok, 'detail': detail}


# ================================================================ 3. 网络管家：网络自检
def network_diagnose():
    """返回 [[检查项, 当前值/状态, 建议]]。"""
    rows = []
    # 活动连接
    rc, out = core.sh('nmcli -t -f NAME,DEVICE,TYPE connection show --active 2>/dev/null')
    act = [l for l in out.splitlines() if l.strip()]
    rows.append(['活动连接', '；'.join(act) if act else '无活动连接', '每块网卡应有且只有一个活动连接'])
    # DNS
    rc, out = core.sh("resolvectl status 2>/dev/null | grep -E 'DNS Servers|Current DNS' | head -4")
    dns = '；'.join(x.strip() for x in out.splitlines() if x.strip())
    rows.append(['当前 DNS 服务器', dns or '未读到（可能未用 systemd-resolved）', '点「设置 DNS」可修改；改完自动刷新缓存'])
    # /etc/resolv.conf
    real = os.path.realpath('/etc/resolv.conf')
    txt = core.read_file('/etc/resolv.conf')
    ns = [l.split()[1] for l in txt.splitlines() if l.strip().startswith('nameserver') and len(l.split()) >= 2]
    is_link = os.path.islink('/etc/resolv.conf')
    if is_link:
        rows.append(['/etc/resolv.conf', '符号链接 → %s' % real, '正常（由系统统一管理）'])
    else:
        rows.append(['/etc/resolv.conf', '普通文件，nameserver：%s' % ('、'.join(ns) or '无'),
                     '可能被静态写死：NetworkManager 里改 DNS 可能不生效；可改回由 NetworkManager/resolved 托管'])
    # 同一网卡多个 profile（静态 IP 不生效的常见原因）
    rc, out = core.sh('nmcli -t -f connection.id,connection.interface-name,connection.autoconnect connection show 2>/dev/null')
    by_iface = {}
    for line in out.splitlines():
        parts = line.split(':')
        if len(parts) < 3:
            continue
        nm, iface, auto = parts[0], parts[1], parts[2]
        if not iface or iface == '--':
            continue
        by_iface.setdefault(iface, []).append('%s%s' % (nm, '' if auto == 'yes' else '（手动）'))
    if by_iface:
        for iface, names in by_iface.items():
            if len(names) > 1:
                rows.append(['网卡 %s 的连接配置' % iface, '%d 个：%s' % (len(names), '、'.join(names)),
                             '多个 profile 抢同一网卡会让「静态 IP 不生效」：只保留一个自动连接，其余改手动或删除'])
            else:
                rows.append(['网卡 %s 的连接配置' % iface, '%d 个：%s' % (len(names), names[0]), '正常'])
    else:
        rows.append(['网卡连接配置', '未读到（nmcli 不可用或无连接）', '—'])
    # MAC 漂移
    rc, out = core.sh("ip -4 -br a show scope global 2>/dev/null | awk '{print $1}' | head -1")
    iface = out.strip()
    if iface and os.path.exists('/sys/class/net/%s/address' % iface):
        cur_mac = core.read_file('/sys/class/net/%s/address' % iface).strip().lower()
        rc2, out2 = core.sh('nmcli -t -f NAME,DEVICE connection show --active 2>/dev/null | head -1')
        p = out2.strip().split(':')
        cname = p[0] if p else ''
        cfg_mac = ''
        if cname:
            rc3, out3 = core.sh('nmcli -t -f 802-3-ethernet.mac-address,802-11-wireless.mac-address connection show %s 2>/dev/null' % _q(cname))
            for line in out3.splitlines():
                val = line.split(':')[-1].strip().lower()
                if line.split(':')[-1].strip() not in ('', '--') and ':' in val:
                    cfg_mac = val
        if cfg_mac and cfg_mac != cur_mac:
            rows.append(['网卡 %s 的 MAC 地址' % iface, '当前 %s ／ 连接 %s 配置为 %s' % (cur_mac, cname, cfg_mac),
                         '配置的 MAC 与实际不一致（换网卡/改名后常见）：静态 IP 可能绑错；建议把连接的 MAC 改为当前值或留空并重新绑定'])
        else:
            rows.append(['网卡 %s 的 MAC 地址' % iface, cur_mac or '—', '正常（与连接配置一致或未绑定固定 MAC）'])
    # 网关可达
    rc, out = core.sh("ip route show default 2>/dev/null | awk '{print $3; exit}'")
    gw = out.strip()
    if gw:
        rc, _ = core.sh('ping -c 1 -W 1 %s >/dev/null 2>&1' % _q(gw), 5)
        rows.append(['默认网关 %s' % gw, '可达' if rc == 0 else 'ping 不通', '正常' if rc == 0 else '网线/Wi-Fi 未连上，或网关地址不对（也可能网关禁 ping）'])
    else:
        rows.append(['默认网关', '未配置', '无法访问外部网络'])
    # DNS 解析
    rc, out = core.sh('timeout 5 getent hosts www.kylinos.cn 2>/dev/null | head -1', 8)
    if out.strip():
        rows.append(['域名解析测试（www.kylinos.cn）', out.strip(), '正常'])
    else:
        rows.append(['域名解析测试（www.kylinos.cn）', '解析失败', '可能无外网，或 DNS 不可用 → 先确认网关可达，再点「DNS 刷新缓存」或换 DNS'])
    return rows


def flush_dns():
    if core.has('resolvectl'):
        rc, out = core.sh('resolvectl flush-caches 2>&1', 15)
        if rc == 0:
            core.audit('刷新 DNS 缓存', 'resolvectl flush-caches')
            return True, '已刷新 DNS 缓存（resolvectl flush-caches）'
    rc, out = core.sh('systemctl restart systemd-resolved 2>&1 || true', 20)
    core.audit('刷新 DNS 缓存', '重启 systemd-resolved', rc == 0)
    return rc == 0, '已尝试重启 systemd-resolved：%s' % ((out or '').strip()[:100] or '完成')


# ================================================================ 4. USB 值守：插入无反应诊断
def usb_diagnose():
    rows = []
    # udisks2
    rc, out = core.sh('systemctl is-active udisks2 2>/dev/null')
    st = out.strip()
    rows.append(['udisks2 服务', '正常' if st == 'active' else '关注',
                 '运行中' if st == 'active' else '未运行：桌面不会自动挂载 U 盘 → sudo systemctl enable --now udisks2'])
    # /media 残留
    user = core.session_user() or 'root'
    mdir = '/media/%s' % user
    leftovers = []
    if os.path.isdir(mdir):
        try:
            leftovers = sorted(os.listdir(mdir))
        except Exception:
            leftovers = []
    if leftovers:
        rows.append(['%s 下的残留目录' % mdir, '关注',
                     '存在：%s → 上次未正常卸载会阻止自动挂载；确认没在用后 rmdir 清掉' % '、'.join(leftovers[:5])])
    else:
        rows.append(['%s 下的残留目录' % mdir, '正常', '无残留'])
    # 文件系统驱动
    fs = core.read_file('/proc/filesystems')
    exfat_ok = bool(re.search(r'\bexfat\b', fs)) or core.has('exfat-fuse') or core.has('mount.exfat-fuse')
    rows.append(['exfat 支持', '正常' if exfat_ok else '关注',
                 '已支持' if exfat_ok else '未支持：exfat 格式 U 盘会「挂上但看不到文件」→ sudo apt-get install exfat-fuse'])
    ntfs_ok = bool(re.search(r'\b(ntfs|ntfs3|fuseblk)\b', fs)) or core.has('ntfs-3g')
    rows.append(['NTFS 支持', '正常' if ntfs_ok else '关注',
                 '已支持' if ntfs_ok else '未支持：sudo apt-get install ntfs-3g'])
    # kysec 设备管控
    ks = maintenance.kysec_status()
    dev_row = [r for r in ks.get('rows', []) if 'device' in (r.get('flag', '') + r.get('name', '')).lower()
               or '设备' in r.get('name', '')]
    if dev_row:
        r = dev_row[0]
        rows.append(['kysec 设备管控', '正常' if r['value'] == 'off' else '关注',
                     '%s = %s%s' % (r['name'], r['value'], '' if r['value'] == 'off' else '：可能拦截未授权 USB 设备，可在安全策略助手查看')])
    else:
        rows.append(['kysec 设备管控', '正常', 'getstatus 中未列出设备管控项'])
    # 近期内核报错
    rc, out = core.sh("journalctl -k -n 400 --no-pager 2>/dev/null | grep -iE 'usb|sd[a-z]|ext4|xfs|exfat|ntfs' "
                      "| grep -iE 'error|fail|read-only|corrupt|reset|not ready|unable' | tail -6")
    errs = [l.strip() for l in out.splitlines() if l.strip()]
    rows.append(['近期内核 USB/文件系统报错', '关注' if errs else '正常',
                 ('；'.join(e[-110:] for e in errs[-3:])) if errs else '未发现（若刚插入设备无反应，可点「最近插拔记录」看是否有插入事件）'])
    # 已识别存储设备
    try:
        devs = extras.usb_storage_devices()
    except Exception:
        devs = []
    rows.append(['已识别的 USB 存储设备', '正常' if devs else '正常',
                 ('共 %d 个：%s' % (len(devs), '、'.join('/dev/%s(%s)' % (d['disk'], d['size']) for d in devs[:4])))
                 if devs else '当前没有 USB 存储设备（光驱/USB 盘都不在）'])
    return rows


# ================================================================ 5. 系统修复：dpkg 审计 / 残留锁 / 离线批量装
def dpkg_audit():
    rows = []
    rc, out = core.sh('dpkg --audit 2>&1', 30)
    txt = (out or '').strip()
    if txt:
        lines = [l for l in txt.splitlines() if l.strip()]
        rows.append(['待处理软件包', 'dpkg --audit', '有 %d 项待处理' % len(lines)])
        for l in lines[:8]:
            rows.append(['  · ' + l.strip()[:90], 'dpkg --audit', '异常'])
    else:
        rows.append(['待处理软件包', 'dpkg --audit', '正常（无半装/被中断的包）'])
    rc, out = core.sh('apt-get check 2>&1 | tail -2', 30)
    o = (out or '').strip()
    bad = ('error' in o.lower()) or ('错误' in o) or ('broken' in o.lower())
    rows.append(['依赖完整性', 'apt-get check', '异常：' + (o.splitlines()[-1][:100] if o else '') if bad else '正常'])
    # 锁文件
    for f in LOCK_FILES:
        if not os.path.exists(f):
            rows.append([os.path.basename(f), f, '不存在（正常）'])
            continue
        rc2, out2 = core.sh('fuser %s 2>/dev/null' % _q(f), 8)
        holder = (out2 or '').strip()
        if holder:
            rows.append([os.path.basename(f), f, '被占用（进程：%s）→ 等它结束，不要强删' % holder[:60]])
        else:
            rows.append([os.path.basename(f), f, '存在，未被占用（正常）'])
    procs = _pkg_procs()
    rows.append(['包管理进程', 'ps', ('运行中：' + '；'.join(p[:70] for p in procs)) if procs else '无'])
    return rows


def _pkg_procs():
    """真正在跑的包管理进程（按 comm 精确匹配，避免把 dnsmasq / kylin-unattended-upgrade-shutdown 误判进来）。"""
    rc, out = core.sh("ps -eo pid,comm,args --no-headers 2>/dev/null | awk '$2==\"dpkg\"||$2==\"dpkg-deb\"||$2==\"apt\"||$2==\"apt-get\"||$2==\"aptitude\"||$2==\"unattended-upgr\"||$2==\"aptd\"' | head -4", 10)
    return [l.strip() for l in (out or '').splitlines() if l.strip()]


def release_locks():
    """在没有包管理进程运行、锁也未被占用时，删掉 dpkg/apt 的锁文件（空文件，apt 下次运行会自动重建）。"""
    if not core.is_root():
        return False, '需要管理员权限'
    procs = _pkg_procs()
    if procs:
        return False, '有软件包管理进程正在运行，不能释放锁：\n' + '\n'.join(procs[:4])
    removed, busy = [], []
    for f in LOCK_FILES:
        if not os.path.exists(f):
            continue
        rc2, out2 = core.sh('fuser %s 2>/dev/null' % _q(f), 8)
        if (out2 or '').strip():
            busy.append(os.path.basename(f))
            continue
        try:
            os.remove(f)
            removed.append(os.path.basename(f))
        except Exception as exc:  # noqa
            busy.append('%s(%s)' % (os.path.basename(f), exc))
    if not removed and not busy:
        return True, '没有发现残留锁文件，无需释放'
    msg = []
    if removed:
        msg.append('已释放残留锁：%s' % '、'.join(removed))
    if busy:
        msg.append('未处理（仍被占用）：%s' % '、'.join(busy))
    ok = not busy
    core.audit('释放软件包残留锁', '；'.join(msg), ok)
    return ok, '；'.join(msg) + ('。现在可以重试「修复依赖」或安装软件了' if ok else '')


def list_debs(dirpath):
    if not dirpath or not os.path.isdir(dirpath):
        return []
    return sorted(glob.glob(os.path.join(dirpath, '*.deb')))


def offline_install_cmd(dirpath):
    return 'cd %s && dpkg -i *.deb; apt-get -f install -y' % _q(dirpath)


def offline_install(dirpath):
    """离线批量安装目录内所有 .deb：先 dpkg -i，再 apt-get -f install 补依赖。"""
    if not core.is_root():
        return False, '需要管理员权限'
    debs = list_debs(dirpath)
    if not debs:
        return False, '目录里没有 .deb 文件：%s' % (dirpath or '（未选择）')
    rc, out = core.sh(offline_install_cmd(dirpath), 900)
    tail = '\n'.join((out or '').strip().splitlines()[-6:])
    core.audit('离线批量安装', '%s（%d 个包）' % (dirpath, len(debs)), rc == 0)
    return rc == 0, ('共 %d 个 .deb；%s\n%s' % (len(debs), '安装完成' if rc == 0 else '安装未完全成功（rc=%d）' % rc, tail))


# ================================================================ 6. 安全策略助手：安全基线检查
def _login_defs():
    d = {}
    for line in core.read_file('/etc/login.defs').splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        parts = s.split()
        if len(parts) >= 2:
            d[parts[0]] = parts[1]
    return d


def _autologin_users():
    files = ['/etc/lightdm/lightdm.conf'] + sorted(glob.glob('/etc/lightdm/lightdm.conf.d/*.conf'))
    found = []
    for f in files:
        for line in core.read_file(f).splitlines():
            s = line.strip()
            if s.startswith('#'):
                continue
            m = re.match(r'^autologin-user\s*=\s*(\S+)', s)
            if m and m.group(1).lower() not in ('false', 'none'):
                found.append('%s（%s）' % (m.group(1), os.path.basename(f)))
    return found


def security_baseline():
    """安全基线检查（面向政企/等保日常自查）。返回 {rows, score, ok, report}。"""
    rows = []
    score_items = []   # (level)

    def add(item, level, detail, scored=True):
        rows.append([item, level, detail])
        if scored:
            score_items.append(level)

    # kysec
    try:
        ks = maintenance.kysec_status()
    except Exception:
        ks = {'available': False, 'enabled': False, 'rows': []}
    add('kysec 安全机制总开关', '正常' if ks.get('enabled') else '异常',
        '已启用' if ks.get('enabled') else '未启用：麒麟安全内核能力未生效')
    ex = ''
    for r in ks.get('rows', []):
        if r.get('flag') == 'exectl':
            ex = r.get('value', '')
    if ex in ('warning', 'enforcing'):
        add('kysec 执行控制（exectl）', '正常', '当前 %s：未签名程序会被%s' % (ex, '拦截' if ex == 'enforcing' else '警告'))
    elif ex:
        add('kysec 执行控制（exectl）', '关注', '当前 off：未签名程序不会被拦截，建议至少设为 warning（安全策略助手 → 设置执行控制）')
    else:
        add('kysec 执行控制（exectl）', '关注', '未读到 exectl 项')
    # UID 0
    uid0 = []
    for line in core.read_file('/etc/passwd').splitlines():
        p = line.split(':')
        if len(p) >= 3 and p[2] == '0':
            uid0.append(p[0])
    add('UID 0（超级用户）账号', '正常' if uid0 == ['root'] else '异常',
        '只有 root' if uid0 == ['root'] else '发现多个 UID 0 账号：%s（应只保留 root）' % '、'.join(uid0))
    # 空口令
    empty = []
    for line in core.read_file('/etc/shadow').splitlines():
        p = line.split(':')
        if len(p) >= 2 and p[0] and p[1] == '':
            empty.append(p[0])
    add('空口令账号', '正常' if not empty else '异常',
        '无空口令账号' if not empty else '存在空口令账号：%s → 用用户管理立即设置密码或禁用' % '、'.join(empty))
    # sudo 组
    su = []
    try:
        g = grp.getgrnam('sudo')
        su = list(g.gr_mem)
        for p in pwd.getpwall():
            if p.pw_gid == g.gr_gid and p.pw_name not in su:
                su.append(p.pw_name)
    except KeyError:
        pass
    add('sudo 组成员', '正常' if len(su) <= 3 else '关注',
        ('%d 人：%s' % (len(su), '、'.join(su))) if su else 'sudo 组为空（无管理员可用）')
    # NOPASSWD
    rc, out = core.sh("grep -rl 'NOPASSWD' /etc/sudoers /etc/sudoers.d 2>/dev/null")
    nop = [x.strip() for x in out.splitlines() if x.strip()]
    add('sudo 免密（NOPASSWD）规则', '关注' if nop else '正常',
        ('存在于：%s（确认是预期放行，如 kylinops 自身规则）' % '、'.join(os.path.basename(x) for x in nop)) if nop else '无免密规则')
    # sudoers 语法
    try:
        sd = maintenance.sudoers_status()
        add('sudoers 语法（visudo -c）', '正常' if sd.get('ok') else '异常',
            '正常（%d 个文件）' % len(sd.get('files', [])) if sd.get('ok') else '存在语法错误：所有 sudo 都会失效，需立即修复')
    except Exception as exc:  # noqa
        add('sudoers 语法（visudo -c）', '关注', '检测失败：%s' % exc)
    # 自动登录
    al = _autologin_users()
    add('图形界面自动登录', '正常' if not al else '关注',
        '未开启' if not al else '已开启自动登录：%s → 无人值守终端风险，建议关闭（设置 → 账户）' % '、'.join(al))
    # 防火墙
    try:
        fw = samba.firewall_info() or {}
    except Exception:
        fw = {}
    mode = fw.get('mode', '')
    if mode == 'off':
        add('麒麟防火墙（KSC）', '异常', '已关闭')
    elif mode == 'public':
        add('麒麟防火墙（KSC）', '正常', '公用网络（%s）' % fw.get('text', ''))
    elif mode in ('private', 'all'):
        add('麒麟防火墙（KSC）', '正常', '%s（%s）' % (mode, fw.get('text', '')))
    else:
        add('麒麟防火墙（KSC）', '关注', '未读到状态：%s' % fw.get('error', '—'))
    # 口令策略
    ld = _login_defs()
    maxd = ld.get('PASS_MAX_DAYS', '?')
    minl = ld.get('PASS_MIN_LEN', '?')
    try:
        maxi = int(maxd)
    except Exception:
        maxi = 0
    if maxi == 0 or maxi > 180:
        add('口令有效期策略（/etc/login.defs PASS_MAX_DAYS）', '关注',
            'PASS_MAX_DAYS=%s（偏宽或未限制；建议 ≤180。可在用户管理里对单个账号设置生效时间）' % maxd)
    else:
        add('口令有效期策略（/etc/login.defs PASS_MAX_DAYS）', '正常', 'PASS_MAX_DAYS=%s，PASS_MIN_LEN=%s' % (maxd, minl))
    # SSH root 登录
    rc, out = core.sh('systemctl is-active sshd ssh 2>/dev/null | head -1')
    if out.strip() == 'active':
        rc2, o2 = core.sh("sshd -T 2>/dev/null | grep -i '^permitrootlogin' | head -1")
        val = o2.strip().split()[-1] if o2.strip() else '未知'
        add('SSH root 登录', '关注' if val.lower() == 'yes' else '正常', 'PermitRootLogin %s' % val)
    else:
        add('SSH 服务', '正常', '未运行（桌面默认）')
    total = len(score_items) or 1
    good = len([x for x in score_items if x == '正常'])
    warn = len([x for x in score_items if x == '关注'])
    score = max(0, int(100 * (good + 0.5 * warn) / total))
    ok = not any(x == '异常' for x in score_items)
    report = security_report(rows, score)
    return {'rows': rows, 'score': score, 'ok': ok, 'report': report}


def security_report(rows, score):
    osname = core.read_file('/etc/kylin-release').strip()
    if not osname:
        for line in core.read_file('/etc/os-release').splitlines():
            if line.strip().upper().startswith('PRETTY_NAME='):
                osname = line.split('=', 1)[1].strip().strip('"')
                break
    lines = ['# 麒麟运管 · 安全基线检查报告', '',
             '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
             '- 主机：%s' % core.sh('hostname 2>/dev/null')[1].strip(),
             '- 系统：%s' % (osname or '银河麒麟'),
             '- 基线得分：%d / 100' % score, '',
             '| 检查项 | 结果 | 说明 |', '| --- | --- | --- |']
    for r in rows:
        lines.append('| %s |' % ' | '.join(str(x).replace('|', '\\|').replace('\n', ' ') for x in r))
    lines += ['', '## 建议处理顺序', '',
              '1. 「异常」项先处理：kysec 未启用、多余 UID 0 账号、空口令、防火墙关闭、sudoers 语法错误；',
              '2. 「关注」项按业务需要收紧：执行控制设为 warning/enforcing、关闭自动登录、收窄 NOPASSWD 与 sudo 组、设置口令有效期；',
              '3. 单项修改可直接到「安全策略助手」「用户管理」「系统修复」操作；',
              '', '> 说明：本检查只读取状态，不改动任何配置；在银河麒麟 V10 上按通用等保终端自查要点整理，具体合规口径以单位要求为准。']
    return '\n'.join(lines)


# ================================================================ 7. 故障报修包（一键收集现场信息）
def collect_bundle():
    """收集现场排障信息打包。返回 (ok, path, msg)。"""
    stamp = time.strftime('%Y%m%d-%H%M%S')
    host = core.sh('hostname 2>/dev/null')[1].strip() or 'kylin'
    outdir = os.path.join(core.STATE_DIR, 'bundles')
    core.ensure_dir(outdir)
    path = os.path.join(outdir, 'kylinops-bundle-%s-%s.tar.gz' % (host, stamp))
    stage = '/tmp/kylinops-bundle-%s' % stamp
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    cmds = [
        ('uname.txt', 'uname -a'),
        ('os-release.txt', 'cat /etc/os-release /etc/kylin-release 2>/dev/null'),
        ('lscpu.txt', 'lscpu 2>/dev/null'),
        ('mem.txt', 'free -h 2>/dev/null'),
        ('disk.txt', 'df -hT 2>/dev/null'),
        ('lsblk.txt', 'lsblk -a 2>/dev/null'),
        ('lsusb.txt', 'lsusb 2>/dev/null'),
        ('network.txt', 'ip -br a 2>/dev/null; echo ---; ip route 2>/dev/null; echo ---; nmcli -t -f NAME,DEVICE,TYPE connection show 2>/dev/null'),
        ('dns.txt', 'cat /etc/resolv.conf 2>/dev/null; echo ---; resolvectl status 2>/dev/null | head -60'),
        ('printers.txt', 'lpstat -t 2>/dev/null'),
        ('kysec.txt', 'getstatus 2>/dev/null'),
        ('dpkg-audit.txt', 'dpkg --audit 2>&1'),
        ('apt-history.txt', 'tail -n 250 /var/log/apt/history.log 2>/dev/null'),
        ('systemd-failed.txt', 'systemctl --failed --no-pager 2>&1'),
        ('journal-err.txt', 'journalctl -b -p err -n 300 --no-pager 2>&1'),
        ('journal-warn.txt', 'journalctl -b -p warning -n 300 --no-pager 2>&1'),
        ('dmesg.txt', 'dmesg 2>/dev/null | tail -n 300'),
        ('users.txt', 'getent passwd; echo ---; getent group | head -80'),
    ]
    try:
        with open(os.path.join(stage, 'info.txt'), 'w', encoding='utf-8') as fp:
            fp.write('麒麟运管故障报修包\n生成时间：%s\n程序版本：%s\n主机：%s\n系统：%s\n内核：%s\n架构：%s\n用户：%s\n'
                     % (time.strftime('%Y-%m-%d %H:%M:%S'), getattr(core, 'APP_VERSION', ''), host,
                        core.read_file('/etc/kylin-release').strip() or '银河麒麟', core.sh('uname -r')[1].strip(),
                        core.sh('uname -m')[1].strip(), core.session_user()))
        for name, cmd in cmds:
            rc, out = core.sh(cmd, 40)
            with open(os.path.join(stage, name), 'w', encoding='utf-8', errors='ignore') as fp:
                fp.write((out or '').strip() + '\n')
        # 最近审计记录（只带最后 50 条）
        try:
            with open(os.path.join(stage, 'audit-last50.jsonl'), 'w', encoding='utf-8') as fp:
                import json
                for it in core.read_audit(50):
                    fp.write(json.dumps(it, ensure_ascii=False) + '\n')
        except Exception:
            pass
        with open(os.path.join(stage, 'README.txt'), 'w', encoding='utf-8') as fp:
            fp.write('本压缩包由「麒麟运管 → 日志哨兵 → 生成报修包」自动收集，用于发给运维/厂商排查问题。\n'
                     '包含：系统版本、CPU/内存/磁盘、网络与 DNS、打印机、kysec 状态、dpkg 审计、'
                     'APT 更新历史、失败服务、本次启动错误与警告日志、dmesg 尾部、账号组清单、最近审计记录。\n'
                     '注意：包内含主机名/账号名/网络配置等现场信息，请仅发给可信的运维人员。\n')
        with tarfile.open(path, 'w:gz') as tf:
            tf.add(stage, arcname='kylinops-bundle-%s' % stamp)
        size = os.path.getsize(path)
        core.audit('生成故障报修包', path, True, os.path.basename(path))
        return True, path, '已生成故障报修包：%s（%s，%d 个文件）' % (path, core.human_size(size), len(cmds) + 2)
    except Exception as exc:  # noqa
        return False, '', '生成报修包失败：%s' % exc
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ================================================================ 8. 更新管理：APT 历史解析与回滚
def _parse_pkg_list(text, upgrade=False):
    """解析 APT history 的 Install/Upgrade/Remove 值：'a:amd64 (1.0, automatic), b (2.0 -> 2.1)'"""
    out = []
    if not text:
        return out
    for m in re.finditer(r'([A-Za-z0-9+.@_:-]+)\s*\(([^)]*)\)', text):
        name = m.group(1)
        inside = m.group(2)
        if upgrade:
            parts = [x.strip() for x in inside.split(',')]
            old = parts[0] if len(parts) >= 1 else ''
            new = parts[1] if len(parts) >= 2 else ''
            out.append((name, old, new))
        else:
            ver = inside.split(',')[0].strip()
            out.append((name, ver))
    return out


def apt_history(limit=10):
    """解析 /var/log/apt/history.log，返回最近 limit 次事务（最新在前）。"""
    text = core.read_file('/var/log/apt/history.log')
    entries = []
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if cur:
                entries.append(cur)
                cur = None
            continue
        if line.startswith('Start-Date:'):
            if cur:
                entries.append(cur)
            cur = {'start': line.split(':', 1)[1].strip(), 'cmdline': '', 'install': [], 'upgrade': [], 'remove': []}
        elif cur is None:
            continue
        elif line.startswith('Commandline:'):
            cur['cmdline'] = line.split(':', 1)[1].strip()
        elif line.startswith('Install:'):
            cur['install'] = _parse_pkg_list(line.split(':', 1)[1].strip(), False)
        elif line.startswith('Upgrade:'):
            cur['upgrade'] = _parse_pkg_list(line.split(':', 1)[1].strip(), True)
        elif line.startswith('Remove:'):
            cur['remove'] = _parse_pkg_list(line.split(':', 1)[1].strip(), False)
        elif line.startswith('End-Date:'):
            entries.append(cur)
            cur = None
    if cur:
        entries.append(cur)
    entries.reverse()
    return entries[:limit]


def apt_history_text(limit=8):
    entries = apt_history(limit)
    if not entries:
        return '没有读到 /var/log/apt/history.log 更新记录'
    lines = []
    for i, e in enumerate(entries, 1):
        lines.append('%d) %s' % (i, e['start']))
        if e['cmdline']:
            lines.append('   命令：%s' % e['cmdline'][:160])
        if e['install']:
            lines.append('   新装：%s' % '、'.join('%s %s' % (n.split(':')[0], v) for n, v in e['install'][:8]))
        if e['upgrade']:
            lines.append('   升级：%s' % '、'.join('%s %s→%s' % (n.split(':')[0], o, v) for n, o, v in e['upgrade'][:8]))
        if e['remove']:
            lines.append('   卸载：%s' % '、'.join(n.split(':')[0] for n, _ in e['remove'][:8]))
        lines.append('')
    return '\n'.join(lines).strip()


def _cached_deb(pkg, old_ver):
    for pat in ('/%s_%s_*.deb' % (pkg, old_ver), '/%s_%s_*.deb' % (pkg.replace(':', '%3a'), old_ver)):
        hits = sorted(glob.glob('/var/cache/apt/archives' + pat))
        if hits:
            return hits[0]
    return ''


def rollback_plan(entry):
    """生成回滚计划：[{pkg, name, old, new, action, detail}]"""
    plan = []
    for raw_name, old, new in entry.get('upgrade', []):
        pkg = raw_name.split(':')[0]
        if not old:
            continue
        deb = _cached_deb(pkg, old)
        if deb:
            plan.append({'pkg': pkg, 'old': old, 'new': new, 'action': 'deb',
                         'detail': '用本地缓存降级：%s' % os.path.basename(deb), 'deb': deb})
        else:
            plan.append({'pkg': pkg, 'old': old, 'new': new, 'action': 'apt',
                         'detail': '从 apt 源安装旧版本 %s=%s（需要网络/源可用）' % (pkg, old), 'deb': ''})
    return plan


def rollback_apt(dry=True, entry=None):
    """回滚最近一次含升级项的更新（降级被升级的包）。返回 (ok, lines 列表)。

    只处理 Upgrade 项；新装的包不自动卸载（在结果里列出来供人工决定）。
    """
    if entry is None:
        hist = apt_history(20)
        for e in hist:
            if e.get('upgrade'):
                entry = e
                break
        if entry is None:
            return False, ['最近 20 次更新记录里没有「升级」项，无需回滚（新装的软件包请在软件商店/终端卸载）']
    plan = rollback_plan(entry)
    lines = ['目标事务：%s' % entry.get('start', '—'), '命令：%s' % (entry.get('cmdline') or '—')]
    if entry.get('install'):
        lines.append('本次新装的包（不回滚，如确需卸载：sudo apt-get remove %s）：%s'
                     % (' '.join(n.split(':')[0] for n, _ in entry['install'][:3]),
                        '、'.join('%s %s' % (n.split(':')[0], v) for n, v in entry['install'][:8])))
    if not plan:
        lines.append('没有可降级的升级项')
        return False, lines
    for p in plan:
        lines.append('  · %s：%s → %s ｜ %s' % (p['pkg'], p['new'], p['old'], p['detail']))
    if dry:
        lines.append('（预演模式：未实际改动任何软件包）')
        return True, lines
    if not core.is_root():
        lines.append('需要管理员权限才能回滚')
        return False, lines
    ok_cnt = 0
    for p in plan:
        if p['action'] == 'deb':
            rc, out = core.sh('dpkg -i --force-downgrade %s' % _q(p['deb']), 180)
        else:
            rc, out = core.sh('DEBIAN_FRONTEND=noninteractive apt-get install --allow-downgrades -y %s=%s'
                              % (_q(p['pkg']), _q(p['old'])), 300)
        if rc == 0:
            ok_cnt += 1
            lines.append('  ✔ %s 已降级到 %s' % (p['pkg'], p['old']))
        else:
            lines.append('  ✘ %s 降级失败：%s' % (p['pkg'], ' / '.join((out or '').strip().splitlines()[-2:])[:160]))
    rc, out = core.sh('apt-get -f install -y 2>&1 | tail -2', 180)
    lines.append('收尾：apt-get -f install %s' % ('成功' if rc == 0 else '有输出，请检查'))
    all_ok = ok_cnt == len(plan)
    core.audit('回滚 APT 更新', '；'.join('%s→%s' % (p['pkg'], p['old']) for p in plan), all_ok, entry.get('start', ''))
    lines.append('回滚结果：%d / %d 个包成功降级%s' % (ok_cnt, len(plan), '' if all_ok else '（失败的包可能是本地无缓存且无网络，可连上源后重试）'))
    return all_ok, lines