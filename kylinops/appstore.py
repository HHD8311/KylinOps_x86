# -*- coding: utf-8 -*-
"""应用商店修复后端：诊断并修复银河麒麟「软件商店」（kylin-software-center）。

覆盖：
  - 软件包完整性（kylin-software-center / 插件 / kylin-software-properties）
  - 进程、桌面入口与可执行权限
  - APT/dpkg 锁、半安装包与损坏依赖
  - 软件源配置、DNS/TCP 连通性与 apt-get update 结果
  - 软件商店缓存、配置、数据库与属主
  - 商店日志（用户日志与插件日志）
  - 运行库依赖（ldd）与系统激活状态（只读）
修复动作（需调用方二次确认）：清理缓存、修复依赖、重启商店、修复权限/桌面入口、
修复软件源（先备份）、重装商店包或离线安装 .deb。所有写动作都会写操作审计。
"""

import configparser
import glob
import gzip
import os
import platform
import re
import shutil
import socket
import time
from urllib.parse import urlparse

from . import core

PKGS = [
    'kylin-software-center',
    'kylin-software-center-plugin-expand',
    'kylin-software-center-plugin-preprocessing',
    'kylin-software-center-plugin-synchrodata',
    'kylin-software-properties',
]
MAIN_EXE = '/usr/bin/kylin-software-center'
PROP_EXE = '/usr/bin/kylin-software-properties-service'
DESKTOP_FILE = '/usr/share/applications/kylin-software-center.desktop'
SOURCES_LIST = '/etc/apt/sources.list'
SOURCES_DIR = '/etc/apt/sources.list.d'
SOURCES_RESTORE_BAK = '/etc/apt/sources.list.kylinops-restore.bak'
LOCK_PATHS = ['/var/lib/dpkg/lock-frontend', '/var/lib/dpkg/lock',
              '/var/cache/apt/archives/lock']
CACHE_SUBDIRS = ['ads', 'coverimage', 'icons', 'imagecode', 'new_arrivals',
                 'previewImage', 'wget_down', 'log']


def _now():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def _backup_root():
    return os.path.join(core.BACKUP_DIR, 'appstore')


def _res(ok, summary, detail='', text='', **extra):
    data = {'ok': bool(ok), 'summary': summary, 'detail': detail, 'text': text or summary}
    data.update(extra)
    return data


def _human_bytes(n):
    try:
        return core.human_size(float(n))
    except Exception:
        return '-'


# ---------------------------------------------------------------- 目标用户与路径
def target_user(user=None):
    if user:
        return user
    name = core.session_user()
    if name:
        return name
    try:
        import pwd
        return pwd.getpwuid(1000).pw_name
    except Exception:
        return 'kylin'


def user_paths(user=None):
    user = target_user(user)
    home = core.user_home(user)
    cache = os.path.join(home, '.cache', 'uksc')
    logdir = os.path.join(home, '.log')
    return {
        'user': user,
        'home': home,
        'cache': cache,
        'conf': os.path.join(cache, 'kylin-software-center.conf'),
        'conf_legacy': os.path.join(cache, 'kylin-software-center.conf'),
        'sys_conf': '/usr/share/kylin-software-center/kylin-software-center.conf',
        'log_dir': os.path.join(cache, 'log'),
        'synchro_log': os.path.join(logdir, 'kylin-software-center-plugin-synchrodata.log'),
        'preproc_log': os.path.join(cache, 'log', 'kylin-software-center-plugin-preprocessing-error.log'),
        'lock': os.path.join(cache, 'kylin-software-center.lock'),
        'logdir_home': logdir,
    }


# ---------------------------------------------------------------- 1. 软件包完整性
def parse_pkg_status(text, expected=None):
    expected = list(expected or PKGS)
    found = {}
    for line in (text or '').splitlines():
        line = line.strip()
        if not line or '|' not in line:
            continue
        parts = line.split('|')
        if len(parts) < 3:
            continue
        name, ver, status = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if not name:
            continue
        found[name] = {'name': name, 'version': ver, 'status': status,
                       'installed': status == 'install ok installed',
                       'ok': status == 'install ok installed'}
    pkgs = []
    for name in expected:
        pkgs.append(found.get(name) or {
            'name': name, 'version': '', 'status': '未安装',
            'installed': False, 'ok': False})
    missing = [p['name'] for p in pkgs if not p['installed'] and not p['version']]
    broken = [p['name'] for p in pkgs if not p['ok'] and p['name'] not in missing]
    return {'packages': pkgs, 'missing': missing, 'broken': broken,
            'ok': not missing and not broken,
            'installed_count': len(pkgs) - len(missing) - len(broken)}


def pkg_status():
    fmt = '${Package}|${Version}|${Status}\\n'
    cmd = "dpkg-query -W -f='%s' %s" % (fmt, ' '.join(PKGS))
    rc, out = core.sh(cmd, timeout=20)
    res = parse_pkg_status(out)
    main = [p for p in res['packages'] if p['name'] == 'kylin-software-center'][0]
    if res['ok']:
        res['summary'] = '%d/%d 个软件商店相关包完整（主程序 %s）' % (
            res['installed_count'], len(PKGS), main.get('version') or '—')
    elif res['missing']:
        res['summary'] = '缺少软件包：%s' % '、'.join(res['missing'])
    else:
        res['summary'] = '软件包状态异常：%s' % '、'.join(res['broken'])
    res['rc'] = rc
    return res


# ---------------------------------------------------------------- 2. 进程与入口
_PROC_PATTERNS = [
    ('main', '商店主程序', re.compile(r'(?:^|[\s/])kylin-software-center(?:\s|$)')),
    ('prop', '属性服务', re.compile(r'(?:^|[\s/])kylin-software-properties-service(?:\s|$)')),
    ('preproc', '预处理插件', re.compile(r'plugin-preprocessing')),
    ('sync', '同步插件', re.compile(r'plugin-synchrodata')),
]


def parse_processes(ps_text):
    rows = []
    for line in (ps_text or '').splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        rows.append((parts[0], parts[1], parts[2]))
    items = []
    for key, label, pat in _PROC_PATTERNS:
        hits = [(pid, user, args) for pid, user, args in rows if pat.search(args)]
        items.append({'key': key, 'label': label, 'running': bool(hits),
                      'pids': [h[0] for h in hits],
                      'users': sorted(set(h[1] for h in hits)),
                      'count': len(hits)})
    by_key = dict((i['key'], i) for i in items)
    req_ok = by_key['prop']['running'] and by_key['preproc']['running']
    return {'items': items, 'by_key': by_key,
            'ok': req_ok,
            'main_running': by_key['main']['running'],
            'summary': _proc_summary(by_key)}


def _proc_summary(by_key):
    parts = []
    for key, label in (('main', '主程序'), ('prop', '属性服务'),
                       ('preproc', '预处理插件'), ('sync', '同步插件')):
        it = by_key.get(key, {})
        parts.append('%s%s' % (label, '运行中' if it.get('running') else '未运行'))
    return '；'.join(parts)


def process_status():
    rc, out = core.sh('ps -eo pid=,user=,args=', timeout=10)
    return parse_processes(out)


def _parse_desktop(path):
    info = {'path': path, 'exists': os.path.isfile(path), 'exec': '',
            'target': '', 'target_exists': False, 'target_executable': False,
            'issues': []}
    if not info['exists']:
        info['issues'].append('桌面文件不存在：%s' % path)
        return info
    text = core.read_file(path)
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('Exec='):
            info['exec'] = line[5:].strip()
            break
    if not info['exec']:
        info['issues'].append('桌面文件缺少 Exec= 行')
        return info
    target = info['exec'].split()[0].strip('"\'')
    info['target'] = target
    info['target_exists'] = os.path.isfile(target)
    if info['target_exists']:
        info['target_executable'] = bool(os.stat(target).st_mode & 0o111)
    if not info['target_exists']:
        info['issues'].append('桌面入口指向的程序不存在：%s' % target)
    elif not info['target_executable']:
        info['issues'].append('桌面入口指向的程序没有执行权限：%s' % target)
    return info


def check_files(main_exe=MAIN_EXE, prop_exe=PROP_EXE, desktop=DESKTOP_FILE):
    def one(path):
        exists = os.path.isfile(path)
        executable = bool(exists and (os.stat(path).st_mode & 0o111))
        return {'path': path, 'exists': exists, 'executable': executable,
                'size': os.path.getsize(path) if exists else 0}
    main = one(main_exe)
    prop = one(prop_exe)
    desk = _parse_desktop(desktop)
    issues = list(desk['issues'])
    if not main['exists']:
        issues.insert(0, '商店主程序不存在：%s' % main_exe)
    elif not main['executable']:
        issues.insert(0, '商店主程序没有执行权限：%s' % main_exe)
    if not prop['exists']:
        issues.append('属性服务程序不存在：%s' % prop_exe)
    elif not prop['executable']:
        issues.append('属性服务程序没有执行权限：%s' % prop_exe)
    ok = not issues
    if ok:
        summary = '主程序、属性服务、桌面入口均正常（Exec=%s）' % desk['exec']
    else:
        summary = '；'.join(issues[:2])
    return {'ok': ok, 'main': main, 'prop': prop, 'desktop': desk,
            'issues': issues, 'summary': summary}


# ---------------------------------------------------------------- 3. APT/dpkg 状态
def lock_status(paths=None, fuser_results=None):
    """fuser_results 仅用于测试：{path: (rc, out)}；为空时逐个锁文件实际检测。"""
    paths = list(paths or LOCK_PATHS)
    results = fuser_results
    if results is None:
        results = {}
        if not core.has('fuser'):
            return {'ok': True, 'unknown': True, 'locks': [], 'held': [],
                    'summary': '系统没有 fuser，无法检测锁占用'}
        for p in paths:
            rc, out = core.sh('fuser %s 2>/dev/null' % _q(p), timeout=10)
            results[p] = (rc, out)
    locks = []
    held = []
    pids = []
    for p in paths:
        rc, out = results.get(p, (1, ''))
        is_held = (rc == 0)
        locks.append({'path': p, 'exists': os.path.exists(p), 'held': is_held})
        if is_held:
            held.append(p)
            for x in re.findall(r'\b\d+\b', out or ''):
                if x not in pids:
                    pids.append(x)
    if held:
        summary = 'APT/dpkg 锁被占用（%s）：%s' % (
            ('PID ' + '、'.join(pids)) if pids else '占用进程未知',
            '、'.join(os.path.basename(p) for p in held))
    else:
        summary = 'APT/dpkg 锁空闲，无其它包管理进程占用'
    return {'ok': not held, 'locks': locks, 'held': held, 'pids': pids, 'summary': summary}


def dpkg_audit():
    rc, out = core.sh('dpkg --audit 2>&1', timeout=30)
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    ok = (rc == 0 and not lines)
    return {'ok': ok, 'rc': rc, 'lines': lines, 'output': out.strip(),
            'summary': 'dpkg 状态正常，无半安装/未配置包' if ok else
                       'dpkg 发现异常包：%s' % (lines[0][:80] if lines else 'audit rc=%d' % rc)}


def apt_check():
    rc, out = core.sh('apt-get check 2>&1', timeout=40)
    tail = '\n'.join(out.strip().splitlines()[-6:])
    ok = (rc == 0)
    return {'ok': ok, 'rc': rc, 'output': out.strip(), 'tail': tail,
            'summary': 'apt 依赖关系完整' if ok else 'apt 依赖检查未通过（rc=%d）' % rc}


# ---------------------------------------------------------------- 4. 软件源与网络
def parse_sources_text(text):
    entries = []
    bad = []
    for no, raw in enumerate((text or '').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        if parts[0] not in ('deb', 'deb-src') or len(parts) < 3:
            bad.append({'line': no, 'text': line, 'reason': '格式应为：deb URI 套件 组件...'})
            continue
        uri = parts[1]
        if not re.match(r'^(https?|ftp)://', uri) and not uri.startswith(
                ('file:/', 'cdrom:', 'copy:', 'mirror+')):
            bad.append({'line': no, 'text': line, 'reason': '不支持的 URI 协议'})
            continue
        entries.append({'type': parts[0], 'uri': uri, 'suite': parts[2],
                        'components': parts[3:], 'line': no})
    return entries, bad


def sources_status(file_texts=None):
    files = []
    if file_texts is None:
        cats = [SOURCES_LIST] + sorted(glob.glob(os.path.join(SOURCES_DIR, '*.list')))
        file_texts = []
        for path in cats:
            if os.path.isfile(path):
                file_texts.append((path, core.read_file(path)))
    entries = []
    bad = []
    for path, text in file_texts:
        e, b = parse_sources_text(text)
        files.append({'path': path, 'valid': len(e), 'bad': len(b),
                      'size': os.path.getsize(path) if os.path.exists(path) else len(text)})
        for item in e:
            item = dict(item)
            item['file'] = path
            entries.append(item)
        for item in b:
            item = dict(item)
            item['file'] = path
            bad.append(item)
    ok = bool(entries) and not bad
    if not entries:
        summary = '未找到有效的软件源配置（sources.list / sources.list.d）'
    elif bad:
        summary = '%d 条软件源可用，但发现 %d 条格式错误' % (len(entries), len(bad))
    else:
        summary = '%d 个源文件、%d 条有效软件源，格式正常' % (len(files), len(entries))
    return {'ok': ok, 'files': files, 'entries': entries, 'bad': bad,
            'summary': summary}


def source_hosts(entries):
    hosts = []
    for e in entries:
        try:
            p = urlparse(e.get('uri', ''))
            host = p.hostname
            port = p.port or (443 if p.scheme == 'https' else 80)
        except Exception:
            continue
        if host and host not in [h[0] for h in hosts]:
            hosts.append((host, port))
    return hosts[:4]


def check_network(hosts=None):
    hosts = list(hosts or [])
    items = []
    for host, port in hosts:
        dns_ok = False
        tcp_ok = False
        try:
            infos = socket.getaddrinfo(host, port)
            dns_ok = bool(infos)
        except Exception:
            dns_ok = False
        if dns_ok:
            try:
                s = socket.create_connection((host, port), timeout=3)
                tcp_ok = True
                s.close()
            except Exception:
                tcp_ok = False
        items.append({'host': host, 'port': port, 'dns_ok': dns_ok, 'tcp_ok': tcp_ok})
    ok = all(i['dns_ok'] and i['tcp_ok'] for i in items) if items else True
    if not items:
        summary = '仅配置了本地源，无需检测外网连通性'
    elif ok:
        summary = '软件源域名解析与 TCP 连接正常（%s）' % '、'.join(
            '%s:%d' % (i['host'], i['port']) for i in items)
    else:
        bad = ['%s（%s）' % (i['host'], '域名解析失败' if not i['dns_ok'] else 'TCP 连接失败')
               for i in items if not (i['dns_ok'] and i['tcp_ok'])]
        summary = '软件源网络不可达：%s' % '、'.join(bad)
    return {'ok': ok, 'items': items, 'summary': summary}


def _extract_apt_issues(out):
    errors = []
    warnings = []
    for raw in (out or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if line.startswith(('E:', 'Err:')) or any(k in low for k in (
                'failed to fetch', 'could not resolve', 'temporary failure',
                'no_pubkey', 'could not get lock', '无法下载', '没有 release 文件',
                '不能获得锁', '仓库“')) and '忽略' not in line and 'ignoring' not in low:
            if line not in errors:
                errors.append(line[:220])
        elif line.startswith('W:') or low.startswith('warning:') or 'gpg' in low:
            if line not in warnings:
                warnings.append(line[:220])
    return errors[:8], warnings[:6]


def apt_update_check(timeout=35):
    cmd = ('apt-get update -o Acquire::http::Timeout=5 -o Acquire::https::Timeout=5 '
           '-o Acquire::Retries=0')
    rc, out = core.sh(cmd, timeout=timeout)
    errors, warnings = _extract_apt_issues(out)
    ok = (rc == 0)
    if rc == 124:
        summary = 'apt-get update 超时（%d 秒），可能网络慢或源不可达' % timeout
    elif ok and not errors:
        summary = 'apt-get update 成功%s' % ('（有 %d 条告警）' % len(warnings) if warnings else '')
    elif ok:
        summary = 'apt-get update 返回成功，但输出中有 %d 条错误/告警' % len(errors)
    else:
        summary = 'apt-get update 失败（rc=%d）：%s' % (rc, errors[0][:90] if errors else '未知原因')
    tail = '\n'.join(out.strip().splitlines()[-12:])
    return {'ok': ok, 'rc': rc, 'errors': errors, 'warnings': warnings,
            'output_tail': tail, 'summary': summary}


# ---------------------------------------------------------------- 5. 缓存与配置
def _dir_size(path):
    total = 0
    for base, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(base, fn))
            except Exception:
                pass
    return total


def _dir_stats(path):
    files = 0
    dirs = 0
    for _base, dnames, fnames in os.walk(path):
        dirs += len(dnames)
        files += len(fnames)
    return files, dirs


def cache_status(user=None):
    paths = user_paths(user)
    user = paths['user']
    uid = core.user_uid(user)
    cache = paths['cache']
    exists = os.path.isdir(cache)
    issues = []
    info = []
    size = 0
    file_count = 0
    if exists:
        size = _dir_size(cache)
        file_count, _ = _dir_stats(cache)
        # 属主检查：只统计顶层关键项，避免大目录全量 stat
        bad_owner = []
        try:
            for name in os.listdir(cache):
                p = os.path.join(cache, name)
                try:
                    st = os.stat(p)
                except Exception:
                    continue
                if st.st_uid != uid:
                    bad_owner.append(name)
        except Exception:
            pass
        if bad_owner:
            issues.append('缓存目录有 %d 项不属于用户 %s（可能曾用 root 启动过软件商店）：%s' % (
                len(bad_owner), user, '、'.join(bad_owner[:4])))
        info.append('软件商店缓存 %s（%d 个文件）' % (_human_bytes(size), file_count))
    else:
        info.append('软件商店缓存目录尚未生成（首次打开软件商店后创建）')

    conf_path = paths['conf'] if os.path.isfile(paths['conf']) else paths['sys_conf']
    conf_ok = True
    conf_error = ''
    conf_sections = 0
    if os.path.isfile(conf_path):
        cp = configparser.RawConfigParser(strict=False)
        try:
            cp.read(conf_path, encoding='utf-8')
            conf_sections = len(cp.sections())
            if conf_sections == 0:
                conf_ok = False
                conf_error = '配置文件没有任何有效配置段'
        except Exception as exc:
            conf_ok = False
            conf_error = str(exc)[:120]
    else:
        conf_ok = False
        conf_error = '未找到软件商店配置文件（%s）' % conf_path
    if not conf_ok:
        issues.append('配置文件异常：%s' % conf_error)

    dbs = []
    for name in ('uksc.db', 'uksc_pre.db', 'localDataInfomation.db'):
        p = os.path.join(cache, name)
        d = {'name': name, 'exists': os.path.isfile(p),
             'size': os.path.getsize(p) if os.path.isfile(p) else 0}
        d['ok'] = d['exists'] and d['size'] > 0
        dbs.append(d)
        if d['exists'] and d['size'] == 0:
            issues.append('缓存数据库为空文件：%s' % name)
    db_bad = [d['name'] for d in dbs if not d['ok']]
    if db_bad and not any('数据库' in x for x in issues):
        info.append('部分缓存数据库未生成：%s' % '、'.join(db_bad))

    # apt 缓存
    apt_size = _dir_size('/var/cache/apt/archives')
    deb_count = len(glob.glob('/var/cache/apt/archives/*.deb'))
    info.append('APT 下载缓存 %s（%d 个 .deb）' % (_human_bytes(apt_size), deb_count))
    if not exists and not conf_ok:
        pass
    ok = not issues
    summary = '配置可读（%d 个配置段）；%s' % (conf_sections, '；'.join(info[:2]))
    if issues:
        summary = '；'.join(issues[:2])
    return {'ok': ok, 'exists': exists, 'size': size, 'file_count': file_count,
            'conf_path': conf_path, 'conf_ok': conf_ok, 'conf_sections': conf_sections,
            'dbs': dbs, 'issues': issues, 'apt_cache_size': apt_size,
            'deb_count': deb_count, 'info': info, 'summary': summary,
            'user': user, 'paths': paths}


# ---------------------------------------------------------------- 6. 日志
_BENIGN_LOG = (
    'the cache has no package named',
    'ssl_in_init',
    '404 203',
    'error transferring https://api-cdn',
    'downimgfromurl',
    'qsqldatabaseprivate::adddatabase: duplicate connection',
    'qsettings::endgroup: no matching begingroup',
)
_SEVERE_LOG = ('segfault', 'crash', 'core dumped', 'traceback', 'cannot open display',
               'permission denied', '无法启动', '损坏', 'no such file or directory')


def parse_log_lines(text, limit=10):
    hits = []
    severe = 0
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if not any(k in low for k in ('error', 'fail', 'crash', 'segfault', 'exception',
                                      'traceback', 'denied', 'cannot', '无法', '错误', '失败')):
            continue
        if any(b in low for b in _BENIGN_LOG):
            continue
        if any(s in low for s in _SEVERE_LOG):
            severe += 1
        hits.append(line[:240])
        if len(hits) > 400:
            hits = hits[-200:]
    return {'hits': hits[-limit:], 'count': len(hits), 'severe': severe}


def _tail_text(path, max_bytes=200000):
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as fp:
            if size > max_bytes:
                fp.seek(size - max_bytes)
            raw = fp.read()
        if path.endswith('.gz'):
            raw = gzip.decompress(raw)
        return raw.decode('utf-8', 'replace')
    except Exception:
        return ''


def collect_logs(user=None, max_lines=10):
    paths = user_paths(user)
    candidates = []
    candidates += sorted(glob.glob(os.path.join(paths['logdir_home'],
                                                'kylin-software-center*.log')))
    candidates += sorted(glob.glob(os.path.join(paths['log_dir'], '*.log')))
    files = []
    all_hits = []
    total = 0
    severe = 0
    seen = set()
    for p in candidates:
        if not os.path.isfile(p) or p in seen:
            continue
        seen.add(p)
        text = _tail_text(p)
        parsed = parse_log_lines(text, limit=30)
        files.append({'path': p, 'size': os.path.getsize(p),
                      'hits': parsed['count'], 'severe': parsed['severe']})
        total += parsed['count']
        severe += parsed['severe']
        all_hits.extend(parsed['hits'])
    recent = all_hits[-max_lines:]
    if not files:
        summary = '未找到软件商店日志（用户尚未打开过商店或日志已轮转）'
        level = 'info'
    elif severe:
        summary = '日志累计 %d 条可疑错误（其中 %d 条严重），最近：%s' % (
            total, severe, recent[-1][:100] if recent else '—')
        level = 'warn'
    elif total:
        summary = '日志累计 %d 条普通错误（已过滤缓存包名缺失等已知噪声），最近：%s' % (
            total, recent[-1][:100] if recent else '—')
        level = 'info'
    else:
        summary = '检查 %d 个日志文件，未发现错误关键字' % len(files)
        level = 'ok'
    return {'ok': severe == 0, 'level': level, 'files': files, 'total': total,
            'severe': severe, 'recent': recent, 'summary': summary}


# ---------------------------------------------------------------- 7. 依赖与激活
def deps_status(exes=None):
    exes = list(exes or [MAIN_EXE, PROP_EXE])
    items = []
    missing = []
    for exe in exes:
        if not os.path.isfile(exe):
            items.append({'exe': exe, 'exists': False, 'missing': ['程序文件不存在']})
            missing.append('%s（文件不存在）' % os.path.basename(exe))
            continue
        rc, out = core.sh('ldd %s 2>&1' % _q(exe), timeout=15)
        bad = [l.strip() for l in out.splitlines() if 'not found' in l]
        if rc != 0 and not bad:
            bad = [l.strip() for l in out.splitlines()[:2] if l.strip()]
        items.append({'exe': exe, 'exists': True, 'missing': bad, 'rc': rc})
        for b in bad:
            if b not in missing:
                missing.append(b)
    ok = not missing
    summary = '主程序与属性服务的动态库依赖完整' if ok else '发现缺失依赖：%s' % '；'.join(missing[:2])
    return {'ok': ok, 'items': items, 'missing': missing, 'summary': summary}


def activation_status():
    if not core.has('kylin_activation_check'):
        return {'ok': True, 'level': 'info', 'lines': [],
                'summary': '未检测到 kylin_activation_check（可能为定制系统），跳过激活检查'}
    rc, out = core.sh('timeout 6 kylin_activation_check --help 2>&1', timeout=10)
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    meaningful = [l for l in lines if ('激活' in l or '到期' in l or '授权' in l)]
    if not meaningful:
        meaningful = lines[:3]
    active = any(('已激活' in l or '系统已激活' in l) for l in meaningful) and \
        not any(('未激活' in l or '未被激活' in l) for l in meaningful)
    level = 'ok' if active else 'warn'
    if active:
        summary = '；'.join(meaningful[:3]) or '系统已激活'
    else:
        summary = '；'.join(meaningful[:3]) or '未读取到激活状态（只读检查）'
    return {'ok': True, 'level': level, 'active': active, 'lines': meaningful,
            'summary': summary + '（本工具只读检查，不修改激活状态）'}


# ---------------------------------------------------------------- 诊断汇总
def _item(key, label, level, summary, detail='', advice=''):
    return {'key': key, 'label': label, 'level': level, 'summary': summary,
            'detail': detail, 'advice': advice}


_LEVEL_CN = {'ok': '正常', 'warn': '关注', 'error': '异常', 'info': '提示'}


def diagnose(user=None, include_apt_update=True):
    user = target_user(user)
    paths = user_paths(user)
    pkgs = pkg_status()
    procs = process_status()
    files = check_files()
    locks = lock_status()
    audit = dpkg_audit()
    aptchk = apt_check()
    src = sources_status()
    net = check_network(source_hosts(src['entries']))
    apupd = apt_update_check() if include_apt_update else {
        'ok': True, 'rc': 0, 'errors': [], 'warnings': [], 'output_tail': '',
        'summary': '已跳过 apt-get update 检查'}
    cache = cache_status(user)
    logs = collect_logs(user)
    deps = deps_status()
    act = activation_status()

    items = []
    # 1 软件包
    items.append(_item(
        'packages', '软件包完整性', 'ok' if pkgs['ok'] else 'error', pkgs['summary'],
        '、'.join('%s %s' % (p['name'].replace('kylin-software-', ''), p['version'] or '未安装')
                 for p in pkgs['packages']),
        '' if pkgs['ok'] else '点「重装商店包」通过 apt 重新安装，或点「离线装 .deb」用本地安装包修复'))
    # 2 进程
    by = procs['by_key']
    if not by['prop']['running'] or not by['preproc']['running']:
        p_level = 'error'
        p_advice = '点「重启商店」结束残留进程并重新启动商店与插件；仍失败时查看下方日志与依赖'
    elif not by['sync']['running'] or not by['main']['running']:
        p_level = 'warn' if not by['sync']['running'] else 'info'
        p_advice = '商店主程序只在打开窗口时运行；需要时点「打开软件商店」或「重启商店」'
    else:
        p_level = 'ok'
        p_advice = ''
    items.append(_item('process', '进程状态', p_level, procs['summary'],
                       '；'.join('%s: %s' % (i['label'], 'PID ' + ','.join(i['pids']) if i['running'] else '未运行')
                                for i in procs['items']), p_advice))
    # 3 桌面与可执行
    items.append(_item(
        'files', '桌面入口与可执行', 'ok' if files['ok'] else 'error', files['summary'],
        '主程序 %s；属性服务 %s；桌面文件 %s' % (
            '存在' if files['main']['exists'] else '缺失',
            '存在' if files['prop']['exists'] else '缺失',
            files['desktop']['exec'] or '未找到 Exec'),
        '' if files['ok'] else '点「修复权限」修复可执行权限与桌面文件；文件缺失时需重装商店包'))
    # 4 锁
    items.append(_item(
        'locks', 'APT/dpkg 锁', 'ok' if locks['ok'] else 'error', locks['summary'],
        '锁文件：' + '、'.join(os.path.basename(p) for p in LOCK_PATHS),
        '' if locks['ok'] else '等待其它 apt/软件商店安装任务结束；如确认卡死，可关闭商店后重试'))
    # 5 半安装/依赖
    half_ok = audit['ok'] and aptchk['ok']
    half_bad = []
    if not audit['ok']:
        half_bad.append(audit['summary'])
    if not aptchk['ok']:
        half_bad.append(aptchk['summary'])
    items.append(_item(
        'dpkg', '半安装包与依赖', 'ok' if half_ok else 'error',
        'dpkg 状态正常，apt 依赖完整' if half_ok else '；'.join(half_bad),
        'dpkg --audit：%s；apt-get check：%s' % (
            '无异常' if audit['ok'] else audit['summary'],
            '通过' if aptchk['ok'] else '未通过'),
        '' if half_ok else '点「修复依赖」执行 dpkg --configure -a 与 apt-get -f install -y'))
    # 6 软件源配置
    src_level = 'ok' if src['ok'] else ('error' if not src['entries'] else 'warn')
    items.append(_item(
        'sources', '软件源配置', src_level, src['summary'],
        '；'.join('%s（%d 条有效）' % (os.path.basename(f['path']), f['valid']) for f in src['files']) or '未找到源文件',
        '' if src['ok'] else ('点「修复软件源」会先备份再注释错误行；无可用源时可恢复 restore 备份或改用离线 .deb')))
    # 7 源连通 + apt update
    if not net['ok']:
        net_level = 'error'
        net_summary = net['summary']
        net_advice = '检查网线/WiFi、DNS（/etc/resolv.conf）与代理；内网环境请配置本地源或使用离线 .deb'
    elif not apupd['ok']:
        net_level = 'error'
        net_summary = apupd['summary']
        net_advice = '按报错检查软件源地址、系统时间与软件源签名；网络恢复后重试「一键诊断」'
    elif apupd['warnings'] or apupd['errors']:
        net_level = 'warn'
        net_summary = '%s；%s' % (net['summary'], apupd['summary'])
        net_advice = '多数情况是某个源暂时不可用或有 GPG 告警，可先修复软件源或暂时移除异常源'
    else:
        net_level = 'ok'
        net_summary = '%s；%s' % (net['summary'], apupd['summary'])
        net_advice = ''
    items.append(_item('network', '软件源连通与更新', net_level, net_summary,
                       '；'.join((apupd['errors'] or apupd['warnings'])[:3]) or apupd['output_tail'][:200],
                       net_advice))
    # 8 缓存与配置
    items.append(_item(
        'cache', '缓存与配置', 'ok' if cache['ok'] else 'warn', cache['summary'],
        '；'.join(cache['info']),
        '' if cache['ok'] else '点「修复权限」修正缓存属主；点「清理缓存」清理图片/广告缓存与 APT 下载缓存'))
    # 9 日志
    items.append(_item(
        'logs', '软件商店日志', logs['level'], logs['summary'],
        '；'.join(os.path.basename(f['path']) for f in logs['files'][:6]) or '无日志文件',
        '日志仅作线索；若出现 libnss3/qt 报错，点「修复依赖」并检查运行库依赖'))
    # 10 运行动态库
    items.append(_item(
        'deps', '运行库依赖', 'ok' if deps['ok'] else 'error', deps['summary'],
        'ldd 检查 %s' % '、'.join(os.path.basename(e) for e in (MAIN_EXE, PROP_EXE)),
        '' if deps['ok'] else '点「修复依赖」补装依赖；仍未解决时点「重装商店包」'))
    # 11 激活（只读）
    items.append(_item(
        'activation', '系统激活状态（只读）', act['level'], act['summary'],
        '；'.join(act['lines'][:4]),
        '' if act.get('active') or act['level'] == 'ok' else
        '系统未激活可能影响商店在线下载/更新；请在系统「激活」工具中处理，本工具不修改激活状态'))

    counts = {'ok': 0, 'warn': 0, 'error': 0, 'info': 0}
    for it in items:
        counts[it['level']] = counts.get(it['level'], 0) + 1
    level = 'error' if counts['error'] else ('warn' if counts['warn'] else 'ok')
    ok = counts['error'] == 0
    summary = '应用商店诊断完成：%d 项，正常 %d，关注 %d，异常 %d' % (
        len(items), counts['ok'], counts['warn'], counts['error'])
    advice = [it['advice'] for it in items if it['advice'] and it['level'] in ('error', 'warn')]
    text = _build_diag_text(user, items, summary, advice)
    return {
        'ok': ok, 'level': level, 'summary': summary, 'text': text,
        'items': items, 'advice': advice, 'time': _now(), 'user': user,
        'packages': pkgs, 'processes': procs, 'files': files, 'locks': locks,
        'dpkg_audit': audit, 'apt_check': aptchk, 'sources': src, 'network': net,
        'apt_update': apupd, 'cache': cache, 'logs': logs, 'deps': deps,
        'activation': act, 'counts': counts,
    }


def _build_diag_text(user, items, summary, advice):
    lines = ['# 麒麟应用商店诊断报告',
             '',
             '- 时间：%s' % _now(),
             '- 目标用户：%s（桌面商店与该用户绑定）' % user,
             '- 系统：%s %s / %s' % (platform.node(), platform.release(), platform.machine()),
             '- 结论：%s' % summary,
             '',
             '## 检查明细']
    for idx, it in enumerate(items, 1):
        lines.append('')
        lines.append('### %d. %s — %s' % (idx, it['label'], _LEVEL_CN.get(it['level'], it['level'])))
        lines.append('- 说明：%s' % it['summary'])
        if it.get('detail'):
            lines.append('- 细节：%s' % it['detail'])
        if it.get('advice'):
            lines.append('- 建议：%s' % it['advice'])
    if advice:
        lines.append('')
        lines.append('## 修复建议')
        for i, a in enumerate(advice, 1):
            lines.append('%d. %s' % (i, a))
    lines.append('')
    lines.append('## 边界说明')
    lines.append('- 本工具不修改系统激活状态、不绕过软件源签名校验、不删除用户数据。')
    lines.append('- 修复动作均需二次确认并写入「操作审计」。')
    return '\n'.join(lines)


# ---------------------------------------------------------------- 修复动作
def clean_cache(user=None):
    if not core.is_root():
        return _res(False, '清理软件商店缓存需要管理员权限（请以管理员模式运行本程序）')
    paths = user_paths(user)
    cache = paths['cache']
    logdir = paths['logdir_home']
    before = _dir_size(cache) if os.path.isdir(cache) else 0
    apt_before = _dir_size('/var/cache/apt/archives')
    errors = []
    removed = []
    rc_apt, out_apt = core.sh('apt-get clean 2>&1', timeout=60)
    if rc_apt != 0:
        tail = (out_apt or '').strip().splitlines()
        errors.append('apt-get clean 失败：%s' % (tail[-1] if tail else 'rc=%d' % rc_apt))
    if os.path.isdir(cache):
        for sub in CACHE_SUBDIRS:
            d = os.path.join(cache, sub)
            if os.path.isdir(d):
                for name in os.listdir(d):
                    p = os.path.join(d, name)
                    try:
                        if os.path.isdir(p) and not os.path.islink(p):
                            shutil.rmtree(p)
                        else:
                            os.remove(p)
                        removed.append(os.path.join(sub, name))
                    except Exception as exc:
                        errors.append('%s: %s' % (p, exc))
        # 过期锁文件：只在主进程未运行时删
        procs = process_status()
        if not procs['main_running'] and os.path.isfile(paths['lock']):
            try:
                os.remove(paths['lock'])
                removed.append('kylin-software-center.lock')
            except Exception as exc:
                errors.append('%s: %s' % (paths['lock'], exc))
    # 清理旧轮转日志（保留当前 .log）
    for pat in ('kylin-software-center*.log-*', 'kylin-software-center*.log.*'):
        for p in glob.glob(os.path.join(logdir, pat)):
            try:
                os.remove(p)
                removed.append(os.path.basename(p))
            except Exception:
                pass
    after = _dir_size(cache) if os.path.isdir(cache) else 0
    apt_after = _dir_size('/var/cache/apt/archives')
    freed = max(0, before - after) + max(0, apt_before - apt_after)
    ok = not errors
    summary = '清理完成：释放 %s（商店缓存 %s → %s，APT 缓存 %s → %s）' % (
        _human_bytes(freed), _human_bytes(before), _human_bytes(after),
        _human_bytes(apt_before), _human_bytes(apt_after))
    if errors:
        summary = '清理完成但有 %d 个错误：%s' % (len(errors), errors[0])
    core.audit('应用商店缓存清理', '%s；删除 %d 项' % (summary, len(removed)), ok, target=cache)
    text = '\n'.join(['# 应用商店缓存清理结果', '', '- 结果：%s' % ('成功' if ok else '部分失败'),
                      '- %s' % summary, '- 释放空间：%s' % _human_bytes(freed),
                      '- 保留：配置文件、本地数据库（下次打开商店会自动重建图标与广告缓存）',
                      '', '## 删除明细（前 30 项）'] +
                     ['- %s' % r for r in removed[:30]] +
                     (['- 错误：%s' % e for e in errors] if errors else []))
    return _res(ok, summary, freed=freed, removed=len(removed), errors=errors,
                output='\n'.join(removed[:40]), text=text)


def fix_dependencies():
    if not core.is_root():
        return _res(False, '修复依赖需要管理员权限（请以管理员模式运行本程序）')
    locks = lock_status()
    if not locks['ok']:
        return _res(False, '当前 APT/dpkg 锁被占用，未执行修复：%s' % locks['summary'],
                    text='# 修复依赖未执行\n\n- 原因：%s\n- 建议：关闭正在安装软件的窗口或等待其结束后重试。' % locks['summary'])
    cmds = [('dpkg --configure -a', 'dpkg --configure -a'),
            ('DEBIAN_FRONTEND=noninteractive apt-get -f install -y',
             'apt-get -f install -y')]
    logs = []
    ok = True
    for cmd, label in cmds:
        Q = core.sh(cmd + ' 2>&1', timeout=300)
        rc, out = Q
        tail = '\n'.join(out.strip().splitlines()[-15:])
        logs.append((label, rc, tail))
        if rc != 0:
            ok = False
    audit_after = dpkg_audit()
    check_after = apt_check()
    if not audit_after['ok'] or not check_after['ok']:
        ok = False
    summary = '依赖修复完成：dpkg 与 apt 均正常' if ok else '依赖修复未完全成功，请查看输出'
    core.audit('应用商店依赖修复', summary, ok, target='dpkg/apt')
    lines = ['# 依赖修复结果', '', '- 结果：%s' % ('成功' if ok else '需关注'),
             '- 结论：%s' % summary, '']
    for label, rc, tail in logs:
        lines.append('## %s（rc=%d）' % (label, rc))
        lines.append(tail or '（无输出）')
        lines.append('')
    lines.append('## 修复后复检')
    lines.append('- dpkg --audit：%s' % audit_after['summary'])
    lines.append('- apt-get check：%s' % check_after['summary'])
    return _res(ok, summary, output='\n'.join(t for _, _, t in logs), text='\n'.join(lines))


_MAIN_PGREP = r'^/usr/bin/kylin-software-center( |$)'
_PLUGIN_PATTERNS = [r'[p]lugin-preprocessing', r'[p]lugin-synchrodata']


def _find_pids(pattern, user):
    rc, out = core.sh('pgrep -u %s -f %s' % (_q(user), _q(pattern)), timeout=10)
    return [p for p in out.split() if p.strip().isdigit()]


def _kill_user_patterns(user):
    patterns = [_MAIN_PGREP] + _PLUGIN_PATTERNS
    before = []
    for pat in patterns:
        for pid in _find_pids(pat, user):
            if pid not in before:
                before.append(pid)
    for pat in patterns:
        core.sh('pkill -TERM -u %s -f %s' % (_q(user), _q(pat)), timeout=10)
    time.sleep(1.2)
    left = []
    for pat in patterns:
        for pid in _find_pids(pat, user):
            if pid not in left:
                left.append(pid)
    if left:
        for pat in patterns:
            core.sh('pkill -KILL -u %s -f %s' % (_q(user), _q(pat)), timeout=10)
        time.sleep(0.5)
    killed = list(before)
    for pid in left:
        if pid not in killed:
            killed.append(pid)
    return killed


def restart_store(user=None, launch=True):
    if not core.is_root():
        return _res(False, '重启软件商店需要管理员权限（请以管理员模式运行本程序）')
    user = target_user(user)
    before = process_status()
    killed = _kill_user_patterns(user)
    home = core.user_home(user)
    cmds = []
    if launch:
        cmds = [
            ('同步插件', '/usr/bin/kylin-software-center-plugin-synchrodata'),
            ('预处理插件', '/usr/bin/kylin-software-center-plugin-preprocessing'),
            ('商店主程序', '/usr/bin/kylin-software-center'),
        ]
    else:
        cmds = [('同步插件', '/usr/bin/kylin-software-center-plugin-synchrodata'),
                ('预处理插件', '/usr/bin/kylin-software-center-plugin-preprocessing')]
    started = []
    errors = []
    for label, exe in cmds:
        if not os.path.isfile(exe):
            errors.append('%s 不存在：%s' % (label, exe))
            continue
        cmd = 'nohup %s >/dev/null 2>&1 &' % _q(exe)
        rc, out = core.run_as_user(cmd, user=user, timeout=12)
        started.append({'label': label, 'exe': exe, 'rc': rc, 'out': out.strip()[-200:]})
        if rc != 0:
            errors.append('%s 启动失败（rc=%d）：%s' % (label, rc, out.strip()[:100]))
        time.sleep(0.5)
    time.sleep(2.5)
    after = process_status()
    by = after['by_key']
    ok = by['prop']['running'] and by['preproc']['running'] and (not launch or by['main']['running'])
    summary = '已重启软件商店：%s%s' % (
        _proc_summary(by), '' if ok else '（部分进程未恢复，请查看日志）')
    if errors:
        summary = '重启过程中有错误：%s' % errors[0]
    core.audit('重启应用商店', '结束 PID %s；%s' % ('、'.join(killed) or '无', summary), ok, target='kylin-software-center')
    line_list = ['# 应用商店重启结果', '', '- 结果：%s' % ('成功' if ok else '需关注'),
                 '- 结论：%s' % summary, '- 结束的残留进程 PID：%s' % ('、'.join(killed) or '无'), '',
                 '## 重启后进程']
    for it in after['items']:
        line_list.append('- %s：%s' % (it['label'], ('运行中（PID %s）' % '、'.join(it['pids']))
                                        if it['running'] else '未运行'))
    if errors:
        line_list.append('')
        line_list.append('## 错误')
        for e in errors:
            line_list.append('- %s' % e)
    return _res(ok, summary, killed=killed, processes=after, errors=errors,
                output='\n'.join('%s: %s' % (s['label'], s['out']) for s in started),
                text='\n'.join(line_list))


def fix_permissions(user=None):
    if not core.is_root():
        return _res(False, '修复权限需要管理员权限（请以管理员模式运行本程序）')
    user = target_user(user)
    paths = user_paths(user)
    changed = []
    issues = []
    for exe in (MAIN_EXE, PROP_EXE):
        if os.path.isfile(exe):
            mode = os.stat(exe).st_mode & 0o777
            if not (mode & 0o111):
                os.chmod(exe, 0o755)
                changed.append('%s 权限 %o → 755' % (exe, mode))
        else:
            issues.append('程序文件不存在：%s（需重装商店包）' % exe)
    if os.path.isfile(DESKTOP_FILE):
        mode = os.stat(DESKTOP_FILE).st_mode & 0o777
        if mode != 0o644:
            os.chmod(DESKTOP_FILE, 0o644)
            changed.append('%s 权限 %o → 644' % (DESKTOP_FILE, mode))
        desk = _parse_desktop(DESKTOP_FILE)
        if not desk['exec'] or not desk['target_exists']:
            # 桌面文件损坏或 Exec 指向不存在：备份后重写 Exec
            try:
                bdir = os.path.join(_backup_root(), time.strftime('desktop-%Y%m%d-%H%M%S'))
                core.ensure_dir(bdir)
                shutil.copy2(DESKTOP_FILE, os.path.join(bdir, os.path.basename(DESKTOP_FILE)))
            except Exception:
                pass
            text = core.read_file(DESKTOP_FILE)
            if re.search(r'(?m)^Exec=.*$', text):
                text = re.sub(r'(?m)^Exec=.*$', 'Exec=%s %%u' % MAIN_EXE, text)
            else:
                text += '\nExec=%s %%u\n' % MAIN_EXE
            with open(DESKTOP_FILE, 'w', encoding='utf-8') as fp:
                fp.write(text)
            changed.append('已把桌面文件 Exec 修正为 %s %%u' % MAIN_EXE)
    else:
        issues.append('桌面文件不存在：%s（需重装商店包）' % DESKTOP_FILE)
    # 用户缓存/日志属主修正
    try:
        import pwd
        pw = pwd.getpwnam(user)
        uid, gid = pw.pw_uid, pw.pw_gid
        for root in (paths['cache'], paths['logdir_home']):
            if not os.path.isdir(root):
                continue
            for base, dnames, fnames in os.walk(root):
                for name in dnames + fnames:
                    p = os.path.join(base, name)
                    try:
                        st = os.lstat(p)
                        if st.st_uid != uid or st.st_gid != gid:
                            os.chown(p, uid, gid, follow_symlinks=False)
                            changed.append('属主修正：%s → %s' % (p, user))
                    except Exception:
                        pass
                # 只修商店相关的 .log 目录，不动其它日志文件
        for p in glob.glob(os.path.join(paths['logdir_home'], 'kylin-software-center*')):
            try:
                st = os.lstat(p)
                if st.st_uid != uid or st.st_gid != gid:
                    os.chown(p, uid, gid)
                    changed.append('属主修正：%s → %s' % (p, user))
            except Exception:
                pass
    except Exception as exc:
        issues.append('修正缓存属主失败：%s' % exc)
    ok = not issues
    summary = '权限修复完成，共调整 %d 项' % len(changed) if ok else '；'.join(issues[:2])
    if ok and not changed:
        summary = '权限与属主均正常，无需调整'
    core.audit('修复应用商店权限', summary, ok, target=DESKTOP_FILE)
    lines = ['# 应用商店权限修复结果', '', '- 结果：%s' % ('成功' if ok else '需关注'),
             '- 结论：%s' % summary, '', '## 调整项（%d）' % len(changed)]
    lines += ['- %s' % c for c in changed[:40]] or ['- 无，权限与属主本来就正常']
    if issues:
        lines += ['', '## 未解决的问题'] + ['- %s' % i for i in issues]
    return _res(ok, summary, changed=changed, issues=issues,
                output='\n'.join(changed[:40]), text='\n'.join(lines))


def sanitize_sources_text(text):
    """把格式错误的源行注释掉，返回 (新文本, 修改行列表)。"""
    out = []
    changed = []
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            out.append(raw)
            continue
        entries, bad = parse_sources_text(raw)
        if bad:
            out.append('# [kylinops 已注释错误行] ' + raw)
            changed.append(raw.strip())
        else:
            out.append(raw)
    return '\n'.join(out) + ('\n' if text else ''), changed


def repair_sources():
    if not core.is_root():
        return _res(False, '修复软件源需要管理员权限（请以管理员模式运行本程序）')
    ts = time.strftime('%Y%m%d-%H%M%S')
    bdir = os.path.join(_backup_root(), 'sources-%s' % ts)
    core.ensure_dir(bdir)
    backups = []
    targets = []
    if os.path.isfile(SOURCES_LIST):
        targets.append(SOURCES_LIST)
    targets += sorted(glob.glob(os.path.join(SOURCES_DIR, '*.list')))
    for p in targets:
        try:
            dst = os.path.join(bdir, p.replace('/', '__'))
            shutil.copy2(p, dst)
            backups.append(dst)
        except Exception:
            pass
    changes = []
    # 处理 sources.list
    if os.path.isfile(SOURCES_LIST):
        old = core.read_file(SOURCES_LIST)
        new, changed = sanitize_sources_text(old)
        if changed:
            with open(SOURCES_LIST, 'w', encoding='utf-8') as fp:
                fp.write(new)
            changes.extend(changed)
    # 处理 sources.list.d/*.list（只注释错误行，不删除文件）
    for p in sorted(glob.glob(os.path.join(SOURCES_DIR, '*.list'))):
        old = core.read_file(p)
        if not old.strip():
            continue
        new, changed = sanitize_sources_text(old)
        if changed:
            with open(p, 'w', encoding='utf-8') as fp:
                fp.write(new)
            changes.extend(changed)
    src = sources_status()
    restored = False
    if not src['entries'] and os.path.isfile(SOURCES_RESTORE_BAK):
        old = core.read_file(SOURCES_RESTORE_BAK)
        entries, bad = parse_sources_text(old)
        if entries and not bad:
            with open(SOURCES_LIST, 'w', encoding='utf-8') as fp:
                fp.write(old)
            restored = True
            changes.append('已从 %s 恢复 sources.list' % SOURCES_RESTORE_BAK)
            src = sources_status()
    if not src['entries']:
        summary = '未找到可用软件源，无法自动修复；已备份原文件到 %s，请手工添加源或使用离线 .deb' % bdir
        ok = False
    else:
        ok = True
        if changes:
            summary = '软件源已修复：注释 %d 条错误行%s，备份在 %s' % (
                len(changes) - (1 if restored else 0),
                '，并从 restore 备份恢复' if restored else '', bdir)
        else:
            summary = '软件源语法正常，无需修改（已备份到 %s）' % bdir
    core.audit('修复应用商店软件源', summary, ok, target=SOURCES_LIST)
    lines = ['# 软件源修复结果', '', '- 结果：%s' % ('成功' if ok else '需关注'),
             '- 结论：%s' % summary, '- 备份目录：%s' % bdir, '']
    if changes:
        lines += ['## 修改项'] + ['- %s' % c for c in changes[:30]]
    else:
        lines += ['## 修改项', '- 无（原软件源语法正常）', '', '当前有效源（%d 条）：' % len(src['entries'])]
        lines += ['- %s %s %s' % (e['type'], e['uri'], e['suite']) for e in src['entries'][:10]]
    lines += ['', '## 说明', '- 修改前已备份原文件；可随时用备份恢复。',
              '- 本工具不会绕过软件源签名校验，也不会自动修改系统激活状态。']
    return _res(ok, summary, changes=changes, backup_dir=bdir, restored=restored,
                output='\n'.join(changes), text='\n'.join(lines))


def reinstall_store(deb_paths=None):
    if not core.is_root():
        return _res(False, '重装软件商店需要管理员权限（请以管理员模式运行本程序）')
    locks = lock_status()
    if not locks['ok']:
        return _res(False, '当前 APT/dpkg 锁被占用，未执行重装：%s' % locks['summary'],
                    text='# 重装未执行\n\n- 原因：%s\n- 建议：关闭正在安装软件的窗口或等待其结束后重试。' % locks['summary'])
    if deb_paths:
        bad = [p for p in deb_paths if not (os.path.isfile(p) and p.endswith('.deb'))]
        if bad:
            return _res(False, '离线安装需要选择 .deb 文件：%s' % '、'.join(bad))
        cmd = 'DEBIAN_FRONTEND=noninteractive dpkg -i %s' % ' '.join(_q(p) for p in deb_paths)
        rc, out = core.sh(cmd + ' 2>&1', timeout=300)
        tail = '\n'.join(out.strip().splitlines()[-20:])
        # 补装依赖（若 dpkg 报缺依赖）
        rc2, out2 = core.sh('DEBIAN_FRONTEND=noninteractive apt-get -f install -y 2>&1', timeout=300)
        tail2 = '\n'.join(out2.strip().splitlines()[-15:])
        ok = (rc == 0 and rc2 == 0)
        summary = '离线安装完成：%s' % ('成功' if ok else '需要关注（请查看输出）')
        core.audit('离线安装应用商店包', '%s；%s' % ('、'.join(deb_paths), summary), ok,
                   target=deb_paths[0])
        lines = ['# 离线安装软件商店结果', '', '- 结果：%s' % ('成功' if ok else '需关注'),
                 '- 结论：%s' % summary, '', '## dpkg -i（rc=%d）' % rc, tail or '（无输出）',
                 '', '## apt-get -f install（rc=%d）' % rc2, tail2 or '（无输出）']
        return _res(ok, summary, rc=rc, rc2=rc2, output=tail + '\n' + tail2,
                    text='\n'.join(lines))
    cmd = ('DEBIAN_FRONTEND=noninteractive apt-get install --reinstall -y '
           + ' '.join(PKGS))
    rc, out = core.sh(cmd + ' 2>&1', timeout=600)
    tail = '\n'.join(out.strip().splitlines()[-25:])
    ok = (rc == 0)
    summary = '软件商店包重装完成' if ok else '重装失败（rc=%d），请查看输出或改用离线 .deb' % rc
    core.audit('重装应用商店包', summary, ok, target=PKGS[0])
    lines = ['# 重装软件商店结果', '', '- 结果：%s' % ('成功' if ok else '失败'),
             '- 结论：%s' % summary, '- 命令：apt-get install --reinstall -y %s' % ' '.join(PKGS),
             '', '## 输出（末尾）', tail or '（无输出）']
    return _res(ok, summary, rc=rc, output=tail, text='\n'.join(lines))


def launch_store(user=None):
    if not os.path.isfile(MAIN_EXE):
        return _res(False, '商店主程序不存在：%s，请先重装软件商店包' % MAIN_EXE)
    procs = process_status()
    if procs['main_running']:
        return _res(True, '软件商店主程序已在运行（PID %s）' % '、'.join(
            procs['by_key']['main']['pids']))
    user = target_user(user)
    rc, out = core.run_as_user('nohup %s >/dev/null 2>&1 &' % _q(MAIN_EXE), user=user, timeout=12)
    time.sleep(2.0)
    after = process_status()
    ok = after['main_running']
    summary = '已打开软件商店' if ok else '未能启动软件商店（请查看日志或尝试「重启商店」）'
    if rc != 0 and out.strip():
        summary += '：%s' % out.strip()[:120]
    return _res(ok, summary, text='# 打开软件商店\n\n- 结果：%s\n- %s' % (
        '成功' if ok else '失败', summary))