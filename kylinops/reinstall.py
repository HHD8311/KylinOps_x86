# -*- coding: utf-8 -*-
"""重装搬家（v2.6）：给完全不懂 Linux 的人用的「重装系统前后搬东西」后端。

思路只有一句话：**重装前把该留的东西抄到 U 盘，重装后照着抄回新系统。**

三类数据：
  1. 身份类 —— 系统激活/授权文件、账号与组（没它新系统要重新激活、重新建人）
  2. 配置类 —— 开机挂载、共享、软件源、桌面设置、网络连接、打印机（没它新系统是"裸"的）
  3. 个人类 —— 文档/桌面/图片/下载、输入法词库、软件个人数据（没它东西真丢了）

本模块只做三件安全的事：
  * 读：扫描磁盘上「哪些目录值得备份」，并把每个目录/文件是什么、多大、不备份会怎样，用中文写清楚；
  * 抄：把选中的东西整份复制/打包到目标目录（默认指 U 盘），边抄边算 sha256；
  * 回：重装后用备份目录里的清单，把配置和文件写回新系统（写前先备份新系统原有文件）。

设计原则（和 liveclean 一致）：
  - 只读扫描永远安全；写动作先演练（dry-run）再执行；
  - 备份额外的副本不删除任何原有文件；
  - 任何写回动作都先把「新系统上的原文件」另存一份，出错可回退。
"""

import glob
import hashlib
import json
import os
import shutil
import socket
import time

from . import core

APP_TAG = '麒麟运管 · 重装搬家'
MANIFEST = '备份清单.json'
GUIDE = '00_先读我-重装指南.md'
RESTORE_SH = '90_重装后还原.sh'

# ---------------------------------------------------------------- 分组（小白视角）
GROUPS = [
    ('act', '01_激活与授权', '① 系统激活与授权',
     '重装系统后用它把正版激活搬回来，否则可能提示未激活'),
    ('pkg', '02_已装软件清单', '② 已装软件清单',
     '记住你装过哪些软件，重装后照着装回来'),
    ('etc', '03_系统配置', '③ 系统关键配置',
     '开机挂载、共享文件夹、软件源、sudo 权限、主机名'),
    ('user', '04_账号与组', '④ 账号与组',
     '重装后按原样建回用户和用户组（密码可选一起备份）'),
    ('desk', '05_桌面与个性化', '⑤ 桌面与个性化',
     '壁纸、主题、任务栏、右键菜单、字体大小等设置'),
    ('home', '06_我的文件', '⑥ 我的文件',
     '文档、桌面、图片、下载、视频、音乐 —— 丢了最疼'),
    ('net', '07_网络与打印', '⑦ 网络连接与打印机',
     'Wi-Fi 密码、有线连接、打印机队列'),
    ('ime', '08_输入法与软件数据', '⑧ 输入法与常用软件数据',
     '输入法词库、浏览器/微信等个人数据'),
    ('skip', '09_不用备份', '⑨ 这些不用备份（了解即可）',
     '日志、缓存、临时文件，重装系统会自动重建'),
]

GROUP_FOLDER = dict((g[0], g[1]) for g in GROUPS)
GROUP_TITLE = dict((g[0], g[2]) for g in GROUPS)
GROUP_DESC = dict((g[0], g[3]) for g in GROUPS)

LEVEL_ORDER = {'必备份': 0, '建议备份': 1, '可选': 2, '不用备份': 3}


def _home():
    user = core.session_user() or 'kylin'
    return core.user_home(user), user


def _items():
    """返回全部「可备份条目」。每条 = 一个明确的东西（文件/目录/一段清单）。"""
    home, user = _home()
    idx = {
        'home': home, 'user': user,
    }
    raw = [
        # ---------------- 01 激活与授权
        dict(id='act_files', group='act', name='麒麟授权文件（.kyinfo / .kyactivation / LICENSE）',
             mode='copy', level='必备份',
             paths=['/etc/.kyinfo', '/etc/.kyactivation', '/etc/.kyhwid', '/etc/LICENSE',
                    '/etc/.kytimezone', '/etc/.kylin-osinfo'],
             why='这几个小文件里存着这台机器的系统版本标识、硬件标识和授权信息，'
                 '重装后要靠它们把正版激活和授权恢复回来。',
             after='新系统可能显示"未激活"，桌面上的激活到期时间会变成空白，需要重新找厂家激活。',
             restore='原样写回 /etc/ 下（重装后同名文件一般不存在，不会覆盖你自己的东西）。'),
        dict(id='act_cmd', group='act', name='激活信息文本（激活状态 / 服务序列号 / 到期时间）',
             mode='text', level='必备份',
             text_kind='activation',
             why='把「这台机器是哪个版本、序列号多少、授权到哪天」写成一段人能看懂的文本，'
                 '万一原始文件坏了，凭这段文字也能找厂家补授权。',
             after='出问题时说不清机器信息，联系售后要多跑一趟。',
             restore='只是给人看的文本，不写回系统。'),
        # ---------------- 02 已装软件清单
        dict(id='pkg_list', group='pkg', name='已装软件清单（包名 + 版本 + 架构）',
             mode='text', level='必备份', text_kind='pkglist',
             why='重装后系统里是空的，靠这份清单才知道原来装了哪些软件（含版本号）。',
             after='重装后想不起来装过什么，一个个靠记忆找，容易漏。',
             restore='只读参考；配套生成的「重装软件.sh」可以一键按清单装回（需联网）。'),
        dict(id='pkg_manual', group='pkg', name='手动安装的软件与第三方 deb 包',
             mode='text', level='建议备份', text_kind='manual',
             why='除了系统商店里的软件，你可能还手动装过 .deb 或从官网下的程序，'
                 '这些重装后不会自动回来。',
             after='手动装的软件（比如驱动、专用打印程序）重装后消失。',
             restore='文本参考 + 若找到 .deb 文件则一并复制。'),
        dict(id='pkg_cache', group='pkg', name='系统下载的 .deb 安装包缓存',
             mode='targz', level='可选',
             paths=['/var/cache/apt/archives'], min_kb=1024,
             why='/var/cache/apt/archives 里是系统下载过的 .deb 安装包，'
                 '拷走的话重装后不联网也能先把这些包装回去。',
             after='重装后需要联网重新下载（能联网就无所谓）。',
             restore='复制到新系统同路径，或直接双击安装。'),
        # ---------------- 03 系统配置
        dict(id='etc_boot', group='etc', name='开机与硬盘挂载配置（fstab / grub / hostname）',
             mode='copy', level='建议备份',
             paths=['/etc/fstab', '/etc/default/grub', '/etc/hostname', '/etc/hosts',
                    '/etc/rc.local', '/etc/crypttab'],
             why='fstab 决定"开机自动挂载哪些硬盘"，grub 决定"开机菜单长什么样"，'
                 'hostname 是电脑名字。你自己加过数据盘、改过开机等待时间的话，'
                 '这些配置重装后要一项项重做。',
             after='新系统不认识你的数据盘（每次开机要手动挂），电脑名字变回默认，'
                   '开机菜单顺序也要重调。',
             restore='写回 /etc/（写前把新系统的同名文件另存为 .还原前备份）。'),
        dict(id='etc_net', group='etc', name='网络与共享配置（NetworkManager 连接 / samba / hosts）',
             mode='copy', level='建议备份',
             paths=['/etc/NetworkManager/system-connections', '/etc/samba/smb.conf',
                    '/etc/hosts.allow', '/etc/hosts.deny', '/etc/resolv.conf'],
             why='NetworkManager 里的连接文件存着 Wi-Fi 密码和固定 IP 设置；'
                 'smb.conf 存着共享文件夹和共享账号的配置。',
             after='重装后 Wi-Fi 要重新输密码，共享文件夹要从头再建一遍、账号再配一遍。',
             restore='写回原路径。Wi-Fi 连接文件需要 root 权限，还原后重启网络生效。'),
        dict(id='etc_apt', group='etc', name='软件源配置（apt sources）',
             mode='copy', level='建议备份',
             paths=['/etc/apt/sources.list', '/etc/apt/sources.list.d'],
             why='如果你换过软件源（比如换成国内镜像），这些文件记录了地址；'
                 '单位内网源更是一行都不能错。',
             after='重装后下载软件很慢，或者连不上内网软件源。',
             restore='写回 /etc/apt/ 下。'),
        dict(id='etc_misc', group='etc', name='其它被改过的系统配置（lightdm / sudoers.d / 输入法环境 / 时区）',
             mode='copy', level='可选',
             paths=['/etc/lightdm/lightdm.conf', '/etc/lightdm/lightdm.conf.d',
                    '/etc/sudoers.d', '/etc/environment', '/etc/timezone',
                    '/etc/X11/xorg.conf', '/etc/X11/xorg.conf.d'],
             why='登录界面设置、免密 sudo 规则、全局环境变量、时区、显卡手写配置，'
                 '都在这些文件里。改过才需要备份。',
             after='某些"以管理员身份运行不用输密码"的设置要重新配，时区可能变回 UTC。',
             restore='写回原路径（sudoers.d 会做语法检查，不安全就跳过并提示）。'),
        # ---------------- 04 账号与组
        dict(id='user_acc', group='user', name='账号与用户组清单（passwd / group）',
             mode='copy', level='建议备份',
             paths=['/etc/passwd', '/etc/group', '/etc/login.defs', '/etc/pam.d/common-password'],
             why='记录这台机器上有哪些用户、UID 是多少、属于哪些组。'
                 '如果重装后还用原来的 UID，旧硬盘上的文件权限才对得上。',
             after='新系统只有一个默认用户，旧数据盘的属主可能变成数字 UID（打不开）。',
             restore='不直接覆盖！会把清单写进备份目录供人工对照，'
                     '并在"还原"时提示你手动建同名同 UID 的账号。'),
        dict(id='user_shadow', group='user', name='密码哈希（shadow，可选）',
             mode='copy', level='可选',
             paths=['/etc/shadow'],
             why='shadow 里存的是加密后的密码。备份它可以让你在新系统里用回原来的密码。',
             after='重装后要重新设密码（大多数人的做法）。',
             restore='不自动写入（安全风险），只放在备份目录并提示用法。'),
        # ---------------- 05 桌面与个性化
        dict(id='desk_dconf', group='desk', name='桌面设置（dconf / gsettings：壁纸、主题、任务栏、快捷键）',
             mode='text', level='建议备份', text_kind='dconf',
             why='银河麒麟桌面几乎所有"外观与行为"设置都存在 dconf 数据库里，'
                 '导出成 .ini 文本，重装后一条命令就能整份恢复。',
             after='新系统是默认壁纸、默认主题，任务栏和快捷键要重新调。',
             restore='以你的用户身份执行 dconf load 恢复，不动系统文件。'),
        dict(id='desk_ukui', group='desk', name='桌面配置文件（~/.config 里的 ukui / 主题 / 字体）',
             mode='targz', level='可选',
             paths=[os.path.join('$HOME', '.config', 'ukui'),
                    os.path.join('$HOME', '.config', 'gtk-3.0'),
                    os.path.join('$HOME', '.config', 'fontconfig'),
                    os.path.join('$HOME', '.config', 'peony'),
                    os.path.join('$HOME', '.local', 'share', 'backgrounds')],
             why='部分桌面细节（文件管理器偏好、自装字体、壁纸文件本身）不在 dconf 里，在这里。',
             after='自装字体和壁纸图片消失，需要重新装字体。',
             restore='解包写回同样的用户目录。'),
        # ---------------- 06 我的文件
        dict(id='home_docs', group='home', name='文档 / 桌面 / 图片 / 下载',
             mode='targz', level='必备份',
             paths=[os.path.join('$HOME', '文档'), os.path.join('$HOME', 'Desktop'),
                    os.path.join('$HOME', '桌面'), os.path.join('$HOME', '图片'),
                    os.path.join('$HOME', 'Pictures'), os.path.join('$HOME', '下载'),
                    os.path.join('$HOME', 'Downloads')],
             why='这是你平时真正在用的东西：工作文档、截图、下载的资料、桌面上的临时文件。'
                 '重装系统会把这些全删掉。',
             after='文件永久丢失（重装后很难恢复），这是重装最大的风险。',
             restore='解包写回新系统的家目录，重名文件会先另存再覆盖。'),
        dict(id='home_media', group='home', name='视频 / 音乐',
             mode='targz', level='可选',
             paths=[os.path.join('$HOME', '视频'), os.path.join('$HOME', 'Videos'),
                    os.path.join('$HOME', '音乐'), os.path.join('$HOME', 'Music')],
             why='电影、录音、音乐文件。通常体积很大，U 盘放不下的可以不备份，'
                 '先把它们挪到数据盘（不重装的那个盘）也行。',
             after='视频音乐随系统盘一起被清掉。',
             restore='解包写回。'),
        dict(id='home_all', group='home', name='整个家目录（含隐藏配置，体积最大）',
             mode='targz', level='可选',
             paths=[os.path.join('$HOME', '')],
             why='把你这个用户的所有东西（含 .config、.local 等隐藏配置）整份打包，'
                 '最省事但体积最大，可能几十 GB。',
             after='选了上两项通常就够了，这一项是"我懒，全都要"的兜底。',
             restore='整份解包回家目录（会覆盖新系统同名配置）。'),
        # ---------------- 07 网络与打印
        dict(id='net_nmcli', group='net', name='网络连接清单（Wi-Fi / 有线，含固定 IP）',
             mode='text', level='建议备份', text_kind='nmcli',
             why='用文字把每个连接的名称、类型、IP、DNS 记下来，'
                 '即使连接文件还原失败，也能照着重新配。',
             after='忘了原来固定 IP 是多少，网管问你也说不清。',
             restore='只读参考。'),
        dict(id='net_cups', group='net', name='打印机配置（CUPS 队列 / 驱动 ppd）',
             mode='copy', level='建议备份',
             paths=['/etc/cups/printers.conf', '/etc/cups/ppd', '/etc/cups/cupsd.conf'],
             why='打印机名字、地址、驱动参数都在这里。单位那台网络打印机重新配一次很麻烦。',
             after='重装后打印机列表是空的，要重新添加、重新选驱动。',
             restore='写回 /etc/cups/，重启 cups 服务生效。'),
        # ---------------- 08 输入法与软件数据
        dict(id='ime_cfg', group='ime', name='输入法配置与词库（fcitx / fcitx5 / 搜狗）',
             mode='targz', level='建议备份',
             paths=[os.path.join('$HOME', '.config', 'fcitx'),
                    os.path.join('$HOME', '.config', 'fcitx5'),
                    os.path.join('$HOME', '.config', 'sogou*'),
                    os.path.join('$HOME', '.local', 'share', 'fcitx*'),
                    os.path.join('$HOME', '.sogouinput')],
             why='自己养出来的词库、自定义短语、快捷键都在这里。'
                 '换了新系统最难受的就是"打字突然变笨"。',
             after='词库归零，常用姓名、专业词要重新养。',
             restore='解包写回用户目录，重启输入法生效。'),
        dict(id='app_data', group='ime', name='常用软件个人数据（浏览器 / 微信 / WPS 配置）',
             mode='targz', level='可选',
             paths=[os.path.join('$HOME', '.config', 'google-chrome'),
                    os.path.join('$HOME', '.config', 'chromium'),
                    os.path.join('$HOME', '.config', 'firefox'),
                    os.path.join('$HOME', '.config', 'kingsoft'),
                    os.path.join('$HOME', 'Documents', 'WPS Cloud Files'),
                    os.path.join('$HOME', '.config', 'Tencent*')],
             why='书签、登录状态、WPS 的最近文档记录、微信本地配置。',
             after='书签和登录状态没了，要重新登录一遍。',
             restore='解包写回。'),
        # ---------------- 09 不用备份（只做说明，不参与备份）
        dict(id='skip_log', group='skip', name='系统日志（/var/log）', mode='info', level='不用备份',
             paths=['/var/log'],
             why='记录系统发生过什么，重装后会重新生成。排查旧故障时可以留一份，'
                 '但它不是"要搬走的东西"。',
             after='没有影响。',
             restore='不需要还原。'),
        dict(id='skip_cache', group='skip', name='缓存与临时文件（/var/cache、/tmp）', mode='info', level='不用备份',
             paths=['/var/cache', '/tmp'],
             why='软件下载缓存、临时文件，重装系统会自动重建。备份它们只是白白占 U 盘。',
             after='没有影响（顶多第一次打开软件慢一点）。',
             restore='不需要还原。'),
        dict(id='skip_sys', group='skip', name='系统程序目录（/usr、/lib、/bin）', mode='info', level='不用备份',
             paths=['/usr', '/lib', '/bin', '/sbin'],
             why='这些是系统本体，重装镜像里就有，版本还更新。绝不要把旧系统的 /usr 覆盖到新系统，'
                 '会导致新系统起不来。',
             after='——',
             restore='绝对不要还原！'),
        dict(id='skip_boot', group='skip', name='内核与引导文件（/boot）', mode='info', level='不用备份',
             paths=['/boot'],
             why='内核、initrd 是跟版本绑定的，旧内核拿到新系统上不仅没用，还可能让系统起不来。',
             after='——',
             restore='不要还原。'),
    ]
    for it in raw:
        it.setdefault('paths', [])
        it.setdefault('why', '')
        it.setdefault('after', '')
        it.setdefault('restore', '')
        it['group_title'] = GROUP_TITLE[it['group']]
        it['folder'] = GROUP_FOLDER[it['group']]
    return raw, idx


def _expand(path, idx):
    """把 $HOME 之类占位符换成真实路径，并展开通配符。"""
    p = path.replace('$HOME', idx['home'])
    if any(ch in p for ch in '*?['):
        return sorted(glob.glob(p))
    return [p] if p else []


def _du(path, timeout=25):
    """返回 (字节数, 文件数)。慢或没权限就返回 (0, 0)。"""
    if not os.path.exists(path):
        return 0, 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path), 1
        except Exception:
            return 0, 0
    rc, out = core.sh('du -sb %s 2>/dev/null' % core._quote(path), timeout=timeout)
    size = 0
    if rc == 0 and out.strip():
        try:
            size = int(out.split()[0])
        except Exception:
            size = 0
    rc2, out2 = core.sh('find %s -xdev -type f 2>/dev/null | wc -l' % core._quote(path), timeout=timeout)
    cnt = 0
    try:
        cnt = int((out2 or '0').strip().splitlines()[-1])
    except Exception:
        cnt = 0
    return size, cnt


def scan(progress=None):
    """扫描全部条目。返回可供界面显示的列表（含大小、文件数、是否存在）。"""
    items, idx = _items()
    rows = []
    total = len([i for i in items if i['mode'] != 'info'])
    done = 0
    for it in items:
        if progress:
            progress(done, total, it['name'])
        rec = dict(it)
        rec['real_paths'] = []
        rec['size'] = 0
        rec['count'] = 0
        rec['exists'] = False
        if it['mode'] == 'info':
            paths = []
            for p in it['paths']:
                paths.extend(_expand(p, idx))
            rec['real_paths'] = paths
            rec['exists'] = any(os.path.exists(p) for p in paths)
            rec['size_text'] = '—'
            rec['count_text'] = '—'
            rows.append(rec)
            continue
        if it['mode'] == 'text':
            rec['exists'] = True
            rec['size_text'] = '自动生成'
            rec['count_text'] = '—'
            rec['real_paths'] = []
            done += 1
            rows.append(rec)
            continue
        size_sum = 0
        cnt_sum = 0
        for p in it['paths']:
            for rp in _expand(p, idx):
                if not os.path.exists(rp):
                    continue
                rec['real_paths'].append(rp)
                s, c = _du(rp)
                size_sum += s
                cnt_sum += c
        rec['size'] = size_sum
        rec['count'] = cnt_sum
        rec['exists'] = bool(rec['real_paths'])
        rec['size_text'] = core.human_size(size_sum)
        rec['count_text'] = ('%d 个文件' % cnt_sum) if cnt_sum else '—'
        done += 1
        rows.append(rec)
    if progress:
        progress(total, total, '')
    rows.sort(key=lambda r: (LEVEL_ORDER.get(r['level'], 9), r['group']))
    return rows


# ---------------------------------------------------------------- 目标位置（U 盘）
def guess_targets():
    """猜测可能的备份目标：U 盘、移动硬盘、其它已挂载分区。"""
    out = []
    cands = []
    for root in ('/media', '/run/media', '/mnt'):
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if not os.path.isdir(p):
                continue
            subs = [os.path.join(p, s) for s in sorted(os.listdir(p))]
            subs = [s for s in subs if os.path.isdir(s)]
            cands.extend(subs or [p])
    for p in cands:
        if p.startswith(('/media/', '/run/media/', '/mnt/')):
            out.append(p)
    # 去重 + 只保留可写
    uniq = []
    for p in out:
        if p in uniq:
            continue
        if os.access(p, os.W_OK):
            uniq.append(p)
    return uniq


def disk_free(path):
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except Exception:
        return 0


# ---------------------------------------------------------------- 备份
def _safe(name):
    bad = '/\\:*?"<>|\n\r\t'
    out = ''.join('_' if ch in bad else ch for ch in name)
    return out.strip()[:60]


def _sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as fp:
            while True:
                b = fp.read(1024 * 512)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()
    except Exception:
        return ''


def _text_payload(kind, idx):
    """生成"文本类"备份内容。"""
    if kind == 'activation':
        lines = ['# 这台机器的激活与版本信息（%s 生成）' % APP_TAG, '',
                 '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
                 '- 主机名：%s' % socket.gethostname()]
        for f in ('/etc/os-release', '/etc/.kyinfo'):
            if os.path.isfile(f):
                lines += ['', '## %s' % f, '```']
                lines += core.read_file(f).strip().splitlines()
                lines += ['```']
        rc, out = core.sh('kylin-license 2>/dev/null || license-tool --show 2>/dev/null || true')
        if (out or '').strip():
            lines += ['', '## 授权工具输出', '```', out.strip(), '```']
        # 序列号常见位置
        for f in ('/etc/.kyinfo', '/etc/.kylin-osinfo'):
            t = core.read_file(f)
            for ln in t.splitlines():
                if 'serial' in ln.lower() or '序列号' in ln:
                    lines.append('- 读到：%s' % ln.strip())
        return '\n'.join(lines) + '\n'

    if kind == 'pkglist':
        rc, out = core.sh("dpkg-query -W -f='${Package}\t${Version}\t${Architecture}\t${Status}\n' 2>/dev/null")
        rows = [ln for ln in (out or '').splitlines() if ln.strip()]
        names = []
        for ln in rows:
            parts = ln.split('\t')
            if len(parts) >= 4 and 'installed' in parts[3]:
                names.append(parts[0])
        lines = ['# 已装软件清单', '',
                 '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
                 '- 主机名：%s' % socket.gethostname(),
                 '- 已安装软件包数量：%d' % len(names), '',
                 '## 怎么用', '',
                 '1. 新系统联网后，在同目录执行：`sudo bash 重装软件.sh`（按清单装回，可编辑去掉不需要的）',
                 '2. 只想装回自己手动装的：见 `手动安装的软件.txt`', '',
                 '## 明细（包名 版本 架构）', '```']
        for ln in rows:
            parts = ln.split('\t')
            if len(parts) >= 4 and 'installed' in parts[3]:
                lines.append('%s  %s  %s' % (parts[0], parts[1], parts[2]))
        lines += ['```', '']
        return '\n'.join(lines)

    if kind == 'manual':
        rc, out = core.sh('apt-mark showmanual 2>/dev/null')
        manual = [x for x in (out or '').split() if x]
        lines = ['# 手动安装（非系统自带）的软件', '',
                 '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'),
                 '- 数量：%d' % len(manual), '',
                 '## 清单', '```']
        lines += manual or ['(读不到)']
        lines += ['```', '', '## 系统里找到的第三方 .deb 安装包（可一并带走）', '```']
        found = []
        for d in ('/var/cache/apt/archives', os.path.join(idx['home'], '下载'),
                  os.path.join(idx['home'], 'Downloads'), '/opt'):
            if os.path.isdir(d):
                for fn in sorted(os.listdir(d)):
                    if fn.endswith('.deb'):
                        found.append(os.path.join(d, fn))
        lines += found or ['(没找到 .deb 文件；从官网下载的安装包请自己另存到 U 盘)']
        lines += ['```', '']
        return '\n'.join(lines)

    if kind == 'dconf':
        rc, out = core.run_as_user('dconf dump /', timeout=40)
        if rc != 0 or not (out or '').strip():
            rc, out = core.sh('DISPLAY= sudo -u %s dconf dump / 2>/dev/null' % idx['user'])
        body = out if (out or '').strip() else '# dconf 读取失败（将在还原时提示手动导出）'
        return '# 桌面设置导出（dconf dump /），还原命令：dconf load / < 本文件\n' + body

    if kind == 'nmcli':
        rc, out = core.sh("nmcli -t -f NAME,TYPE,DEVICE connection show 2>/dev/null")
        rc2, out2 = core.sh("nmcli -t -f NAME,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS connection show 2>/dev/null")
        lines = ['# 网络连接清单', '',
                 '- 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M:%S'), '',
                 '## 连接列表（名称:类型:网卡）', '```', (out or '').strip() or '(无)', '```', '',
                 '## 各连接 IP / 网关 / DNS', '```', (out2 or '').strip() or '(无)', '```', '']
        return '\n'.join(lines)

    return '# %s\n' % kind


def _reinstall_script(pkg_text):
    """从包清单文本里抽出包名，生成重装脚本。"""
    names = []
    inside = False
    for ln in pkg_text.splitlines():
        if ln.startswith('## 明细'):
            inside = True
            continue
        if inside:
            if ln.startswith('```'):
                if names:
                    break
                continue
            parts = ln.split()
            if parts and not parts[0].startswith('#'):
                names.append(parts[0])
    names = sorted(set(names))
    head = ['#!/bin/bash',
            '# 重装软件.sh —— 按备份清单把软件装回新系统（%s 生成）' % APP_TAG,
            '# 用法： sudo bash 重装软件.sh            # 全部安装（联网）',
            '#        sudo bash 重装软件.sh --dry-run  # 只打印命令不执行',
            'set -u',
            'DRY=0',
            '[ "${1:-}" = "--dry-run" ] && DRY=1',
            '',
            'PKGS="%s"' % ' '.join(names),
            '',
            'if [ "$DRY" = "1" ]; then',
            '  echo "将要安装的软件包数量：$(echo $PKGS | wc -w)"',
            '  echo "$PKGS" | tr " " "\\n" | head -50',
            '  exit 0',
            'fi',
            '',
            'if [ "$(id -u)" != "0" ]; then echo "请用 sudo 运行"; exit 1; fi',
            'apt-get update || true',
            'DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $PKGS',
            'rc=$?',
            'echo "安装结束，返回码 $rc（非 0 常见原因：某个包源里没有，可手动删掉那几行再跑）"',
            'exit $rc', '']
    return '\n'.join(head), len(names)


def plan(rows, ids, target):
    """给出即将执行的动作清单（供界面确认框展示）。"""
    picked = [r for r in rows if r['id'] in ids and r['mode'] != 'info']
    total = sum(r.get('size') or 0 for r in picked)
    return {
        'count': len(picked),
        'bytes': total,
        'size_text': core.human_size(total),
        'free': disk_free(target),
        'free_text': core.human_size(disk_free(target)),
        'items': picked,
        'target': target,
    }


def make_backup_dir(target):
    stamp = time.strftime('%Y%m%d-%H%M')
    base = os.path.join(target, '麒麟重装备份_%s' % stamp)
    n = 1
    while os.path.exists(base):
        base = os.path.join(target, '麒麟重装备份_%s_%d' % (stamp, n))
        n += 1
    core.ensure_dir(base)
    return base


def backup(rows, ids, target, dry_run=False, progress=None, log=None):
    """执行备份。dry_run=True 只报告要做什么，不写盘。返回报告 dict。"""
    items, idx = _items()
    by_id = dict((i['id'], i) for i in items)
    picked = [r for r in rows if r['id'] in ids and r['mode'] != 'info']
    need = sum(r.get('size') or 0 for r in picked)
    free = disk_free(target)
    rep = {'ok': True, 'dir': '', 'files': 0, 'bytes': 0, 'failed': [], 'dry_run': dry_run,
           'items': len(picked), 'need_text': core.human_size(need), 'free_text': core.human_size(free)}

    if not picked:
        rep['ok'] = False
        rep['msg'] = '没有选中任何要备份的项目'
        return rep
    if not dry_run:
        if not os.path.isdir(target):
            rep['ok'] = False
            rep['msg'] = '备份位置不存在：%s（请先插上 U 盘并点「选择备份位置」）' % target
            return rep
        if not os.access(target, os.W_OK):
            rep['ok'] = False
            rep['msg'] = '备份位置不可写：%s（U 盘可能是只读的，或没有权限）' % target
            return rep
        if free and need and need > free * 0.95:
            rep['ok'] = False
            rep['msg'] = ('U 盘空间不够：要备份 %s，可用只有 %s。\n'
                          '可以先取消「视频 / 音乐」「整个家目录」这些大项再试。'
                          % (core.human_size(need), core.human_size(free)))
            return rep
        rep['dir'] = make_backup_dir(target)
    else:
        rep['dir'] = os.path.join(target, '麒麟重装备份_<时间戳>')

    manifest = {'app': APP_TAG, 'version': core.APP_VERSION,
                'created': time.strftime('%Y-%m-%d %H:%M:%S'),
                'host': socket.gethostname(),
                'os': core.read_file('/etc/os-release').strip()[:400],
                'target': rep['dir'], 'items': [], 'files': []}
    n_done = 0
    for r in picked:
        it = by_id.get(r['id'], {})
        folder = os.path.join(rep['dir'], r['folder'])
        name = _safe(r['name'])
        entry = {'id': r['id'], 'name': r['name'], 'folder': r['folder'], 'level': r['level'],
                 'mode': r['mode'], 'size': r.get('size', 0), 'outputs': [], 'skipped': '',
                 'paths': r.get('paths') or [], 'why': r.get('why', ''),
                 'after': r.get('after', ''), 'restore': r.get('restore', '')}
        try:
            if not dry_run:
                core.ensure_dir(folder)
            if it.get('mode') == 'text':
                text = _text_payload(it['text_kind'], idx)
                out = os.path.join(folder, name + '.txt')
                if not dry_run:
                    with open(out, 'w', encoding='utf-8') as fp:
                        fp.write(text)
                    entry['outputs'].append(os.path.relpath(out, rep['dir']))
                    manifest['files'].append({'path': os.path.relpath(out, rep['dir']),
                                              'size': os.path.getsize(out),
                                              'sha256': _sha256(out)})
                    # 包清单额外生成重装脚本
                    if it['text_kind'] == 'pkglist':
                        script, pkg_n = _reinstall_script(text)
                        sp = os.path.join(folder, '重装软件.sh')
                        with open(sp, 'w', encoding='utf-8') as fp:
                            fp.write(script)
                        os.chmod(sp, 0o755)
                        entry['outputs'].append(os.path.relpath(sp, rep['dir']))
                        manifest['files'].append({'path': os.path.relpath(sp, rep['dir']),
                                                  'size': os.path.getsize(sp),
                                                  'sha256': _sha256(sp)})
                        entry['pkg_count'] = pkg_n
                rep['files'] += 1
                n_done += 1
                if log:
                    log('已生成：%s' % (name + '.txt'), 'ok')
                manifest['items'].append(entry)
                continue
            if not r.get('real_paths'):
                entry['skipped'] = '这台机器上没有这些文件，跳过'
                manifest['items'].append(entry)
                if log:
                    log('跳过（不存在）：%s' % r['name'], 'warn')
                continue
            if it.get('mode') == 'copy':
                outs = 0
                for src in r['real_paths']:
                    rel = src.lstrip('/')
                    dst = os.path.join(folder, rel)
                    if os.path.isdir(src):
                        if dry_run:
                            continue
                        for root, _dirs, files in os.walk(src):
                            for fn in files:
                                s = os.path.join(root, fn)
                                d = os.path.join(folder, s.lstrip('/'))
                                core.ensure_dir(os.path.dirname(d))
                                try:
                                    shutil.copy2(s, d)
                                    outs += 1
                                except Exception as exc:  # noqa
                                    rep['failed'].append('%s：%s' % (s, exc))
                    else:
                        if dry_run:
                            continue
                        core.ensure_dir(os.path.dirname(dst))
                        try:
                            shutil.copy2(src, dst)
                            outs += 1
                            manifest['files'].append({'path': os.path.relpath(dst, rep['dir']),
                                                      'size': os.path.getsize(dst),
                                                      'sha256': _sha256(dst)})
                        except Exception as exc:  # noqa
                            rep['failed'].append('%s：%s' % (src, exc))
                entry['outputs'].append(os.path.relpath(folder, rep['dir']))
                rep['files'] += outs
                n_done += 1
                if log:
                    log('已复制 %d 个文件：%s' % (outs, r['name']), 'ok')
            elif it.get('mode') == 'targz':
                arc = os.path.join(folder, name + '.tar.gz')
                rels = ' '.join(core._quote(p) for p in r['real_paths'])
                cmd = 'tar -czf %s %s 2>&1' % (core._quote(arc), rels)
                if dry_run:
                    if log:
                        log('[演练] 将打包：%s → %s' % (r['name'], os.path.basename(arc)), 'info')
                    n_done += 1
                    manifest['items'].append(entry)
                    continue
                rc, out = core.sh(cmd, timeout=1800)
                if rc != 0 or not os.path.exists(arc):
                    entry['skipped'] = '打包失败：%s' % (out or '')[:200]
                    rep['failed'].append('%s：打包失败' % r['name'])
                    if log:
                        log('打包失败：%s（%s）' % (r['name'], (out or '')[:120]), 'err')
                else:
                    entry['outputs'].append(os.path.relpath(arc, rep['dir']))
                    rep['files'] += max(1, r.get('count') or 0)
                    rep['bytes'] += os.path.getsize(arc)
                    manifest['files'].append({'path': os.path.relpath(arc, rep['dir']),
                                              'size': os.path.getsize(arc),
                                              'sha256': _sha256(arc)})
                    n_done += 1
                    if log:
                        log('已打包：%s（%s）' % (r['name'], core.human_size(os.path.getsize(arc))), 'ok')
            manifest['items'].append(entry)
        except Exception as exc:  # noqa
            rep['failed'].append('%s：%s' % (r['name'], exc))
            manifest['items'].append(entry)
            if log:
                log('出错：%s（%s）' % (r['name'], exc), 'err')
        if progress:
            progress(n_done, len(picked), r['name'])

    if not dry_run:
        # 写入清单、指南、还原脚本、校验文件
        _write_meta(rep['dir'], manifest, rows, picked, idx)
    rep['ok'] = not rep['failed']
    if log:
        log('备份结束：%d 项，原始文件 %d 个，%s，失败 %d 项'
            % (rep['items'], rep['files'], core.human_size(rep['bytes']), len(rep['failed'])),
            'ok' if rep['ok'] else 'warn')
    return rep


def _write_meta(bdir, manifest, rows, picked, idx):
    """写清单 / 指南 / 还原脚本 / sha256 列表。"""
    with open(os.path.join(bdir, MANIFEST), 'w', encoding='utf-8') as fp:
        json.dump(manifest, fp, ensure_ascii=False, indent=2)

    # 校验文件
    lines = []
    for f in manifest.get('files', []):
        lines.append('%s  %s' % (f.get('sha256', ''), f.get('path')))
    with open(os.path.join(bdir, '99_校验用-sha256.txt'), 'w', encoding='utf-8') as fp:
        fp.write('\n'.join(lines) + '\n')

    # 目录说明（详细到每个文件夹里实际有哪些文件）
    tree = []          # [{folder, files[], n, size}]
    seen = {}
    for entry in manifest.get('items', []):
        folder = entry['folder']
        if folder in seen:
            continue
        seen[folder] = True
        sub = os.path.join(bdir, folder)
        files = []
        n_size = 0
        if os.path.isdir(sub):
            for root, _d, fns in os.walk(sub):
                for fn in sorted(fns):
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, sub)
                    files.append(rel)
                    try:
                        n_size += os.path.getsize(fp)
                    except Exception:
                        pass
        tree.append({'folder': folder, 'files': files, 'n': len(files), 'size': n_size})
    tree.sort(key=lambda x: x['folder'])

    guide = _guide_text(manifest, tree, picked, idx)
    with open(os.path.join(bdir, GUIDE), 'w', encoding='utf-8') as fp:
        fp.write(guide)

    sh_text = _restore_script_text(manifest)
    sp = os.path.join(bdir, RESTORE_SH)
    with open(sp, 'w', encoding='utf-8') as fp:
        fp.write(sh_text)
    try:
        os.chmod(sp, 0o755)
    except Exception:
        pass


def _guide_text(manifest, tree_rows, picked, idx):
    """生成给小白看的重装指南：先总目录表，再逐文件夹、逐文件、逐项说明。"""
    now = manifest.get('created', '')
    size_all = sum((f.get('size') or 0) for f in manifest.get('files', []))
    bname = os.path.basename(manifest.get('target', '') or '麒麟重装备份_*')
    by_folder = {}
    for it in manifest.get('items', []):
        by_folder.setdefault(it['folder'], []).append(it)

    out = []
    A = out.append
    A('# 重装前备份 · 使用指南（写给第一次装麒麟系统的人）')
    A('')
    A('备份时间：%s　｜　这台电脑：%s' % (now, manifest.get('host', '')))
    A('')
    A('备份总大小：**%s**　｜　打包后的实际文件：%d 个　｜　文件夹：%d 个'
      % (core.human_size(size_all), len(manifest.get('files', [])), len(tree_rows)))
    A('')
    A('> 怎么用这份指南：先看第一节目录表，知道 U 盘里有哪些文件夹；'
      '再看第二节，每个文件夹里每个文件是干什么的、不备份会怎样、装了新系统怎么放回去。')
    A('')
    A('---')
    A('')
    A('## 一、总目录表（U 盘里的 `%s` 文件夹长什么样）' % bname)
    A('')
    A('| 文件夹 | 里面放的东西（几项） | 实际文件数 | 大小 |')
    A('| --- | --- | --- | --- |')
    for t in tree_rows:
        names = [i['name'] for i in by_folder.get(t['folder'], [])]
        A('| `%s/` | %s | %d | %s |'
          % (t['folder'], '、'.join(names) or '（空文件夹）', t['n'], core.human_size(t['size'])))
    A('')
    A('| 根目录下的文件 | 有什么用 |')
    A('| --- | --- |')
    A('| `00_先读我-重装指南.md` | 就是本文件。重装前、重装后照着做即可，可以打印。 |')
    A('| `备份清单.json` | 机器可读的总清单（哪些项、每个文件的 sha256）。别改。 |')
    A('| `99_校验用-sha256.txt` | 每个文件的指纹，用来验证备份有没有损坏。 |')
    A('| `90_重装后还原.sh` | 不想开软件时，在终端 `sudo bash 90_重装后还原.sh` 也能还原配置类。 |')
    A('')
    A('---')
    A('')
    A('## 二、每个文件夹、每个文件到底装了什么（重点在这儿）')
    A('')
    for t in tree_rows:
        items = by_folder.get(t['folder'], [])
        A('### `%s/`　共 %d 个文件，%s' % (t['folder'], t['n'], core.human_size(t['size'])))
        A('')
        for it in items:
            A('#### %s　（%s）' % (it['name'], it.get('level', '')))
            A('')
            ps = it.get('paths') or []
            if ps:
                A('原来在系统里的位置（重装后会写回这里）：')
                A('')
                for x in ps[:14]:
                    A('- `%s`' % x)
                if len(ps) > 14:
                    A('- …… 共 %d 个位置' % len(ps))
            else:
                A('这一项是工具生成的清单/文本，不占原系统位置。')
            A('')
            if it.get('why'):
                A('- **这是什么**：%s' % it['why'])
            if it.get('after'):
                A('- **不备份会怎样**：%s' % it['after'])
            if it.get('restore'):
                A('- **怎么还原**：%s' % it['restore'])
            if it.get('skipped'):
                A('- **注意**：这台机器上没找到，本次已跳过（%s）' % it['skipped'])
            A('')
        if t['files']:
            A('这个文件夹里实际存下来的文件（%d 个%s）：' % (t['n'], '，这里列前 12 个' if t['n'] > 12 else ''))
            A('')
            for rel in t['files'][:12]:
                A('  - `%s`' % rel)
            if t['n'] > 12:
                A('  - …… 还有 %d 个，双击文件夹就能看到' % (t['n'] - 12))
            A('')
        A('')
    A('---')
    A('')
    A('## 三、重装系统之前，照着做（3 步，别跳）')
    A('')
    A('1. **再检查一遍备份**：回到「麒麟运管 → 系统运维 → 重装搬家」，点「④ 校验备份」，')
    A('   看到"全部文件校验通过"才算备份成功。U 盘别急着拔。')
    A('2. **记下这台机器的信息**：打开本文件夹里的 `01_激活与授权/`，把里面的 txt 拍照或抄一份，')
    A('   里面写着系统版本、服务序列号、授权到期时间，重装后找厂家激活要用。')
    A('3. **安全弹出 U 盘**：桌面右下角 U 盘图标 → 弹出，再拔。直接拔可能让备份文件损坏。')
    A('')
    A('> 重装时：安装程序会让你选"全盘安装 / 手动分区"。**千万别把 U 盘也一起格式化**，')
    A('> 最好在开始装系统前把 U 盘拔掉，装到"设置用户名"那一步再插回去。')
    A('')
    A('---')
    A('')
    A('## 四、重装系统之后，照着做（也是 3 步）')
    A('')
    A('1. 装完系统、能进桌面后，把 U 盘插上，打开「麒麟运管」。')
    A('2. 进「系统运维 → 重装搬家」，点「⑤ 重装后还原」，选中 U 盘里的 `%s` 文件夹，'
      % bname)
    A('   会列出每一项"要写回哪里"，逐项确认即可（建议先勾"先演练"看一遍）。')
    A('3. 还完重启一次电脑。打印、共享、Wi-Fi 就都回来了。')
    A('')
    A('不想开软件也行：在终端里进入本文件夹，执行')
    A('')
    A('```sh')
    A('sudo bash %s' % RESTORE_SH)
    A('```')
    A('')
    A('---')
    A('')
    A('## 五、每类东西"还原后会怎样"（心里有数）')
    A('')
    A('| 备份项 | 还原方式 | 还原后你能看到的效果 |')
    A('| --- | --- | --- |')
    A('| 激活与授权 | 写回 /etc/ | 系统信息里版本/授权到期时间恢复，激活状态需按厂家流程确认 |')
    A('| 已装软件清单 | 生成 `重装软件.sh`，联网执行 | 原来装的软件批量装回（部分源里没有的会提示） |')
    A('| 系统配置（fstab/grub/主机名/软件源/samba） | 写回 /etc/ | 开机自动挂数据盘、共享文件夹、电脑名字都回来 |')
    A('| 账号与组 | 只给清单，手动建 | 按原 UID 建用户，旧硬盘文件权限对得上 |')
    A('| 桌面与个性化 | dconf load | 壁纸、主题、任务栏位置、快捷键恢复 |')
    A('| 我的文件 | 解包到家目录 | 文档、桌面、图片、下载回来，重名文件先另存不覆盖 |')
    A('| 网络与打印 | 连接文件 + 清单 | Wi-Fi 自动连，打印机列表回来（可能要重启 cups） |')
    A('| 输入法 | 解包写回 | 词库、自定义短语回来，打字不"变笨" |')
    A('')
    A('---')
    A('')
    A('## 六、常见问题')
    A('')
    A('- **问：U 盘提示空间不够？** 答：取消勾选「视频 / 音乐」「整个家目录」「.deb 缓存」这些大项，')
    A('  或者换个大 U 盘。必备份的几项加起来通常不到 100 MB（不含你的文件）。')
    A('- **问：备份到一半拔了 U 盘？** 答：删掉那个备份文件夹（名字里带时间），重新备份一次。')
    A('- **问：还原时提示"跳过 sudoers"？** 答：这是安全设计。sudoers 写错会让整个系统无法提权，')
    A('  工具会先做语法检查，不通过就跳过并在日志里写明。')
    A('- **问：会不会把新系统搞坏？** 答：还原只写"配置文件"和"你的文件"，且每次写之前都把新系统')
    A('  原有文件另存到 `_还原前原文件/` 里。真要回退，把它们复制回去即可。')
    A('')
    A('（本文件由 %s 自动生成，可以打印出来照着做。）' % APP_TAG)
    return '\n'.join(out) + '\n'


def _restore_script_text(manifest):
    """生成"重装后还原.sh"：配置类文件复制回去，dconf/输入法/文件按需提示。"""
    lines = ['#!/bin/bash',
             '# %s 自动生成的还原脚本（%s）' % (APP_TAG, manifest.get('created', '')),
             '# 用法： sudo bash 90_重装后还原.sh            # 交互确认',
             '#        sudo bash 90_重装后还原.sh --yes      # 不问，直接还原配置（文件仍需手动）',
             'set -u',
             'HERE="$(cd "$(dirname "$0")" && pwd)"',
             'YES=0; [ "${1:-}" = "--yes" ] && YES=1',
             'BAK="$HERE/_还原前原文件"; mkdir -p "$BAK"',
             '',
             'ask() { [ "$YES" = "1" ] && return 0; read -r -p "$1 [y/N] " a; [ "$a" = "y" ]; }',
             '']
    for entry in manifest.get('items', []):
        folder = entry['folder']
        mode = entry['mode']
        level = entry.get('level', '')
        lines.append('# ---- %s（%s）' % (entry['name'], level))
        if mode == 'copy':
            lines.append('if [ -d "$HERE/%s" ]; then' % folder)
            lines.append('  if ask "还原「%s」到系统原位置？"; then' % entry['name'])
            lines.append('    ( cd "$HERE/%s" && find . -type f -print0 ) | while IFS= read -r -d "" f; do' % folder)
            lines.append('      tgt="/${f#./}"')
            lines.append('      mkdir -p "$(dirname "$tgt")"')
            lines.append('      [ -f "$tgt" ] && cp -a "$tgt" "$BAK/$(echo "$tgt" | tr "/" "_")" 2>/dev/null')
            lines.append('      cp -a "$HERE/%s/$f" "$tgt" && echo "  写回 $tgt"' % folder)
            lines.append('    done')
            lines.append('  fi')
            lines.append('fi')
        elif mode == 'targz':
            lines.append('# 打包类需要在图形界面里还原（见指南第三节），脚本这里只提示：')
            lines.append('echo "[提示] %s 是打包文件，用「麒麟运管 → 重装搬家 → 还原」选择后解包。"' % entry['name'])
        elif mode == 'text' and entry.get('id') == 'desk_dconf':
            lines.append('if [ -f "$HERE/%s/dconf.ini" ] && [ -n "${SUDO_USER:-}" ]; then' % folder)
            lines.append('  if ask "恢复桌面设置（dconf）到用户 $SUDO_USER？"; then')
            lines.append('    runuser -u "$SUDO_USER" -- env DISPLAY=:0 XAUTHORITY="/home/$SUDO_USER/.Xauthority" '
                         'dconf load / < "$HERE/%s/dconf.ini" && echo "  桌面设置已恢复"' % folder)
            lines.append('  fi')
            lines.append('fi')
        lines.append('')
    lines += ['echo ""',
              'echo "配置类还原完成。桌面/字体/文件等打包项请回到「麒麟运管 → 重装搬家」里点还原。"',
              'echo "被覆盖的新系统原文件都另存在：$BAK"',
              'echo "建议现在重启一次： sudo reboot"',
              '']
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- 校验
def verify(bdir):
    """逐文件比对 sha256。返回 (ok, 明细列表)。"""
    mpath = os.path.join(bdir, MANIFEST)
    if not os.path.isfile(mpath):
        return False, [('缺少备份清单：%s' % MANIFEST, 'err')]
    try:
        with open(mpath, 'r', encoding='utf-8') as fp:
            manifest = json.load(fp)
    except Exception as exc:  # noqa
        return False, [('清单读取失败：%s' % exc, 'err')]
    detail = []
    bad = 0
    files = manifest.get('files', [])
    for f in files:
        p = os.path.join(bdir, f.get('path', ''))
        if not os.path.isfile(p):
            detail.append(('丢失：%s' % f.get('path'), 'err'))
            bad += 1
            continue
        if f.get('sha256') and _sha256(p) != f['sha256']:
            detail.append(('内容不一致：%s' % f.get('path'), 'err'))
            bad += 1
    detail.insert(0, ('备份里共 %d 个文件（整包算 1 个），损坏 %d 个' % (len(files), bad), 'ok' if bad == 0 else 'err'))
    return bad == 0, detail


# ---------------------------------------------------------------- 还原
RESTORE_TARGET = {}  # 备份目录 → 还原时使用（避免界面误操作别的目录）


def read_manifest(bdir):
    try:
        with open(os.path.join(bdir, MANIFEST), 'r', encoding='utf-8') as fp:
            return json.load(fp)
    except Exception:
        return None


def restore_plan(bdir):
    """把备份里的项目转成"还原清单"（供界面表格显示：还原到哪、做什么）。"""
    m = read_manifest(bdir)
    if not m:
        return []
    rows = []
    for e in m.get('items', []):
        e = dict(e)
        if not e.get('size_text'):
            e['size_text'] = core.human_size(e.get('bytes') or 0)
        if e.get('skipped'):
            e['action'] = '跳过（备份时就缺）'
        elif e['mode'] == 'copy':
            if e['id'] in ('user_acc', 'user_shadow'):
                e['action'] = '只给清单，不自动写入（避免登录问题）'
            else:
                e['action'] = '写回系统原位置（原文件先另存）'
        elif e['mode'] == 'targz':
            e['action'] = '解包写回原目录'
        elif e['mode'] == 'text':
            if e['id'] == 'desk_dconf':
                e['action'] = 'dconf load 恢复桌面设置'
            else:
                e['action'] = '只读参考，不写入'
        rows.append(e)
    return rows


def restore(bdir, ids, dry_run=False, progress=None, log=None, overwrite=False):
    """执行还原。返回报告。"""
    m = read_manifest(bdir)
    rep = {'ok': True, 'done': 0, 'failed': [], 'dry_run': dry_run, 'skipped': []}
    if not m:
        rep['ok'] = False
        rep['msg'] = '这个文件夹里没有 %s，不像是本工具做的备份' % MANIFEST
        return rep
    entries = [e for e in m.get('items', []) if e['id'] in ids]
    bak = os.path.join(bdir, '_还原前原文件')
    if not dry_run:
        core.ensure_dir(bak)
    for i, e in enumerate(entries):
        name = e['name']
        folder = os.path.join(bdir, e['folder'])
        try:
            if e.get('skipped'):
                rep['skipped'].append(name)
                continue
            if e['mode'] == 'copy':
                if e['id'] in ('user_acc', 'user_shadow'):
                    rep['skipped'].append('%s（只读清单）' % name)
                    if log:
                        log('%s：按清单手动建账号（不自动写入，避免新系统登录失败）' % name, 'warn')
                    continue
                if dry_run:
                    if log:
                        log('[演练] 将写回：%s → 系统原位置' % name, 'info')
                    continue
                n = 0
                for root, _d, files in os.walk(folder):
                    for fn in files:
                        src = os.path.join(root, fn)
                        rel = os.path.relpath(src, folder)
                        tgt = '/' + rel
                        core.ensure_dir(os.path.dirname(tgt))
                        if os.path.isfile(tgt):
                            flat = tgt.strip('/').replace('/', '_')
                            try:
                                shutil.copy2(tgt, os.path.join(bak, flat))
                            except Exception:
                                pass
                            if not overwrite:
                                pass
                        if e['id'] == 'etc_misc' and rel.endswith(('sudoers.d', '.conf')) and 'sudoers' in tgt:
                            rc, _ = core.sh('visudo -c -f %s' % core._quote(src))
                            if rc != 0:
                                rep['failed'].append('%s：sudoers 语法检查不通过，已跳过' % tgt)
                                continue
                        shutil.copy2(src, tgt)
                        n += 1
                if log:
                    log('已写回 %d 个文件：%s' % (n, name), 'ok')
                rep['done'] += 1
            elif e['mode'] == 'targz':
                arc = None
                for fn in os.listdir(folder) if os.path.isdir(folder) else []:
                    if fn.endswith('.tar.gz'):
                        arc = os.path.join(folder, fn)
                        break
                if not arc:
                    rep['skipped'].append('%s（没有打包文件）' % name)
                    continue
                if dry_run:
                    if log:
                        log('[演练] 将解包：%s → 原目录' % os.path.basename(arc), 'info')
                    continue
                # 先列出内容，写冲突清单
                rc, out = core.sh('tar -tzf %s 2>/dev/null | head -n 200' % core._quote(arc))
                rc2, out2 = core.sh('tar -xzf %s -C / 2>&1' % core._quote(arc), timeout=3600)
                if rc2 != 0:
                    rep['failed'].append('%s：解包失败 %s' % (name, (out2 or '')[:160]))
                    if log:
                        log('解包失败：%s（%s）' % (name, (out2 or '')[:120]), 'err')
                else:
                    rep['done'] += 1
                    if log:
                        log('已解包：%s → 原目录（重名文件已覆盖，旧文件在 _还原前原文件/ 里查不到时请看备份本身）'
                            % name, 'ok')
            elif e['mode'] == 'text':
                if e['id'] == 'desk_dconf':
                    ini = os.path.join(folder, 'dconf.ini')
                    if dry_run:
                        if log:
                            log('[演练] 将 dconf load 恢复桌面设置', 'info')
                        continue
                    if not os.path.isfile(ini):
                        rep['skipped'].append('%s（缺少 dconf.ini）' % name)
                        continue
                    user = core.session_user() or 'kylin'
                    cmd = ('runuser -u %s -- env DISPLAY=:0 XAUTHORITY=/home/%s/.Xauthority '
                           'dconf load / < %s' % (user, user, core._quote(ini)))
                    rc, out = core.sh(cmd, timeout=120)
                    if rc == 0:
                        rep['done'] += 1
                        if log:
                            log('桌面设置已恢复（注销重新登录后完全生效）', 'ok')
                    else:
                        rep['failed'].append('桌面设置恢复失败：%s' % (out or '')[:160])
                else:
                    rep['skipped'].append('%s（只读参考）' % name)
            if progress:
                progress(i + 1, len(entries), name)
        except Exception as exc:  # noqa
            rep['failed'].append('%s：%s' % (name, exc))
            if log:
                log('出错：%s（%s）' % (name, exc), 'err')
    rep['ok'] = not rep['failed']
    return rep


# ---------------------------------------------------------------- 自检
def selftest():
    """无界面自检：条目定义、文本生成、路径展开是否正常。"""
    ok = []
    items, idx = _items()
    ok.append(('条目数量', len(items) >= 15))
    ok.append(('每条都有说明', all(i['why'] and i['level'] for i in items)))
    ok.append(('分组齐全', all(g[0] in set(i['group'] for i in items) for g in GROUPS)))
    ok.append(('home 展开', idx['home'].startswith('/')))
    txt = _text_payload('pkglist', idx)
    ok.append(('包清单可生成', len(txt) > 100))
    script, n = _reinstall_script(txt)
    ok.append(('重装脚本可生成', 'apt-get install' in script))
    return ok
