# -*- coding: utf-8 -*-
"""驱动编译模块后端：环境检查、源码查找、硬件缺失驱动识别、模块编译与安装。

设计原则：
- 只读检查优先；编译过程只在源码/临时解压目录生成编译产物，不自动联网下载源码；
- 安装模块由用户明确确认后执行，安装前校验 vermagic 与当前内核一致，并把原有同名模块备份到
  STATE_DIR/backups/driver_modules/；
- 所有命令均通过系统自带的 gcc / make / linux-headers / dkms / modinfo 等完成，适配
  银河麒麟 V10（x86_64 / aarch64 / loongarch64 均可，只要本机有对应架构的编译器与头文件）。
"""

import json
import os
import re
import shlex
import shutil
import tarfile
import time
import zipfile

try:
    from urllib.parse import quote_plus
except Exception:  # pragma: no cover
    from urllib import quote_plus

from . import core


ARCHIVE_EXTS = ('.tar.gz', '.tgz', '.tar.xz', '.txz', '.tar.bz2', '.tbz2', '.zip')
KERNEL_PKG_PREFIXES = ('linux-headers-', 'linux-source-', 'linux-image-', 'linux-modules-',
                       'linux-tools-', 'linux-libc-dev', 'linux-firmware')
SKIP_DIRS = set([
    '.git', '.svn', '.hg', '__pycache__', 'node_modules', 'build', 'dist', '.cache', '.local',
    '.config', '.mozilla', '.gnupg', '.dbus', '.kylin-os-manager', '.kylin-os-manager-config',
    'Documentation', 'samples', 'scripts', 'tools', 'debian', 'deploy', 'obj', 'output',
])
MAX_SCAN_ENTRIES = 5000
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024   # 超过 1GB 的压缩包不做内容探测，避免卡顿
SMALL_ARCHIVE_BYTES = 20 * 1024 * 1024   # 系统目录里的压缩包超过 20MB 不探测内容（如安装包 data.tar.xz）
KIND_CN = {
    'dkms': 'DKMS 源码',
    'kernel': '内核模块源码',
    'makefile': 'Makefile 工程',
    'archive': '源码压缩包',
}


# ---------------------------------------------------------------- 小工具
def _q(s):
    return shlex.quote(str(s))


def _work_dir():
    d = os.path.join(core.STATE_DIR, 'driver_build')
    core.ensure_dir(d)
    return d


def _read_text(path, limit=65536):
    try:
        with open(path, 'rb') as fp:
            data = fp.read(limit)
        return data.decode('utf-8', 'replace')
    except Exception:
        return ''


def _dedupe(seq):
    out = []
    seen = set()
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _tail(text, lines=40, max_chars=5000):
    text = text or ''
    lines_out = text.strip().splitlines()[-lines:]
    out = '\n'.join(lines_out)
    if len(out) > max_chars:
        out = out[-max_chars:]
    return out


def _fmt_time(ts):
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(ts))
    except Exception:
        return '—'


# ---------------------------------------------------------------- 1. 编译环境检查
def env_check(kernel=None):
    """检查当前系统的内核头文件、编译器、make、dkms 等编译条件。"""
    rel = (kernel or core.sh('uname -r')[1].strip() or '未知')
    arch = core.sh('uname -m')[1].strip() or '未知'

    gcc_path = shutil.which('gcc') or ''
    make_path = shutil.which('make') or ''
    dkms_path = shutil.which('dkms') or ''
    gcc_ver = core.sh('gcc --version 2>/dev/null | head -1')[1].strip() if gcc_path else ''
    make_ver = core.sh('make --version 2>/dev/null | head -1')[1].strip() if make_path else ''
    dkms_ver = core.sh('dkms --version 2>/dev/null | head -1')[1].strip() if dkms_path else ''

    build_dir = '/lib/modules/%s/build' % rel
    alt_dir = '/usr/src/linux-headers-%s' % rel
    headers_path = ''
    if os.path.isdir(build_dir) and os.path.isfile(os.path.join(build_dir, 'Makefile')):
        headers_path = build_dir
    elif os.path.isdir(alt_dir) and os.path.isfile(os.path.join(alt_dir, 'Makefile')):
        headers_path = alt_dir
    headers_ok = bool(headers_path)

    header_pkg = 'linux-headers-%s' % rel
    pkgs = []
    if core.has('dpkg-query'):
        rc, out = core.sh("dpkg-query -W -f='${Status} ${Package} ${Version}\\n' %s 2>/dev/null" % _q(header_pkg), 10)
        line = out.strip().splitlines()[0] if out.strip() else ''
        if 'install ok installed' in line:
            pkgs.append(line.strip())
    linux_source = []
    if core.has('dpkg'):
        rc, out = core.sh("dpkg -l 'linux-source*' 2>/dev/null | awk '/^ii/{print $2\" \"$3}'", 15)
        linux_source = [x.strip() for x in out.splitlines() if x.strip()]

    gcc_ok = bool(gcc_path and gcc_ver)
    make_ok = bool(make_path and make_ver)
    dkms_ok = bool(dkms_ver)
    kmod_ok = all(core.has(c) for c in ('modprobe', 'depmod'))
    ready = headers_ok and gcc_ok and make_ok

    risks = []
    advices = []
    if not headers_ok:
        risks.append('缺少内核头文件：未找到 %s 或 %s' % (build_dir, alt_dir))
        advices.append('联网安装头文件：sudo apt update && sudo apt install %s linux-headers-generic' % header_pkg)
        advices.append('离线安装：从同版本麒麟系统的 %s 下找到 %s-*.deb（以及 linux-headers-%s-common 若有），'
                       '复制到本机后 sudo dpkg -i 安装' % ('/var/cache/apt/archives', header_pkg,
                                                              rel.rsplit('-', 1)[0] if '-' in rel else rel))
        advices.append('若刚升级过内核，也可重启进入与已安装头文件匹配的内核，再重新打开本工具检查')
    if not gcc_ok:
        risks.append('未找到 gcc 编译器')
        advices.append('安装编译工具：sudo apt install build-essential（或至少安装 gcc 与 make）')
    if not make_ok:
        risks.append('未找到 make 命令')
        if not gcc_ok:
            pass
        else:
            advices.append('安装 make：sudo apt install build-essential')
        if not any('build-essential' in a for a in advices):
            advices.append('安装编译工具：sudo apt install build-essential')
    if not dkms_ok:
        advices.append('可选：sudo apt install dkms，便于驱动在每次内核升级后自动重新编译')
    if not kmod_ok:
        advices.append('未找到 modprobe/depmod：请确认已安装 kmod（sudo apt install kmod），否则编译出来的 .ko 无法加载')
    if ready and not risks:
        advices.insert(0, '环境就绪：可直接选择驱动源码并点「编译选中」')
    if linux_source:
        advices.append('检测到 linux-source 源码树：%s（可用于查阅内核驱动源码/头文件）' % '、'.join(linux_source[:3]))

    level = 'err' if risks else 'ok'
    if ready and not gcc_ok:
        level = 'err'
    if ready:
        summary = ('内核 %s（%s）｜头文件：已安装（%s）｜gcc 可用｜make 可用｜dkms：%s → 可以编译驱动'
                   % (rel, arch, headers_path, '可用' if dkms_ok else '未安装（可选）'))
    else:
        missing = []
        if not headers_ok:
            missing.append('内核头文件')
        if not gcc_ok:
            missing.append('gcc')
        if not make_ok:
            missing.append('make')
        summary = '内核 %s（%s）｜缺少：%s → 暂不能编译，请先按建议安装' % (rel, arch, '、'.join(missing))

    lines = [
        '# 驱动编译环境检查',
        '',
        '- 内核版本：`%s`' % rel,
        '- CPU 架构：`%s`' % arch,
        '- 内核头文件：%s' % (('已安装：`%s`' % headers_path) if headers_ok else '**缺失**（`%s` / `%s` 均未找到）' % (build_dir, alt_dir)),
        '- 头文件包：%s' % ('、'.join(pkgs) if pkgs else ('未安装 %s' % header_pkg)),
        '- 编译器 gcc：%s' % ('可用（%s）' % gcc_ver if gcc_ok else '未找到'),
        '- 构建工具 make：%s' % ('可用（%s）' % make_ver if make_ok else '未找到'),
        '- DKMS：%s' % ('可用（%s）' % dkms_ver if dkms_ok else '未安装（可选）'),
        '- 模块工具（modprobe/depmod）：%s' % ('可用' if kmod_ok else '缺失'),
        '- 已装内核源码包：%s' % ('、'.join(linux_source) if linux_source else '未检测到 linux-source'),
        '',
        '## 结论',
        '',
        '- **%s**' % ('可以开始编译' if ready else '环境不完整，暂不能编译'),
    ]
    if advices:
        lines += ['', '## 建议']
        for a in advices:
            lines.append('- %s' % a)
    if risks:
        lines += ['', '## 风险']
        for r in risks:
            lines.append('- %s' % r)
    lines += ['', '> 本页只做环境检查，不安装软件包、不修改系统。']
    text = '\n'.join(lines)

    return {
        'ok': ready, 'level': level, 'kernel': rel, 'arch': arch,
        'gcc': gcc_ver, 'gcc_ok': gcc_ok, 'make': make_ver, 'make_ok': make_ok,
        'dkms': dkms_ver, 'dkms_ok': dkms_ok, 'kmod_ok': kmod_ok,
        'headers_ok': headers_ok, 'headers_path': headers_path, 'headers_build': build_dir,
        'headers_pkg': header_pkg, 'headers_pkgs': pkgs, 'linux_source': linux_source,
        'ready': ready, 'risks': risks, 'advices': advices, 'summary': summary, 'text': text,
    }


# ---------------------------------------------------------------- 2. 源码解析与查找
def parse_kbuild_modules(text):
    """从 Makefile / Kbuild 的 obj-m 行解析模块名（hello.o -> hello）。"""
    mods = []
    for raw in (text or '').splitlines():
        line = raw.split('#', 1)[0].strip()
        m = re.match(r'^obj-(?:m|\$\([^)]*\))\s*[:+]?=\s*(.+)$', line)
        if not m:
            continue
        for tok in m.group(1).split():
            if tok.endswith('.o') and '$' not in tok and '(' not in tok:
                mods.append(tok[:-2])
    return _dedupe(mods)


def parse_dkms_conf(text):
    out = {'package': '', 'version': '', 'modules': []}
    text = text or ''
    for key, dst in (('PACKAGE_NAME', 'package'), ('PACKAGE_VERSION', 'version')):
        m = re.search(r'^\s*%s\s*=\s*"?([^"\n#]+)"?' % key, text, re.M)
        if m:
            out[dst] = m.group(1).strip().strip('"')
    mods = []
    for m in re.finditer(r'^\s*BUILT_MODULE_NAME(?:\[\d+\])?\s*=\s*"?([^"\n#]+)"?', text, re.M):
        val = m.group(1).strip().strip('"')
        if val in ('$PACKAGE_NAME', '${PACKAGE_NAME}'):
            val = out.get('package', '')
        if '$' in val or not val:
            continue
        mods.append(val)
    out['modules'] = _dedupe(mods)
    return out


def _looks_like_driver(text):
    if parse_kbuild_modules(text):
        return True
    t = text or ''
    return bool(re.search(r'\b(M|KDIR|KERNELDIR|KERNELRELEASE)\s*[:?+]?=', t)) or ('modules' in t and '-C' in t)


def _inspect_dir(path):
    names = []
    try:
        names = os.listdir(path)
    except OSError:
        pass
    files = set(names)
    has_makefile = 'Makefile' in files
    has_kbuild = 'Kbuild' in files
    has_dkms = 'dkms.conf' in files
    makefile_text = _read_text(os.path.join(path, 'Makefile')) if has_makefile else ''
    kbuild_text = _read_text(os.path.join(path, 'Kbuild')) if has_kbuild else ''
    dkms_text = _read_text(os.path.join(path, 'dkms.conf')) if has_dkms else ''

    mods = parse_kbuild_modules(makefile_text) + parse_kbuild_modules(kbuild_text)
    dkms_info = parse_dkms_conf(dkms_text) if has_dkms else {'package': '', 'version': '', 'modules': []}
    mods += dkms_info.get('modules', [])
    mods = _dedupe(mods)

    if has_dkms:
        kind = 'dkms'
    elif mods or has_kbuild:
        kind = 'kernel'
    else:
        kind = 'makefile'

    c_count = 0
    try:
        for root, dirs, fnames in os.walk(path):
            dirs[:] = [d for d in dirs if d not in ('.git', '__pycache__', 'build', 'dist')]
            if os.path.relpath(root, path).count(os.sep) >= 2:
                dirs[:] = []
            c_count += len([f for f in fnames if f.endswith(('.c', '.h'))])
            if c_count > 500:
                c_count = 500
                break
    except Exception:
        pass

    risks = []
    if not (has_makefile or has_kbuild or has_dkms):
        risks.append('未发现 Makefile / Kbuild / dkms.conf，无法确定编译入口')
    elif kind == 'makefile':
        risks.append('未发现 obj-m 或 Kbuild，可能不是标准内核模块源码（也可能 Makefile 内部调用外部构建）；编译可能失败')
    if has_dkms and not mods:
        risks.append('dkms.conf 未声明 BUILT_MODULE_NAME，编译后需按实际生成的 .ko 为准')

    can_build = bool(has_makefile or has_kbuild or has_dkms)
    return {
        'archive': False, 'kind': kind, 'has_makefile': has_makefile, 'has_kbuild': has_kbuild,
        'has_dkms': has_dkms, 'module_names': mods, 'dkms': dkms_info, 'c_count': c_count,
        'makefile_text': makefile_text, 'kbuild_text': kbuild_text,
        'can_build': can_build, 'risks': risks,
    }


def _archive_markers(path):
    """不解压，只读出压缩包里的 Makefile / Kbuild / dkms.conf 判断是否为驱动源码。"""
    make_text = kbuild_text = dkms_text = ''
    readable = False
    try:
        if path.lower().endswith('.zip'):
            with zipfile.ZipFile(path, 'r') as zf:
                readable = True
                for info in zf.infolist()[:4000]:
                    base = os.path.basename(info.filename)
                    if base not in ('Makefile', 'Kbuild', 'dkms.conf'):
                        continue
                    if info.file_size > 2 * 1024 * 1024:
                        continue
                    try:
                        data = zf.read(info)[:65536].decode('utf-8', 'replace')
                    except Exception:
                        continue
                    if base == 'Makefile':
                        make_text += '\n' + data
                    elif base == 'Kbuild':
                        kbuild_text += '\n' + data
                    else:
                        dkms_text += '\n' + data
        else:
            with tarfile.open(path, 'r:*') as tf:
                readable = True
                for i, m in enumerate(tf):
                    if i > 4000:
                        break
                    if not m.isfile():
                        continue
                    base = os.path.basename(m.name)
                    if base not in ('Makefile', 'Kbuild', 'dkms.conf') or m.size > 2 * 1024 * 1024:
                        continue
                    try:
                        fp = tf.extractfile(m)
                        data = fp.read(65536).decode('utf-8', 'replace') if fp else ''
                    except Exception:
                        continue
                    if base == 'Makefile':
                        make_text += '\n' + data
                    elif base == 'Kbuild':
                        kbuild_text += '\n' + data
                    else:
                        dkms_text += '\n' + data
    except Exception:
        readable = False

    mods = parse_kbuild_modules(make_text) + parse_kbuild_modules(kbuild_text)
    dkms_info = parse_dkms_conf(dkms_text) if dkms_text else {'package': '', 'version': '', 'modules': []}
    mods += dkms_info.get('modules', [])
    mods = _dedupe(mods)
    has_dkms = bool(dkms_text.strip())
    has_make = bool(make_text.strip())
    has_kbuild = bool(kbuild_text.strip())
    return {
        'readable': readable, 'kind': 'archive', 'has_makefile': has_make, 'has_kbuild': has_kbuild,
        'has_dkms': has_dkms, 'module_names': mods, 'dkms': dkms_info,
        'can_build': bool(has_make or has_kbuild or has_dkms),
    }


def inspect_source(path):
    """检查单个源码目录或压缩包，返回类型、模块名、可编译性、风险说明与文本报告。"""
    if not path:
        return {'ok': False, 'path': '', 'summary': '未选择源码路径', 'text': '# 源码检查\n\n未选择源码路径。'}
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        return {'ok': False, 'path': path, 'summary': '路径不存在：%s' % path,
                'text': '# 源码检查\n\n路径不存在：`%s`' % path}
    if os.path.isdir(path):
        info = _inspect_dir(path)
        source_kind = 'dir'
    elif path.lower().endswith(ARCHIVE_EXTS):
        info = _archive_markers(path)
        source_kind = 'archive'
        info['risks'] = []
        if not info.get('readable'):
            info['risks'].append('压缩包无法读取或格式不支持（支持 tar.gz/tgz/tar.xz/tar.bz2/zip）')
        elif not info.get('can_build'):
            info['risks'].append('压缩包内未找到 Makefile / Kbuild / dkms.conf，可能不是驱动源码包')
    else:
        return {'ok': False, 'path': path, 'summary': '不是目录或支持的源码压缩包：%s' % os.path.basename(path),
                'text': '# 源码检查\n\n不支持的文件类型：`%s`\n\n请选择驱动源码目录，或 .tar.gz/.tgz/.tar.xz/.tar.bz2/.zip 压缩包。' % path}

    kind = info.get('kind', 'makefile')
    mods = info.get('module_names', [])
    dkms_info = info.get('dkms', {}) or {}
    name = os.path.basename(path)
    if source_kind == 'archive':
        desc = '压缩包内找到 Makefile/Kbuild/dkms.conf' if info.get('can_build') else '未发现编译入口'
    else:
        parts = []
        if info.get('has_dkms'):
            parts.append('含 dkms.conf')
        if info.get('has_makefile'):
            parts.append('Makefile')
        if info.get('has_kbuild'):
            parts.append('Kbuild')
        if info.get('c_count'):
            parts.append('%d 个 .c/.h 文件' % info['c_count'])
        desc = ' / '.join(parts) if parts else '空目录或无编译文件'

    mod_text = '、'.join(mods) if mods else '未解析到（编译后按实际 .ko 为准）'
    if dkms_info.get('package'):
        mod_text = '%s（DKMS 包 %s %s）' % (mod_text, dkms_info.get('package', ''), dkms_info.get('version', ''))
    summary = '%s：%s｜模块：%s%s' % (KIND_CN.get(kind, kind), name, mod_text,
                                       '｜可编译' if info.get('can_build') else '｜缺少编译入口')
    if source_kind == 'archive' and info.get('can_build'):
        summary += '（编译时自动解压）'

    lines = [
        '# 源码检查',
        '',
        '- 路径：`%s`' % path,
        '- 类型：%s' % (KIND_CN.get(kind, kind) + ('（压缩包）' if source_kind == 'archive' else '')),
        '- 模块名：%s' % (', '.join(mods) if mods else '未解析到'),
    ]
    if dkms_info.get('package') or dkms_info.get('version'):
        lines.append('- DKMS：%s %s' % (dkms_info.get('package', ''), dkms_info.get('version', '')))
    lines += [
        '- 编译入口：%s' % desc,
        '- 可编译：%s' % ('是' if info.get('can_build') else '否'),
    ]
    if source_kind == 'archive':
        lines.append('- 说明：编译时会先安全解压到工作目录，不修改原始压缩包')
    if info.get('risks'):
        lines += ['', '## 风险提示']
        for r in info['risks']:
            lines.append('- %s' % r)
    lines += [
        '',
        '## 下一步',
        '',
        '- 先点「检查环境」确认内核头文件与 gcc/make 就绪；',
        '- 再点「编译选中」，本工具会使用当前内核的 `/lib/modules/$(uname -r)/build` 执行构建；',
        '- 编译成功后点「安装模块」安装到 `/lib/modules/<内核>/extra/` 并执行 `depmod`。',
    ]
    return {
        'ok': True, 'path': path, 'name': name, 'source_kind': source_kind, 'kind': kind,
        'kind_cn': KIND_CN.get(kind, kind), 'module_names': mods, 'dkms': dkms_info,
        'has_makefile': info.get('has_makefile', False), 'has_kbuild': info.get('has_kbuild', False),
        'has_dkms': info.get('has_dkms', False), 'can_build': info.get('can_build', False),
        'risks': info.get('risks', []), 'summary': summary, 'text': '\n'.join(lines),
    }


def _dir_source_entry(path):
    """判断一个目录是否是驱动源码；是则返回候选条目，否则返回 None。"""
    names = []
    try:
        names = os.listdir(path)
    except OSError:
        return None
    files = set(names)
    if not (('Makefile' in files) or ('Kbuild' in files) or ('dkms.conf' in files)):
        return None
    makefile_text = _read_text(os.path.join(path, 'Makefile')) if 'Makefile' in files else ''
    kbuild_text = _read_text(os.path.join(path, 'Kbuild')) if 'Kbuild' in files else ''
    dkms_text = _read_text(os.path.join(path, 'dkms.conf')) if 'dkms.conf' in files else ''
    mods = parse_kbuild_modules(makefile_text) + parse_kbuild_modules(kbuild_text)
    dkms_info = parse_dkms_conf(dkms_text) if dkms_text else {'package': '', 'version': '', 'modules': []}
    mods += dkms_info.get('modules', [])
    mods = _dedupe(mods)
    if not dkms_text and not _looks_like_driver(makefile_text + '\n' + kbuild_text):
        return None
    if dkms_text:
        kind = 'dkms'
    elif mods or kbuild_text.strip():
        kind = 'kernel'
    else:
        kind = 'makefile'
    try:
        mtime = os.path.getmtime(path)
    except Exception:
        mtime = 0
    return {
        'path': path, 'name': os.path.basename(path) or path, 'kind': kind,
        'kind_cn': KIND_CN.get(kind, kind), 'module_names': mods, 'dkms': dkms_info,
        'has_dkms': bool(dkms_text), 'has_makefile': bool(makefile_text),
        'has_kbuild': bool(kbuild_text), 'mtime': mtime, 'source_kind': 'dir',
        'desc': ('DKMS 包 %s %s' % (dkms_info.get('package', ''), dkms_info.get('version', ''))).strip()
                if dkms_text else ('Makefile 含 obj-m' if mods else 'Makefile 工程（未见 obj-m）'),
    }


def find_sources(extra_dirs=None, limit=40):
    """扫描本机常见位置，寻找可作为驱动编译输入的源码目录与压缩包。"""
    roots = []
    home = os.path.expanduser('~')
    candidates = [('/usr/src', 3, SMALL_ARCHIVE_BYTES), ('/opt', 3, SMALL_ARCHIVE_BYTES),
                  ('/data', 2, SMALL_ARCHIVE_BYTES)]
    # 所有普通用户的主目录（含当前执行用户），限制深度 2，跳过隐藏目录
    home_roots = []
    for base in ('/home',):
        try:
            for name in sorted(os.listdir(base)):
                p = os.path.join(base, name)
                if os.path.isdir(p) and not name.startswith('.'):
                    home_roots.append((p, 2, MAX_ARCHIVE_BYTES))
        except OSError:
            pass
    if home and home not in [h[0] for h in home_roots] and not home.startswith('/root'):
        home_roots.append((home, 2, MAX_ARCHIVE_BYTES))
    if home.startswith('/root'):
        home_roots.append(('/root', 2, MAX_ARCHIVE_BYTES))
    candidates += home_roots
    seen_roots = set()
    for p, depth, sniff_limit in candidates:
        if os.path.isdir(p) and p not in seen_roots:
            seen_roots.add(p)
            roots.append((p, depth, sniff_limit))
    if extra_dirs:
        if isinstance(extra_dirs, str):
            extra_dirs = [extra_dirs]
        for p in extra_dirs:
            if not p:
                continue
            p = os.path.abspath(os.path.expanduser(p))
            if os.path.isdir(p) and p not in seen_roots:
                seen_roots.add(p)
                roots.append((p, 4, MAX_ARCHIVE_BYTES))
            elif os.path.isfile(p) and p.lower().endswith(ARCHIVE_EXTS):
                roots.append((p, 1, MAX_ARCHIVE_BYTES))

    found = []
    seen_paths = set()
    scanned = []
    counter = [0, 0]   # entries, archives sniffed
    MAX_ARCHIVES = 80

    def add_entry(entry):
        key = os.path.realpath(entry['path'])
        if key in seen_paths:
            return
        seen_paths.add(key)
        found.append(entry)

    def add_archive(path, sniff_limit):
        if counter[1] >= MAX_ARCHIVES:
            return
        try:
            st = os.stat(path)
            if st.st_size > MAX_ARCHIVE_BYTES or st.st_size > sniff_limit:
                return
        except OSError:
            return
        counter[1] += 1
        info = _archive_markers(path)
        if not info.get('can_build'):
            return
        kind = 'archive'
        mods = info.get('module_names', [])
        dkms_info = info.get('dkms', {}) or {}
        desc = '压缩包内含 Makefile/Kbuild/dkms.conf'
        if mods:
            desc += '，模块：' + '、'.join(mods[:4])
        add_entry({
            'path': path, 'name': os.path.basename(path), 'kind': kind, 'kind_cn': KIND_CN[kind],
            'module_names': mods, 'dkms': dkms_info, 'has_dkms': info.get('has_dkms', False),
            'has_makefile': info.get('has_makefile', False), 'has_kbuild': info.get('has_kbuild', False),
            'mtime': st.st_mtime, 'source_kind': 'archive', 'desc': desc,
        })

    def scan_dir(d, depth, max_depth, sniff_limit):
        if counter[0] >= MAX_SCAN_ENTRIES:
            return
        entry = _dir_source_entry(d)
        if entry:
            add_entry(entry)
            return  # 不再向下钻，避免把子目录/o 文件目录当成新源码
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for ent in entries:
            if counter[0] >= MAX_SCAN_ENTRIES:
                return
            counter[0] += 1
            name = ent.name
            try:
                is_dir = ent.is_dir(follow_symlinks=False)
                is_file = ent.is_file(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if name.startswith('.') or name in SKIP_DIRS:
                    continue
                if name.startswith(KERNEL_PKG_PREFIXES):
                    continue
                if depth < max_depth:
                    scan_dir(ent.path, depth + 1, max_depth, sniff_limit)
            elif is_file and name.lower().endswith(ARCHIVE_EXTS):
                add_archive(ent.path, sniff_limit)

    for root, depth, sniff_limit in roots:
        if os.path.isfile(root):
            add_archive(root, sniff_limit)
            scanned.append(root)
            continue
        if not os.path.isdir(root):
            continue
        scanned.append(root)
        scan_dir(root, 0, depth, sniff_limit)

    def sort_key(e):
        prio = {'dkms': 0, 'kernel': 1, 'archive': 2, 'makefile': 3}.get(e['kind'], 9)
        # /usr/src 下的系统驱动源码排在前面
        sys_prio = 0 if e['path'].startswith('/usr/src') else 1
        return (prio, sys_prio, e['name'].lower())

    found.sort(key=sort_key)
    found = found[:limit]
    counts = {}
    for e in found:
        counts[e['kind']] = counts.get(e['kind'], 0) + 1
    if found:
        parts = []
        for k in ('dkms', 'kernel', 'archive', 'makefile'):
            if counts.get(k):
                parts.append('%s %d 个' % (KIND_CN[k], counts[k]))
        summary = '找到 %d 个驱动源码候选（%s）' % (len(found), '，'.join(parts))
    else:
        summary = '未在本机找到驱动源码候选；请先「识别硬件驱动」确认型号，再按「源码怎么找」获取源码'

    lines = [
        '# 本机驱动源码查找',
        '',
        '- 扫描位置：%s' % ('、'.join(scanned[:12]) + (' 等' if len(scanned) > 12 else '')),
        '- 找到候选：**%d 个**' % len(found),
        '',
    ]
    if found:
        lines.append('## 候选源码')
        lines.append('')
        for i, e in enumerate(found[:limit], 1):
            mods = '、'.join(e.get('module_names') or []) or '未解析到模块名'
            kind_cn = KIND_CN.get(e['kind'], e['kind'])
            lines.append('%d. **[%s]** `%s`' % (i, kind_cn, e['path']))
            lines.append('   - 模块：%s｜%s｜修改时间：%s' % (mods, e.get('desc', ''), _fmt_time(e.get('mtime', 0))))
        lines += ['', '## 下一步', '',
                  '- 在列表选中一行，点「查看源码」确认内容；',
                  '- 点「编译选中」，使用当前内核头文件编译；',
                  '- 系统自带的 DKMS 源码通常位于 `/usr/src/<包名>-<版本>`，可直接重新编译。']
    else:
        lines += ['## 没有找到源码？', '',
                  '- 先点「识别硬件驱动」，查看未绑定驱动的设备、候选模块名与设备 ID；',
                  '- 点「源码怎么找」查看厂商官网、GitHub、apt 源的查找方法和搜索关键词；',
                  '- 把下载的源码目录或压缩包放到 `~/下载`、`~/桌面`、`~/src` 或任意目录，再点「添加目录」/重新查找。']
    lines += ['', '> 查找过程只读，不会运行或修改源码。']
    return {
        'ok': True, 'sources': found, 'count': len(found), 'scanned': scanned,
        'summary': summary, 'text': '\n'.join(lines),
    }


# ---------------------------------------------------------------- 3. 硬件与缺失驱动识别
def parse_lspci(text):
    devices = []
    cur = None
    for raw in (text or '').splitlines():
        if not raw.strip():
            continue
        if not raw[0].isspace():
            s = raw.strip()
            m = re.match(r'^(\S+)\s+(.*)$', s)
            if not m:
                continue
            slot, rest = m.group(1), m.group(2)
            ids = re.findall(r'\[([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\]', rest)
            vid, did = (ids[-1][0].lower(), ids[-1][1].lower()) if ids else ('', '')
            cls_m = re.search(r'\[([0-9a-fA-F]{4})\]\s*:', rest)
            class_code = cls_m.group(1).lower() if cls_m else ''
            desc = re.sub(r'\s*\[[0-9a-fA-F]{4}:[0-9a-fA-F]{4}\]\s*$', '', rest)
            desc = re.sub(r'\s*\[[0-9a-fA-F]{4}\]\s*:', ':', desc)
            cur = {'slot': slot, 'desc': desc.strip(), 'class_code': class_code,
                   'vendor': vid, 'device': did, 'driver': '', 'modules': [], 'subsystem': ''}
            devices.append(cur)
        elif cur is not None:
            s = raw.strip()
            if s.startswith('Kernel driver in use:'):
                cur['driver'] = s.split(':', 1)[1].strip()
            elif s.startswith('Kernel modules:'):
                cur['modules'] = [x.strip() for x in s.split(':', 1)[1].split(',') if x.strip()]
            elif s.startswith('Subsystem:'):
                cur['subsystem'] = s.split(':', 1)[1].strip()
    return devices


def parse_lsusb(text):
    out = []
    for raw in (text or '').splitlines():
        m = re.match(r'^Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\s*(.*)$', raw.strip())
        if m:
            out.append({'bus': m.group(1), 'device': m.group(2), 'vendor': m.group(3).lower(),
                        'product': m.group(4).lower(), 'desc': m.group(5).strip()})
    return out


def _is_missing_important(dev):
    if dev.get('driver'):
        return False
    cls = dev.get('class_code', '')
    head = cls[:2]
    if head in ('01', '02', '03', '04', '0c', '0d'):
        return True
    desc = (dev.get('desc') or '').lower()
    return any(k in desc for k in ('network', 'ethernet', 'wireless', 'wlan', 'vga', 'display',
                                   'audio', 'multimedia', 'sata', 'nvme', 'usb', 'bluetooth'))


def search_links(keyword):
    kw = (keyword or '').strip()
    if not kw:
        return {}
    q_driver = quote_plus(kw + ' linux driver kernel')
    return {
        'github': 'https://github.com/search?q=%s&type=repositories' % q_driver,
        'gitee': 'https://search.gitee.com/?q=%s&type=repository' % quote_plus(kw + ' linux 驱动'),
        'bing': 'https://www.bing.com/search?q=%s' % quote_plus(kw + ' 驱动 源码 linux'),
    }


def search_packages(keyword, limit=6):
    kw = re.sub(r'[^A-Za-z0-9._+-]', ' ', keyword or '').strip()
    kw = kw.split()[0] if kw else ''
    if not kw or not core.has('apt-cache'):
        return []
    rc, out = core.sh('apt-cache search %s 2>/dev/null | head -%d' % (_q(kw), max(1, limit)), 15)
    res = []
    for line in out.splitlines():
        if ' - ' in line:
            name, desc = line.split(' - ', 1)
            res.append({'name': name.strip(), 'desc': desc.strip()})
    return res[:limit]


def _guess_keywords(dev):
    mods = list(dev.get('modules') or [])
    kws = list(mods)
    if dev.get('vendor') and dev.get('device'):
        kws.append('%s:%s' % (dev['vendor'], dev['device']))
    desc = dev.get('desc', '')
    # 取描述中冒号后的型号文字（去掉 generic 词）
    tail = desc.split(':', 1)[-1].strip()
    tail = re.sub(r'\[[^\]]*\]', '', tail).strip()
    words = [w for w in re.split(r'\s+', tail) if len(w) > 2][:4]
    if words:
        kws.append(' '.join(words))
    return _dedupe(kws)


def hardware_drivers(lspci_text=None, lsusb_text=None, sources=None):
    """识别 PCI/USB 设备、当前驱动与未绑定驱动的设备，并给出找源码建议。"""
    rel = core.sh('uname -r')[1].strip() or '未知'
    if lspci_text is None:
        lspci_text = core.sh('lspci -nnk 2>/dev/null', 20)[1] if core.has('lspci') else ''
    if lsusb_text is None:
        lsusb_text = core.sh('lsusb 2>/dev/null', 15)[1] if core.has('lsusb') else ''
    devices = parse_lspci(lspci_text)
    usb = parse_lsusb(lsusb_text)
    missing = []
    for d in devices:
        if not _is_missing_important(d):
            continue
        kws = _guess_keywords(d)
        search_kw = (d.get('modules') or [''])[0] or (kws[0] if kws else d.get('desc', ''))
        packages = []
        if d.get('modules'):
            packages = search_packages(d['modules'][0], limit=5)
        elif d.get('vendor') and d.get('device'):
            packages = search_packages('%s:%s' % (d['vendor'], d['device']), limit=3)
        local = []
        for s in (sources or []):
            mods = [m.lower() for m in (s.get('module_names') or [])]
            name = (s.get('name') or '').lower()
            hit = False
            for m in (d.get('modules') or []):
                ml = m.lower()
                if ml in mods or ml in name:
                    hit = True
            if hit:
                local.append(s.get('path', ''))
        item = {
            'slot': d.get('slot', ''), 'name': d.get('desc', ''), 'class_code': d.get('class_code', ''),
            'vendor_device': '%s:%s' % (d.get('vendor', ''), d.get('device', '')),
            'modules': d.get('modules', []), 'keywords': kws, 'search_keyword': search_kw,
            'packages': packages, 'local_sources': _dedupe(local),
            'links': search_links(search_kw),
            'reason': ('内核未绑定驱动；系统列出候选模块：%s' % '、'.join(d.get('modules') or []))
                      if d.get('modules') else '内核未绑定驱动，且系统未列出候选模块；需按设备 ID 查厂商驱动',
        }
        missing.append(item)

    if devices:
        summary = '检测到 PCI 设备 %d 个、USB 设备 %d 个；未绑定驱动的重点设备 %d 个' % (
            len(devices), len(usb), len(missing))
    else:
        summary = '未能读取 PCI 设备信息（lspci 不可用或无输出）；USB 设备 %d 个' % len(usb)
    if missing:
        summary += '：' + '、'.join('%s（%s）' % (m['name'].split(':', 1)[-1].strip()[:26], m['slot']) for m in missing[:3])

    lines = ['# 硬件与缺失驱动识别', '', '- 内核：`%s`' % rel,
             '- PCI 设备：%d 个｜USB 设备：%d 个｜未绑定驱动的重点设备：**%d 个**' % (len(devices), len(usb), len(missing)), '']
    if missing:
        lines += ['## 未绑定驱动的设备', '']
        for i, m in enumerate(missing, 1):
            lines.append('### %d. %s' % (i, m['name']))
            lines.append('- 总线位置：`%s`｜设备 ID：`%s`｜类代码：`%s`' % (m['slot'], m['vendor_device'], m['class_code']))
            lines.append('- 情况：%s' % m['reason'])
            if m['modules']:
                lines.append('- 可尝试：`sudo modprobe %s`（先确认模块已安装；若无效或提示找不到模块，再找源码/驱动包）' % m['modules'][0])
            if m['packages']:
                lines.append('- apt 源候选包：%s' % '、'.join('%s（%s）' % (p['name'], p['desc'][:36]) for p in m['packages']))
            if m['local_sources']:
                lines.append('- 本机已找到匹配源码：%s' % '、'.join('`%s`' % p for p in m['local_sources']))
            lines.append('- 搜索关键词：`%s`' % m['search_keyword'])
            for label, url in (('GitHub', (m.get('links') or {}).get('github')),
                               ('Gitee', (m.get('links') or {}).get('gitee')),
                               ('Bing', (m.get('links') or {}).get('bing'))):
                if url:
                    lines.append('  - %s：%s' % (label, url))
            lines.append('')
        lines += ['> 建议先试 apt 包（`sudo apt install <包名>`）或内核自带模块；都没有再下载源码，'
                  '放进 `~/下载` 后点「查找驱动源码」编译。', '']
    elif devices:
        lines += ['## 结论', '', '- PCI 设备均已有内核驱动绑定，未发现需要额外找驱动的重点设备。',
                  '- 若某个外设（如 USB 无线网卡、蓝牙、打印机）工作异常，请把型号或 `lsusb` 输出拿到「源码怎么找」中按关键词搜索。', '']
    if devices:
        lines += ['## PCI 设备与当前驱动', '']
        for d in devices:
            drv = d.get('driver') or '（未绑定）'
            mods = '、'.join(d.get('modules') or [])
            lines.append('- `%s` %s → 当前驱动：**%s**%s' % (d.get('slot', ''), d.get('desc', ''), drv,
                                                          ('（候选：%s）' % mods) if mods else ''))
        lines.append('')
    if usb:
        lines += ['## USB 设备', '']
        for u in usb:
            lines.append('- Bus %s Device %s：`%s:%s` %s' % (u['bus'], u['device'], u['vendor'], u['product'], u['desc']))
        lines.append('')
    lines.append('> 本页只读检测，不会修改驱动或加载模块。')
    return {
        'ok': True, 'kernel': rel, 'devices': devices, 'usb': usb, 'missing': missing,
        'summary': summary, 'text': '\n'.join(lines),
    }


# ---------------------------------------------------------------- 4. 源码查找指南
def source_guide():
    return '\n'.join([
        '# 驱动源码怎么找（银河麒麟 V10）',
        '',
        '## 第一步：先确认缺什么驱动',
        '',
        '- 在「驱动编译」点「识别硬件驱动」，或手工执行：',
        '  ```',
        '  lspci -nnk | grep -A3 -E "Network|Ethernet|Wireless|VGA|Audio|SATA"',
        '  lsusb',
        '  dmesg | grep -iE "firmware|wireless|wifi|driver|failed" | tail -30',
        '  nmcli device status',
        '  ```',
        '- 记录：设备型号、设备 ID（形如 `10ec:c821`）、`Kernel driver in use` 是否有值、`Kernel modules` 候选项。',
        '',
        '## 第二步：优先找现成驱动包（不用编译）',
        '',
        '- 查 apt 源：`apt-cache search <型号或模块名>`，例如 `apt-cache search rtl8821ce`、`apt-cache search realtek-wifi`；',
        '- 查已装 DKMS：`dkms status`、`dpkg -l | grep -i dkms`；',
        '- 若找到包，优先 `sudo apt install <包名>`；麒麟官方源里的 `*-dkms` 包会随内核升级自动重编。',
        '',
        '## 第三步：找源码的几条路',
        '',
        '1. **本机已有源码**：`/usr/src` 下常见已装 DKMS 源码（如 `realtek-wifi-*`、`amdgpu-*`）；',
        '   点「查找驱动源码」会自动扫描 `/usr/src`、`/opt`、`~/下载`、`~/桌面`、`~/src` 等目录。',
        '2. **厂商官网**：按「芯片型号 + Linux 驱动」搜，下载后得到 `.tar.gz/.zip` 或源码目录，放到 `~/下载`。',
        '3. **GitHub / Gitee**：搜索 `<模块名> linux driver`、`<vendor>:<device> linux driver`、',
        '   `<芯片型号> kernel 5.4`；例如 `rtl8821ce linux driver`。找到后优先看 README 支持的内核版本与编译命令。',
        '4. **发行版源码**：若已启用 `deb-src`，可用 `sudo apt-get source <包名>`；',
        '   Linux 内核驱动源码也可用 `sudo apt install linux-source-5.4.0`（或对应版本）查阅。',
        '5. **离线/内网**：在同版本能联网的麒麟电脑上下载源码或 `.deb`，拷贝到本机 `~/下载` 或 `/opt`。',
        '',
        '## 第四步：编译前环境准备',
        '',
        '- 必须安装与当前运行内核完全一致的头文件：',
        '  `sudo apt install linux-headers-$(uname -r)`（也可装 `linux-headers-generic`）；',
        '- 编译器与构建工具：`sudo apt install build-essential`（含 gcc、make）；',
        '- 可选：`sudo apt install dkms`；',
        '- 验证：`ls /lib/modules/$(uname -r)/build/Makefile` 应存在；本工具「检查环境」也会逐项检查。',
        '',
        '## 第五步：编译、安装、加载',
        '',
        '1. 把源码放到 `~/下载` 或任意目录，点「查找驱动源码」；压缩包也可以直接选中编译；',
        '2. 选中源码 →「查看源码」确认模块名与 Makefile/Kbuild →「编译选中」；',
        '3. 编译成功后，产物 `.ko` 显示在日志与报告中；点「安装模块」安装到 `/lib/modules/<内核>/extra/` 并执行 `depmod`；',
        '4. 点「加载模块」执行 `modprobe <模块名>`；也可重启后自动按需加载；',
        '5. 安装前会备份系统中同名 `.ko` 到 `/var/lib/kylinops/backups/driver_modules/`（管理员权限）。',
        '',
        '## 常见问题',
        '',
        '- **提示缺少头文件**：多数是内核升级后旧头文件不匹配；联网装 `linux-headers-$(uname -r)`，或离线找同版本 deb。',
        '- **编译报 `No such file or directory: linux/...h`**：头文件缺失或版本不对；先看「检查环境」。',
        '- **报 `No rule to make target`**：源码 Makefile 不是标准 kbuild 外编格式；看源码 README，可能需要指定 `KERNELDIR` 或使用 DKMS 方式。',
        '- **模块加载失败 `Invalid module format`**：vermagic 与当前内核不一致，必须用当前内核头文件重编。',
        '- **安全启动 / 模块签名**：若系统启用了模块签名强制，未签名模块可能被拒绝加载；需要按单位安全策略签名或关闭校验。',
        '- 本工具**不会自动联网下载源码、不会自动安装驱动**；所有下载与安装前都有确认，安装动作需要管理员权限。',
    ])


# ---------------------------------------------------------------- 5. 压缩包与编译
def _safe_extract(path, dest):
    core.ensure_dir(dest)
    if path.lower().endswith('.zip'):
        with zipfile.ZipFile(path, 'r') as zf:
            for n in zf.namelist():
                p = os.path.normpath(n)
                if p.startswith('..') or os.path.isabs(p):
                    raise ValueError('压缩包包含不安全路径：%s' % n)
            zf.extractall(dest)
        return
    with tarfile.open(path, 'r:*') as tf:
        members = tf.getmembers()
        for m in members:
            p = os.path.normpath(m.name)
            if p.startswith('..') or os.path.isabs(p):
                raise ValueError('压缩包包含不安全路径：%s' % m.name)
            if m.issym() or m.islnk():
                # 允许内部相对链接，但目标也不能跳出
                lp = os.path.normpath(m.linkname)
                if lp.startswith('..') or os.path.isabs(lp):
                    raise ValueError('压缩包包含不安全链接：%s' % m.name)
        tf.extractall(dest)


def _find_entry_root(base):
    """在解压目录中找到含 Makefile/Kbuild/dkms.conf 的源码根目录。"""
    if _dir_source_entry(base):
        return base
    try:
        children = [os.path.join(base, n) for n in sorted(os.listdir(base))]
    except OSError:
        children = []
    for p in children:
        if os.path.isdir(p) and not os.path.basename(p).startswith('__MACOSX'):
            if _dir_source_entry(p):
                return p
    # 再向下找两层
    for root, dirs, files in os.walk(base):
        rel = os.path.relpath(root, base)
        if rel.count(os.sep) >= 2:
            dirs[:] = []
        if files and (('Makefile' in files) or ('Kbuild' in files) or ('dkms.conf' in files)):
            if _dir_source_entry(root):
                return root
    return base


def extract_archive(path, dest=None):
    if dest is None:
        stamp = time.strftime('%Y%m%d-%H%M%S')
        dest = os.path.join(_work_dir(), 'src-%s' % stamp)
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(_work_dir(), 'src-%s-%d' % (stamp, n))
    _safe_extract(path, dest)
    return _find_entry_root(dest)


def _find_kos(src):
    kos = []
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ('.git', '__pycache__', 'node_modules')]
        if os.path.relpath(root, src).count(os.sep) >= 5:
            dirs[:] = []
        for f in files:
            if f.endswith('.ko'):
                kos.append(os.path.join(root, f))
    return kos


def _modinfo(ko):
    info = {'name': '', 'vermagic': '', 'description': '', 'license': '', 'version': ''}
    for key in list(info.keys()):
        rc, out = core.sh('modinfo -F %s %s 2>/dev/null' % (key, _q(ko)), 10)
        val = out.strip().splitlines()
        info[key] = val[0].strip() if val else ''
    if not info['name']:
        info['name'] = os.path.basename(ko)[:-3] if ko.endswith('.ko') else os.path.basename(ko)
    try:
        info['size'] = os.path.getsize(ko)
    except OSError:
        info['size'] = 0
    info['path'] = ko
    return info


def _diagnose_build_error(log):
    hints = []
    low = (log or '').lower()
    if 'no such file or directory' in low and ('linux/' in low or 'include/' in low or 'autoconf.h' in low):
        hints.append('缺少内核头文件或头文件与当前内核不匹配：点「检查环境」，安装 linux-headers-$(uname -r) 后重试')
    if 'gcc: command not found' in low or 'gcc: not found' in low or 'make: command not found' in low:
        hints.append('缺少编译器或 make：sudo apt install build-essential')
    if 'no rule to make target' in low:
        hints.append('Makefile 不是标准 kbuild 外编格式（或缺少 Kbuild/obj-m）：查看源码 README 的编译方法，可能需要指定 KERNELDIR 或使用 DKMS')
    if 'permission denied' in low:
        hints.append('权限不足：确认源码目录和输出目录可写（或换到用户有权限的目录）')
    if 'invalid module format' in low or 'version magic' in low:
        hints.append('模块与当前内核版本不匹配：必须用当前运行内核对应的头文件重新编译')
    if 'modpost' in low and 'error' in low:
        hints.append('modpost 阶段失败：常见为符号未导出/依赖模块缺失，请核对源码支持的内核版本与配置')
    # 抓取第一条明确 error 行
    errs = [l.strip() for l in (log or '').splitlines() if re.search(r'\berror:|错误：', l, re.I)]
    if errs and not hints:
        hints.append('编译报错：%s' % errs[0][:160])
    if not hints:
        hints.append('查看编译日志末尾定位具体报错；也可把日志发给维护人员分析')
    return _dedupe(hints)


def build_module(path, kernel=None, clean=False, timeout=600):
    """使用当前内核头文件编译驱动源码（目录或压缩包），返回结构化结果与 Markdown 报告。"""
    start = time.time()
    info = inspect_source(path)
    if not info.get('ok'):
        return {'ok': False, 'error': info.get('summary', '源码不可用'), 'error_hint': [info.get('summary', '')],
                'source': info.get('path', ''), 'kernel': kernel or '', 'command': '', 'log': '',
                'log_tail': '', 'log_path': '', 'modules': [], 'ko_files': [], 'risks': [], 'advices': [],
                'elapsed': 0, 'summary': info.get('summary', '源码不可用'), 'text': info.get('text', '')}

    rel = (kernel or core.sh('uname -r')[1].strip() or '')
    build_dir = '/lib/modules/%s/build' % rel
    if not (os.path.isdir(build_dir) and os.path.isfile(os.path.join(build_dir, 'Makefile'))):
        alt = '/usr/src/linux-headers-%s' % rel
        if os.path.isdir(alt) and os.path.isfile(os.path.join(alt, 'Makefile')):
            build_dir = alt
        else:
            env = env_check(kernel=rel)
            msg = '缺少内核头文件：未找到 /lib/modules/%s/build（或 /usr/src/linux-headers-%s）' % (rel, rel)
            lines = ['# 驱动编译失败', '', '- 源码：`%s`' % info['path'], '- 内核：`%s`' % rel,
                     '', '## 失败原因', '', '- %s' % msg, '', '## 解决建议', '']
            for a in env.get('advices', []):
                lines.append('- %s' % a)
            return {'ok': False, 'error': msg, 'error_hint': [msg], 'source': info['path'], 'src': info['path'],
                    'kernel': rel, 'build_dir': build_dir, 'command': '', 'log': '', 'log_tail': '',
                    'log_path': '', 'modules': [], 'ko_files': [], 'risks': [msg], 'advices': env.get('advices', []),
                    'elapsed': time.time() - start,
                    'summary': '编译失败：缺少内核头文件（%s）' % rel, 'text': '\n'.join(lines)}

    src = info['path']
    extracted = ''
    if info.get('source_kind') == 'archive':
        try:
            src = extract_archive(info['path'])
            extracted = src
        except Exception as exc:  # noqa
            msg = '压缩包解压失败：%s' % exc
            return {'ok': False, 'error': msg, 'error_hint': [msg], 'source': info['path'], 'src': '',
                    'kernel': rel, 'build_dir': build_dir, 'command': '', 'log': '', 'log_tail': '',
                    'log_path': '', 'modules': [], 'ko_files': [], 'risks': [msg], 'advices': [],
                    'elapsed': time.time() - start, 'summary': msg,
                    'text': '# 驱动编译失败\n\n- 源码：`%s`\n- 原因：%s' % (info['path'], msg)}

    src_info = _inspect_dir(src)
    has_make = bool(src_info.get('has_makefile'))
    has_kbuild = bool(src_info.get('has_kbuild'))
    has_dkms = bool(src_info.get('has_dkms'))
    mods = src_info.get('module_names', [])
    if not (has_make or has_kbuild or has_dkms):
        msg = '源码目录中没有 Makefile / Kbuild / dkms.conf，无法确定编译入口'
        return {'ok': False, 'error': msg, 'error_hint': [msg], 'source': info['path'], 'src': src,
                'kernel': rel, 'build_dir': build_dir, 'command': '', 'log': '', 'log_tail': '',
                'log_path': '', 'modules': [], 'ko_files': [], 'risks': [msg], 'advices': [],
                'elapsed': time.time() - start, 'summary': '编译失败：%s' % msg,
                'text': '# 驱动编译失败\n\n- 源码：`%s`\n- 原因：%s' % (info['path'], msg)}

    log_parts = []
    commands = []
    if clean and (mods or has_kbuild or has_dkms):
        c1 = 'make -C %s M=%s clean' % (_q(build_dir), _q(src))
        commands.append(c1)
        rc_c, out_c = core.sh(c1, timeout=90, cwd=src)
        log_parts.append('$ %s\n%s' % (c1, out_c or ''))

    if mods or has_kbuild:
        cmd = 'make -C %s M=%s modules' % (_q(build_dir), _q(src))
    elif has_dkms:
        # DKMS 源码通常有自定义 Makefile，先试标准外编，失败再试包内 make
        cmd = 'make -C %s M=%s modules' % (_q(build_dir), _q(src))
    else:
        cmd = 'make -C %s KDIR=%s KERNELDIR=%s KERNELRELEASE=%s' % (
            _q(src), _q(build_dir), _q(build_dir), _q(rel))

    commands.append(cmd)
    rc, out = core.sh(cmd, timeout=timeout, cwd=src)
    log_parts.append('$ %s\n%s' % (cmd, out or ''))

    # DKMS 源码且没有 obj-m/Kbuild：标准外编失败时，回退到源码自带 Makefile
    if rc != 0 and has_dkms and not mods and not has_kbuild:
        cmd2 = 'make -C %s KDIR=%s KERNELDIR=%s KERNELRELEASE=%s' % (
            _q(src), _q(build_dir), _q(build_dir), _q(rel))
        commands.append(cmd2)
        rc2, out2 = core.sh(cmd2, timeout=timeout, cwd=src)
        log_parts.append('$ %s\n%s' % (cmd2, out2 or ''))
        rc, out = rc2, out2
        cmd = cmd2

    full_log = '\n'.join(log_parts)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    try:
        log_dir = os.path.join(_work_dir(), 'logs')
        core.ensure_dir(log_dir)
        log_path = os.path.join(log_dir, 'build-%s.log' % stamp)
        n = 1
        while os.path.exists(log_path):
            n += 1
            log_path = os.path.join(log_dir, 'build-%s-%d.log' % (stamp, n))
        with open(log_path, 'w', encoding='utf-8', errors='replace') as fp:
            fp.write('源码：%s\n内核：%s\n命令：%s\n返回码：%s\n\n%s' % (info['path'], rel, ' && '.join(commands), rc, full_log))
    except Exception:
        log_path = ''

    all_kos = _find_kos(src)
    recent = []
    for k in all_kos:
        try:
            if os.path.getmtime(k) >= start - 2:
                recent.append(k)
        except OSError:
            pass
    use_kos = recent if rc == 0 and recent else (all_kos if rc == 0 else [])
    modules = []
    for k in sorted(use_kos, key=lambda x: os.path.getmtime(x) if os.path.exists(x) else 0, reverse=True):
        m = _modinfo(k)
        modules.append(m)
    ok = (rc == 0 and len(modules) > 0)
    error_hint = []
    if ok:
        error_hint = []
    elif rc == 0:
        error_hint = ['编译命令返回成功，但没有找到 .ko 文件：该源码可能不是内核模块，或 Makefile 未真正构建模块']
    else:
        error_hint = _diagnose_build_error(full_log)

    risks = []
    advices = []
    if ok:
        advices.append('点「安装模块」可把 .ko 安装到 /lib/modules/%s/extra/ 并执行 depmod' % rel)
        advices.append('安装后点「加载模块」执行 modprobe；若系统启用安全启动/模块签名，未签名模块可能无法加载')
        if len(modules) > 1:
            advices.append('本次生成多个 .ko，安装时可选择需要的模块')
    else:
        risks.append('编译未成功（rc=%s）' % rc)
        advices.extend(error_hint)

    if ok:
        names = '、'.join(m['name'] for m in modules)
        summary = '编译成功：%s（内核 %s，耗时 %.1fs）' % (names, rel, time.time() - start)
    else:
        summary = '编译失败（rc=%s，耗时 %.1fs）' % (rc, time.time() - start)

    lines = ['# 驱动编译结果', '',
             '- 源码：`%s`' % info['path'],
             '- 编译目录：`%s`' % src,
             '- 内核：`%s`' % rel,
             '- 内核头文件：`%s`' % build_dir,
             '- 结果：**%s**' % ('成功' if ok else '失败（rc=%s）' % rc),
             '- 耗时：%.1f 秒' % (time.time() - start),
             '', '## 执行命令', '']
    for c in commands:
        lines.append('- `%s`' % c)
    if modules:
        lines += ['', '## 编译产物']
        for m in modules:
            lines.append('- `%s`' % m['path'])
            lines.append('  - 模块名：%s｜大小：%s｜vermagic：%s' % (
                m['name'], core.human_size(m['size']), m['vermagic'] or '—'))
            if m.get('description'):
                lines.append('  - 描述：%s' % m['description'])
    if risks:
        lines += ['', '## 风险']
        for r in risks:
            lines.append('- %s' % r)
    if advices:
        lines += ['', '## 建议']
        for a in advices:
            lines.append('- %s' % a)
    if full_log.strip():
        lines += ['', '## 编译日志（末尾）', '', '```text', _tail(full_log, lines=35, max_chars=3500), '```']
    if log_path:
        lines += ['', '> 完整日志：`%s`' % log_path]
    lines += ['', '> 编译只写源码目录（压缩包会解压到工作目录）并生成 .ko，不会安装或加载模块。']

    result = {
        'ok': ok, 'rc': rc, 'source': info['path'], 'src': src, 'extracted_dir': extracted,
        'kernel': rel, 'build_dir': build_dir, 'commands': commands, 'command': ' && '.join(commands),
        'log': full_log, 'log_tail': _tail(full_log), 'log_path': log_path,
        'modules': modules, 'ko_files': [m['path'] for m in modules],
        'risks': risks, 'advices': advices, 'error_hint': error_hint,
        'elapsed': round(time.time() - start, 2), 'summary': summary, 'text': '\n'.join(lines),
    }
    try:
        with open(os.path.join(_work_dir(), 'last_build.json'), 'w', encoding='utf-8') as fp:
            json.dump({
                'time': stamp, 'source': info['path'], 'src': src, 'kernel': rel, 'ok': ok,
                'modules': modules, 'command': result['command'], 'log_path': log_path,
            }, fp, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return result


# ---------------------------------------------------------------- 6. 安装 / 加载 / 卸载
def _read_installed_records():
    path = os.path.join(_work_dir(), 'installed.jsonl')
    out = []
    if os.path.isfile(path):
        for line in _read_text(path, 1024 * 512).splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def install_module(ko_path, kernel=None, load=False, backup=True):
    """把编译好的 .ko 安装到 /lib/modules/<kernel>/extra/<name>/ 并 depmod。需要 root。"""
    if not core.is_root():
        msg = '安装驱动模块需要管理员权限（请以管理员模式运行本程序，或使用 sudo 执行）'
        return {'ok': False, 'installed': False, 'error': msg, 'summary': msg, 'text': '# 安装失败\n\n%s' % msg}
    if not ko_path or not os.path.isfile(ko_path):
        msg = '模块文件不存在：%s' % (ko_path or '（空）')
        return {'ok': False, 'installed': False, 'error': msg, 'summary': msg, 'text': '# 安装失败\n\n%s' % msg}
    ko_path = os.path.abspath(ko_path)
    rel = kernel or core.sh('uname -r')[1].strip()
    md = _modinfo(ko_path)
    name = md['name']
    vermagic = md['vermagic']
    vm_kernel = vermagic.split()[0] if vermagic else ''
    if not vermagic or vm_kernel != rel:
        msg = '模块 vermagic（%s）与目标内核（%s）不一致，不能安装；请用当前内核头文件重新编译' % (vermagic or '未知', rel)
        core.audit('安装驱动模块', '%s: %s' % (ko_path, msg), False, target=ko_path)
        return {'ok': False, 'installed': False, 'error': msg, 'summary': msg,
                'text': '# 安装失败\n\n- 模块：`%s`\n- 原因：%s' % (ko_path, msg)}
    dest_dir = '/lib/modules/%s/extra/%s' % (rel, name)
    dest = os.path.join(dest_dir, os.path.basename(ko_path))
    stamp = time.strftime('%Y%m%d-%H%M%S')
    backups = []
    if backup:
        bdir = os.path.join(core.BACKUP_DIR, 'driver_modules', stamp)
        try:
            # 备份系统中已有的同名模块（含 extra 内旧文件）
            for root, dirs, files in os.walk('/lib/modules/%s' % rel):
                for f in files:
                    if f != os.path.basename(ko_path):
                        continue
                    src_old = os.path.join(root, f)
                    relp = os.path.relpath(src_old, '/lib/modules/%s' % rel)
                    dst = os.path.join(bdir, relp)
                    core.ensure_dir(os.path.dirname(dst))
                    shutil.copy2(src_old, dst)
                    backups.append(dst)
        except Exception:
            pass
    old_existed = os.path.exists(dest)
    try:
        core.ensure_dir(dest_dir)
        if old_existed and backup:
            try:
                bdir2 = os.path.join(core.BACKUP_DIR, 'driver_modules', stamp)
                core.ensure_dir(os.path.join(bdir2, 'extra', name))
                shutil.copy2(dest, os.path.join(bdir2, 'extra', name, os.path.basename(dest)))
            except Exception:
                pass
        shutil.copy2(ko_path, dest)
        os.chmod(dest, 0o644)
    except Exception as exc:  # noqa
        msg = '复制模块失败：%s' % exc
        core.audit('安装驱动模块', '%s: %s' % (ko_path, msg), False, target=ko_path)
        return {'ok': False, 'installed': False, 'error': msg, 'summary': msg,
                'text': '# 安装失败\n\n- 模块：`%s`\n- 原因：%s' % (ko_path, msg)}
    rc_d, out_d = core.sh('depmod -a %s' % _q(rel), 60)
    load_ok = True
    out_l = ''
    if load:
        rc_l, out_l = core.sh('modprobe %s' % _q(name), 30)
        load_ok = (rc_l == 0)
    ok = (rc_d == 0)
    summary = '已安装模块 %s 到 %s（depmod：%s）%s' % (
        name, dest, '成功' if rc_d == 0 else '失败(rc=%s)' % rc_d,
        ('，modprobe：%s' % ('成功' if load_ok else '失败')) if load else '')
    try:
        with open(os.path.join(_work_dir(), 'installed.jsonl'), 'a', encoding='utf-8') as fp:
            fp.write(json.dumps({
                'time': stamp, 'kernel': rel, 'name': name, 'vermagic': vermagic,
                'source': ko_path, 'installed_path': dest, 'backups': backups,
                'depmod_ok': rc_d == 0, 'loaded': bool(load and load_ok),
            }, ensure_ascii=False) + '\n')
    except Exception:
        pass
    core.audit('安装驱动模块', '%s -> %s' % (ko_path, dest), ok, target=dest)
    lines = ['# 驱动模块安装结果', '',
             '- 模块名：`%s`' % name,
             '- 源文件：`%s`' % ko_path,
             '- 安装位置：`%s`' % dest,
             '- 目标内核：`%s`（vermagic 校验通过）' % rel,
             '- depmod：%s' % ('成功' if rc_d == 0 else '失败（rc=%s）' % rc_d)]
    if backups:
        lines.append('- 已备份原同名模块：%s' % '、'.join('`%s`' % b for b in backups[:8]))
    lines += ['- 加载模块：%s' % (('已执行 modprobe，' + ('成功' if load_ok else '失败')) if load else '未执行（可点「加载模块」）')]
    if not load_ok and out_l.strip():
        lines += ['', '## modprobe 输出', '', '```text', _tail(out_l, lines=15), '```']
    if rc_d != 0 and out_d.strip():
        lines += ['', '## depmod 输出', '', '```text', _tail(out_d, lines=15), '```']
    lines += ['', '> 安装后可在「驱动备份」做一次备份；卸载可执行 `sudo rm <安装位置> && sudo depmod -a` 后重启。']
    return {'ok': ok, 'installed': rc_d == 0, 'load_ok': load_ok if load else None, 'name': name,
            'kernel': rel, 'installed_path': dest, 'backups': backups, 'vermagic': vermagic,
            'depmod_out': out_d, 'load_out': out_l, 'summary': summary, 'text': '\n'.join(lines)}


def load_module(name):
    if not name:
        return {'ok': False, 'summary': '模块名为空', 'output': ''}
    rc, out = core.sh('modprobe %s 2>&1' % _q(name), 30)
    ok = rc == 0
    if ok:
        core.audit('加载驱动模块', name, True, target=name)
    return {'ok': ok, 'summary': ('模块 %s 已加载' % name) if ok else ('加载模块 %s 失败（rc=%s）' % (name, rc)),
            'output': out.strip()}


def uninstall_module(name, kernel=None, unload=True):
    """卸载本工具安装到 extra 的模块（清理测试或回退用）。"""
    if not core.is_root():
        return {'ok': False, 'summary': '卸载驱动模块需要管理员权限'}
    rel = kernel or core.sh('uname -r')[1].strip()
    rec = None
    for r in reversed(_read_installed_records()):
        if r.get('name') == name and r.get('kernel') == rel:
            rec = r
            break
    path = rec.get('installed_path') if rec else ''
    if not (path and os.path.isfile(path)):
        # 回退查找 extra/<name> 下的同名 .ko
        d = '/lib/modules/%s/extra/%s' % (rel, name)
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith('.ko'):
                    path = os.path.join(d, f)
                    break
    if not (path and os.path.isfile(path)):
        return {'ok': False, 'summary': '未找到由本工具安装的模块 %s（内核 %s）' % (name, rel)}
    out = ''
    if unload:
        rc_u, out = core.sh('modprobe -r %s 2>&1' % _q(name), 30)
    try:
        os.remove(path)
        d = os.path.dirname(path)
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
    except Exception as exc:  # noqa
        return {'ok': False, 'summary': '删除模块文件失败：%s' % exc}
    rc_d, out_d = core.sh('depmod -a %s' % _q(rel), 60)
    ok = rc_d == 0
    core.audit('卸载驱动模块', '%s (%s)' % (path, rel), ok, target=path)
    return {'ok': ok, 'summary': ('已卸载模块 %s 并执行 depmod' % name) if ok else ('已删除文件但 depmod 失败：%s' % out_d),
            'path': path, 'output': (out + '\n' + out_d).strip()}


def last_build():
    try:
        with open(os.path.join(_work_dir(), 'last_build.json'), 'r', encoding='utf-8') as fp:
            return json.load(fp)
    except Exception:
        return {}