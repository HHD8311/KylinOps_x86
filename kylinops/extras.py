# -*- coding: utf-8 -*-
"""对照「运维总管 V9.0」补齐的麒麟实现：
自定义知识（教它更聪明）、设备登记（扫描搭档）、网络打印机发现/驱动安装（打印雷达）、
USB 安全移除与授权诊断（USB 值守）、无线连接（网络管家）、日志修复建议（日志哨兵）、
网络栈/时间同步修复（系统修复）。
"""

import glob
import ipaddress
import json
import os
import re
import time
from urllib.parse import urlparse

from . import core


def _q(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def _state(name):
    core.ensure_dir(core.STATE_DIR)
    return os.path.join(core.STATE_DIR, name)


# ================================================================ 智能问答：自定义知识
def load_custom_kb():
    try:
        with open(_state('qa.json'), 'r', encoding='utf-8') as fp:
            data = json.load(fp)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_custom_kb(items):
    try:
        with open(_state('qa.json'), 'w', encoding='utf-8') as fp:
            json.dump(items, fp, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def add_custom_kb(q, a, tags='', cmd=''):
    """“教它一条”：把用户写的问答存到本地 JSON，下次查找即生效。"""
    q, a = (q or '').strip(), (a or '').strip()
    if not q or not a:
        return None
    items = load_custom_kb()
    entry = {'id': 'custom-%d' % int(time.time() * 1000), 'q': q, 'a': a,
             'tags': ((tags or '') + ' 自定义').strip(), 'custom': True}
    entry['cmds'] = [('执行', cmd.strip(), False)] if (cmd or '').strip() else []
    items.insert(0, entry)
    save_custom_kb(items)
    return entry


def remove_custom_kb(entry_id):
    items = [e for e in load_custom_kb() if e.get('id') != entry_id]
    return save_custom_kb(items)


# ================================================================ 扫描搭档：设备登记 / 一键配置
def load_devices():
    try:
        with open(_state('devices.json'), 'r', encoding='utf-8') as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_devices(data):
    try:
        with open(_state('devices.json'), 'w', encoding='utf-8') as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def register_device(ip, name, note=''):
    data = load_devices()
    data[ip] = {'name': (name or '').strip(), 'note': (note or '').strip(),
                'time': time.strftime('%Y-%m-%d %H:%M')}
    save_devices(data)
    return data[ip]


def unregister_device(ip):
    data = load_devices()
    data.pop(ip, None)
    return save_devices(data)


def apply_device_hosts(ip, name):
    """一键配置：把登记的设备按「IP 主机名 # kylinops」写进 /etc/hosts（自动备份）。"""
    if not core.is_root():
        return False, '写 /etc/hosts 需要管理员权限'
    name = (name or '').strip()
    if not ip or not name:
        return False, '缺少 IP 或主机名'
    hosts = core.read_file('/etc/hosts')
    try:
        bak = '/etc/hosts.kylinops.%s.bak' % time.strftime('%Y%m%d-%H%M%S')
        with open(bak, 'w', encoding='utf-8') as fp:
            fp.write(hosts)
        lines = []
        for line in hosts.splitlines():
            s = line.strip()
            if s and not s.startswith('#') and s.split()[0] == ip:
                continue
            lines.append(line)
        lines.append('%s\t%s\t# kylinops' % (ip, name))
        with open('/etc/hosts', 'w', encoding='utf-8') as fp:
            fp.write('\n'.join(lines) + '\n')
        return True, '已写入 /etc/hosts：%s → %s（备份 %s）' % (ip, name, bak)
    except Exception as exc:  # noqa
        return False, '写入失败：%s' % exc


# ================================================================ 扫描搭档：主机名自动识别
def _valid_ip(ip):
    try:
        ipaddress.ip_address((ip or '').strip())
        return True
    except Exception:
        return False


def _clean_hostname(raw, ip=''):
    """清洗解析结果，过滤 IP 本身、空值、下划线服务名与非法字符。"""
    text = (raw or '').strip()
    if not text:
        return ''
    name = text.split()[0].strip().strip('.')
    if not name or name == ip or len(name) > 253:
        return ''
    if name.startswith(('_', '-', '*')):
        return ''
    if re.match(r'^\d+\.\d+\.\d+\.\d+$', name):
        return ''
    if not re.match(r'^[A-Za-z0-9][A-Za-z0-9.\-]*$', name):
        return ''
    if name.upper() in ('__MSBROWSE__',):
        return ''
    return name


def resolve_hostname(ip, timeout=2):
    """识别单个局域网 IP 的主机名，返回 (name, source)。

    依次尝试：系统解析（/etc/hosts / DNS 反查）→ mDNS（avahi-resolve）→
    NetBIOS（nmblookup）→ DNS PTR（dig）。全部命令带 timeout，单台最多约 8 秒。
    """
    ip = (ip or '').strip()
    if not _valid_ip(ip):
        return '', ''
    t = max(1, int(timeout or 2))
    rc, out = core.sh('timeout %d getent hosts %s 2>/dev/null' % (t, _q(ip)), timeout=t + 2)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == ip:
            name = _clean_hostname(parts[1], ip)
            if name:
                return name, '系统解析'
    if core.has('avahi-resolve'):
        rc, out = core.sh('timeout %d avahi-resolve -a %s 2>/dev/null' % (t, _q(ip)), timeout=t + 2)
        for line in out.splitlines():
            parts = line.replace('\t', ' ').split()
            if len(parts) >= 2 and parts[0] == ip:
                name = _clean_hostname(parts[1], ip)
                if name:
                    return name, 'mDNS'
    if core.has('nmblookup'):
        rc, out = core.sh('timeout %d nmblookup -A %s 2>/dev/null' % (t, _q(ip)), timeout=t + 2)
        for line in out.splitlines():
            if '<00>' not in line or 'GROUP' in line:
                continue
            parts = line.split()
            if not parts:
                continue
            name = _clean_hostname(parts[0], ip)
            if name:
                return name, 'NetBIOS'
    if core.has('dig'):
        rc, out = core.sh('timeout %d dig +short -x %s 2>/dev/null' % (t, _q(ip)), timeout=t + 2)
        for line in out.splitlines():
            cand = line.strip()
            if not cand or cand.startswith(';'):
                continue
            name = _clean_hostname(cand, ip)
            if name:
                return name, 'DNS PTR'
    return '', ''


def resolve_host_address(host, timeout=2):
    """把主机名解析成 IP（与 resolve_hostname 反向，用于 ippfind 只返回主机名的情况）。

    依次尝试：系统解析（/etc/hosts、mDNS NSS）→ avahi-resolve -n → DNS A。
    全部命令带 timeout，解析不到返回 ''。
    """
    host = (host or '').strip().strip('[]')
    if not host:
        return ''
    if _valid_ip(host):
        return host
    t = max(1, int(timeout or 2))
    try:
        rc, out = core.sh('timeout %d getent ahostsv4 %s 2>/dev/null | head -1' % (t, _q(host)), timeout=t + 2)
        if rc != 0:
            rc, out = core.sh('timeout %d getent hosts %s 2>/dev/null | head -1' % (t, _q(host)), timeout=t + 2)
        for line in (out or '').splitlines():
            parts = line.split()
            if not parts:
                continue
            if _valid_ip(parts[0]):
                return parts[0]
            if len(parts) >= 2 and _valid_ip(parts[1]):
                return parts[1]
    except Exception:
        pass
    if core.has('avahi-resolve'):
        rc, out = core.sh('timeout %d avahi-resolve -n %s 2>/dev/null' % (t, _q(host)), timeout=t + 2)
        for line in (out or '').splitlines():
            parts = line.replace('\t', ' ').split()
            if len(parts) >= 2 and _valid_ip(parts[1]):
                return parts[1]
    if core.has('dig'):
        rc, out = core.sh('timeout %d dig +short A %s 2>/dev/null | head -1' % (t, _q(host)), timeout=t + 2)
        for line in (out or '').splitlines():
            cand = line.strip()
            if _valid_ip(cand):
                return cand
    return ''


def resolve_hostnames(ips, timeout=2, workers=12):
    """并发识别一批 IP 的主机名，返回 {ip: 主机名或 ''}（不抛异常）。"""
    uniq = []
    for ip in ips or []:
        ip = (ip or '').strip()
        if ip and ip not in uniq and _valid_ip(ip):
            uniq.append(ip)
    result = dict((ip, '') for ip in uniq)
    if not uniq:
        return result
    from concurrent.futures import ThreadPoolExecutor, as_completed
    try:
        with ThreadPoolExecutor(max_workers=min(max(1, workers), len(uniq))) as ex:
            futmap = dict((ex.submit(resolve_hostname, ip, timeout), ip) for ip in uniq)
            for fut in as_completed(futmap):
                ip = futmap[fut]
                try:
                    name, _source = fut.result()
                    result[ip] = name or ''
                except Exception:
                    result[ip] = ''
    except Exception:
        pass
    return result


# ================================================================ 打印雷达：局域网发现 / 驱动安装
def _avahi_printers():
    found = []
    if not core.has('avahi-browse'):
        return found
    rc, out = core.sh('timeout 6 avahi-browse -rt _ipp._tcp _printer._tcp 2>/dev/null', 15)
    for line in out.splitlines():
        if not line.startswith('='):
            continue
        p = line.split(';')
        if len(p) < 9:
            continue
        name = p[3].replace('\\032', ' ').strip()
        host = p[6].replace('\\032', ' ').strip().rstrip('.') if len(p) > 6 else ''
        addr = p[7].strip()
        port = p[8].strip() or '631'
        txt = p[9] if len(p) > 9 else ''
        model = ''
        m = re.search(r'model=([^";]+)', txt)
        if m:
            model = m.group(1).strip()
        uri = 'ipp://%s:%s/ipp/print' % (addr, port)
        found.append({'name': name or '网络打印机', 'uri': uri, 'model': model or '未识别',
                      'ip': addr, 'host': host or addr, 'source': 'mDNS（avahi）'})
    return found


def _ippfind_printers():
    found = []
    if not core.has('ippfind'):
        return found
    rc, out = core.sh('timeout 6 ippfind -T 4 2>/dev/null', 12)
    for line in out.splitlines():
        uri = line.strip()
        if uri.startswith('ipp') and '://' in uri:
            host = uri.split('://', 1)[1].split(':', 1)[0].split('/', 1)[0]
            # ippfind 常只给 KMFB54EE.local 这样的主机名，补一次解析把 IP 显示出来
            ip = resolve_host_address(host) or host
            found.append({'name': 'IPP 打印机 %s' % host, 'uri': uri, 'model': '未识别',
                          'ip': ip, 'host': host, 'source': 'ippfind'})
    return found


def _url_host(host):
    """IPv6 地址在 URL 里要加方括号。"""
    h = (host or '').strip().strip('[]')
    return '[%s]' % h if ':' in h else h


def printer_endpoint(uri, resolve=False):
    """从 CUPS 设备 URI 提取 IP / 主机名 / 设备网页地址。

    返回 dict(uri, scheme, host, port, ip, display, web, local)。
    - web 默认 http://<IP或主机名>/：网络打印机 Web 管理页通常监听 80 端口；
      URI 里的 631 是 IPP 端口，不当作网页端口；http/https URI 才保留其端口。
    - local=True 表示 localhost / USB / 并口等本机设备，不提供设备网页。
    """
    raw = (uri or '').strip()
    out = {'uri': raw, 'scheme': '', 'host': '', 'port': None, 'ip': '',
           'display': '—', 'web': '', 'local': False}
    if not raw:
        return out
    if '://' not in raw:
        host = raw.strip().strip('[]')
        scheme = ''
        port = None
    else:
        try:
            p = urlparse(raw)
            scheme = (p.scheme or '').lower()
            host = (p.hostname or '').strip()
            port = p.port
        except Exception:
            m = re.match(r'^([A-Za-z][A-Za-z0-9+.-]*)://([^/]+)', raw)
            scheme = (m.group(1).lower() if m else '')
            hostport = m.group(2) if m else ''
            host = hostport.split(':', 1)[0].strip('[]')
            port = None
    out['scheme'] = scheme
    out['host'] = host
    out['port'] = port
    if not host:
        return out
    low = host.lower()
    if low in ('localhost', 'localhost.localdomain', '127.0.0.1', '::1', 'ip6-localhost') or scheme in (
            'usb', 'parallel', 'serial', 'hp', 'hpfax', 'lpd') and low in ('', 'localhost'):
        out['local'] = True
        out['display'] = '本地'
        return out
    if scheme in ('usb', 'parallel', 'serial', 'hp', 'hpfax'):
        out['local'] = True
        out['display'] = '本地/USB'
        return out
    if _valid_ip(host):
        ip = host
    elif resolve:
        ip = resolve_host_address(host)
    else:
        ip = ''
    out['ip'] = ip
    out['display'] = ip or host
    web_scheme = 'https' if scheme == 'https' else 'http'
    # 只有原始 http/https URI 的端口属于网页端口；IPP 631、socket 9100 等是打印端口，网页仍走标准端口
    keep_port = port if scheme in ('http', 'https') and port not in (80, 443, 631) else None
    web = '%s://%s%s/' % (web_scheme, _url_host(host), (':%d' % keep_port) if keep_port else '')
    # 仅原始 http/https URI 保留其路径（如 /printers/HP）；IPP URI 的 /ipp/print 不是网页路径。
    if '://' in raw and scheme in ('http', 'https'):
        try:
            path = urlparse(raw).path or '/'
            web = web.rstrip('/') + path
        except Exception:
            pass
    out['web'] = web
    return out


def printer_web_url(uri_or_host, resolve=False):
    """给打印机 URI / IP / 主机名生成设备网页地址；本机或无法识别时返回 ''。"""
    text = (uri_or_host or '').strip()
    if not text:
        return ''
    if '://' not in text:
        host = text.strip('[]')
        if host.lower() in ('localhost', '127.0.0.1', '::1', 'localhost.localdomain'):
            return ''
        ip = host if _valid_ip(host) else (resolve_host_address(host) if resolve else '')
        return 'http://%s/' % _url_host(ip or host)
    return printer_endpoint(text, resolve=resolve).get('web', '')


def printer_device_uris():
    """读取 lpstat -v：{队列名: 设备 URI}（强制英文输出便于解析）。"""
    uris = {}
    rc, out = core.sh('LC_ALL=C lpstat -v 2>/dev/null', 15)
    for line in (out or '').splitlines():
        m = re.match(r'^\s*device for\s+(.+?):\s+(\S+.*)$', line.strip())
        if m:
            uris[m.group(1).strip()] = m.group(2).strip()
    return uris


def probe_printer(uri, timeout=5):
    """用 ipptool 读取打印机 IPP 属性并检查 driverless 是否可用。

    返回 dict：ok / model / sides / duplex / color / formats / driverless / error。
    只读探测，不修改 CUPS 配置；超时由 timeout 命令兜底。
    """
    res = {'ok': False, 'model': '', 'sides': [], 'duplex': False, 'color': False,
           'formats': [], 'driverless': False, 'error': ''}
    uri = (uri or '').strip()
    if not uri or '://' not in uri:
        res['error'] = '无效的设备地址'
        return res
    t = max(2, int(timeout or 5))
    if not core.has('ipptool'):
        res['error'] = '缺少 ipptool（可安装 cups-ipp-utils）'
        return res
    rc, out = core.sh('timeout %d ipptool -tv %s get-printer-attributes.test 2>&1' % (t + 1, _q(uri)), t + 4)
    attrs = {}
    for line in (out or '').splitlines():
        m = re.match(r'^\s*([a-z0-9\-]+)\s+\([^)]+\)\s*=\s*(.*)$', line)
        if m and m.group(1) not in attrs:
            attrs[m.group(1)] = m.group(2).strip()
    if not attrs:
        err = ''
        for line in (out or '').splitlines():
            s = line.strip()
            if any(k in s.lower() for k in ('unable', 'failed', 'error', 'timed out', 'refused', 'not found')):
                err = s[:120]
                break
        res['error'] = err or '无法读取 IPP 属性（设备离线、网络不通或未开启 IPP）'
        return res
    res['ok'] = True
    res['model'] = (attrs.get('printer-make-and-model') or '').strip() or '未识别'
    sides = attrs.get('sides-supported', '')
    res['sides'] = [x.strip() for x in sides.split(',') if x.strip()]
    res['duplex'] = any(x.startswith('two-sided') for x in res['sides'])
    res['color'] = attrs.get('color-supported', '').strip().lower() == 'true'
    formats = attrs.get('document-format-supported', '')
    res['formats'] = [x.strip() for x in formats.split(',') if x.strip()]
    if core.has('driverless'):
        rc, ppd = core.sh('timeout %d driverless %s 2>/dev/null | head -1' % (t, _q(uri)), t + 3)
        res['driverless'] = rc == 0 and '*PPD-Adobe' in (ppd or '')
    else:
        # 没有 driverless 命令时按 IPP Everywhere 常见能力保守判断
        res['driverless'] = bool(res['sides']) and (
            'image/pwg-raster' in res['formats'] or 'application/pdf' in res['formats'])
    return res


def probe_printers(items, timeout=5, workers=4):
    """并发探测一批发现结果，补全 model / capabilities（不抛异常）。"""
    items = list(items or [])
    if not items:
        return items

    def _one(d):
        if not isinstance(d, dict):
            return d
        cap = probe_printer(d.get('uri', ''), timeout=timeout)
        d['capabilities'] = cap
        if cap.get('ok') and cap.get('model'):
            d['model'] = cap['model']
        if not d.get('ip') or not _valid_ip(d.get('ip')):
            d['ip'] = resolve_host_address(d.get('host', '')) or d.get('ip', '')
        return d

    from concurrent.futures import ThreadPoolExecutor, as_completed
    out = []
    try:
        with ThreadPoolExecutor(max_workers=min(max(1, workers), len(items))) as ex:
            futs = [ex.submit(_one, d) for d in items]
            for fut in as_completed(futs):
                try:
                    out.append(fut.result())
                except Exception:
                    pass
    except Exception:
        for d in items:
            try:
                out.append(_one(d))
            except Exception:
                out.append(d)
    # 保持原顺序
    order = dict((id(d), i) for i, d in enumerate(items))
    out.sort(key=lambda d: order.get(id(d), 0))
    return out


def recommend_printer_method(probe):
    """根据探测结果给出推荐安装方式，避免装完不能打印或丢失双面功能。

    返回 dict(method, label, reason)：
    - everywhere：driverless 实测可用（自动保留双面/彩色/纸盒）
    - ppd：设备可访问但不支持无驱，或探测失败，需要用匹配型号的厂商 PPD
    """
    probe = probe or {}
    if probe.get('ok') and probe.get('driverless'):
        reasons = ['设备支持 IPP Everywhere（driverless 已实测可生成 PPD）']
        if probe.get('duplex'):
            reasons.append('自动保留双面打印')
        if probe.get('color'):
            reasons.append('自动保留彩色打印')
        return {'method': 'everywhere', 'label': 'IPP Everywhere 驱动无关',
                'reason': '，'.join(reasons)}
    if probe.get('ok'):
        model = probe.get('model') or '该型号'
        return {'method': 'ppd', 'label': '厂商 PPD 驱动',
                'reason': ('设备可访问（%s），但未检测到 IPP Everywhere 无驱支持；'
                           '请选择匹配型号的厂商 PPD，通用 PPD 可能无法打印或丢失双面/彩色功能' % model)}
    err = probe.get('error') or '设备无响应'
    return {'method': 'ppd', 'label': '厂商 PPD 驱动（先确认设备在线）',
            'reason': '未能读取设备 IPP 属性：%s；请先确认打印机在线并开启 IPP，再选择匹配的厂商 PPD' % err}


def printer_queue_supports(queue):
    """安装后复查 CUPS 队列选项：是否带双面、彩色设置。"""
    out = {'duplex': False, 'color': False}
    if not queue:
        return out
    rc, text = core.sh('lpoptions -p %s -l 2>/dev/null' % _q(queue), 10)
    low = (text or '').lower()
    out['duplex'] = ('duplex' in low and ('duplexnotumble' in low or 'duplextumble' in low)) or 'twosided' in low
    out['color'] = 'colormodel' in low or 'colormode' in low
    return out


def discover_printers():
    """发现局域网里的网络打印机：mDNS（avahi-browse）+ ippfind 两种方式去重合并。"""
    found = []
    seen = set()
    for item in _avahi_printers() + _ippfind_printers():
        host = item.get('host') or ''
        ip = item.get('ip') or ''
        if (not ip or not _valid_ip(ip)) and host:
            ip = resolve_host_address(host) or ip
            item['ip'] = ip
        key = (ip or host) + '|' + item.get('uri', '')
        if key in seen:
            continue
        seen.add(key)
        found.append(item)
    return found


def add_network_printer(name, uri, model='everywhere', fallback=True):
    """驱动安装：lpadmin 建队列。

    - model='everywhere'：IPP Everywhere 驱动无关（-m everywhere）；默认在失败时回退到
      CUPS 通用 PPD（兼容旧调用），界面安装时传 fallback=False，避免静默丢掉双面能力。
    - model 为 .ppd 文件路径：用 -P 指定厂商 PPD（功能最全，是否支持双面取决于 PPD）。
    - model 为其它 lpinfo -m 型号（如 drv:///sample.drv/generic.ppd）：直接 -m 指定。
    """
    if not core.is_root():
        return False, '添加打印机需要管理员权限'
    safe = re.sub(r'\s+', '-', (name or '').strip()) or 'printer'
    model = (model or 'everywhere').strip()
    if model.lower().endswith('.ppd') or os.path.isfile(model):
        if not os.path.isfile(model):
            return False, 'PPD 文件不存在：%s' % model
        ppd_path = model
        rc, out = core.sh('lpadmin -p %s -E -v %s -P %s 2>&1' % (_q(safe), _q(uri), _q(ppd_path)), 60)
        used = ppd_path
        if rc != 0:
            first = (out.strip().splitlines() or ['未知错误'])[-1]
            return False, '添加失败（PPD：%s）：%s' % (os.path.basename(ppd_path), first)
        desc = '厂商 PPD：%s' % os.path.basename(ppd_path)
    else:
        rc, out = core.sh('lpadmin -p %s -E -v %s -m %s 2>&1' % (_q(safe), _q(uri), _q(model)), 60)
        used = model
        if rc != 0 and model == 'everywhere' and fallback:
            used = 'drv:///sample.drv/generic.ppd'
            rc, out = core.sh('lpadmin -p %s -E -v %s -m %s 2>&1' % (_q(safe), _q(uri), _q(used)), 60)
        if rc != 0:
            first = (out.strip().splitlines() or ['未知错误'])[-1]
            return False, '添加失败：%s' % first
        desc = 'IPP Everywhere 驱动无关' if used == 'everywhere' else (
            '通用 PPD（设备暂不可达时的回退）' if used.endswith('generic.ppd') else used)
    core.sh('cupsenable %s 2>/dev/null; cupsaccept %s 2>/dev/null' % (_q(safe), _q(safe)))
    return True, '已添加打印机「%s」，驱动：%s' % (safe, desc)


def remove_printer(name):
    if not core.is_root():
        return False, '删除打印机需要管理员权限'
    rc, out = core.sh('lpadmin -x %s 2>&1' % _q(name), 30)
    return rc == 0, (out.strip() or '已删除打印机 %s' % name)


# ================================================================ USB 值守：安全移除 / 授权诊断
def _usb_hex(text):
    try:
        return int((text or '').strip(), 16)
    except Exception:
        return -1


def _usb_read(path):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as fp:
            return fp.read().strip()
    except Exception:
        return ''


def usb_sysfs_info():
    """读取 /sys/bus/usb/devices，按 (总线号, 设备号) 返回类别码、接口与驱动信息。

    只读 sysfs，不调用需要 root 的命令；用于给 lsusb 列表补充「设备是什么」。
    """
    info = {}
    for vf in glob.glob('/sys/bus/usb/devices/*/idVendor'):
        d = os.path.dirname(vf)
        try:
            bus = int(_usb_read(os.path.join(d, 'busnum')) or 0)
            dev = int(_usb_read(os.path.join(d, 'devnum')) or 0)
        except Exception:
            continue
        if not bus or not dev:
            continue
        ifaces = []
        drivers = set()
        net_kinds = set()
        for sub in sorted(glob.glob(os.path.join(d, '*:*'))):
            ic = _usb_hex(_usb_read(os.path.join(sub, 'bInterfaceClass')))
            isc = _usb_hex(_usb_read(os.path.join(sub, 'bInterfaceSubClass')))
            ipr = _usb_hex(_usb_read(os.path.join(sub, 'bInterfaceProtocol')))
            drv = ''
            link = os.path.join(sub, 'driver')
            if os.path.exists(link):
                drv = os.path.basename(os.path.realpath(link))
            if drv:
                drivers.add(drv)
            for nlink in glob.glob(os.path.join(sub, 'net', '*')):
                is_wifi = (os.path.exists(os.path.join(nlink, 'wireless'))
                           or os.path.exists(os.path.join(nlink, 'phy80211')))
                net_kinds.add('wireless' if is_wifi else 'wired')
            ifaces.append((ic, isc, ipr, drv))
        dl = os.path.join(d, 'driver')
        if os.path.exists(dl):
            drivers.add(os.path.basename(os.path.realpath(dl)))
        info[(bus, dev)] = {
            'device_class': _usb_hex(_usb_read(os.path.join(d, 'bDeviceClass'))),
            'interfaces': ifaces,
            'drivers': sorted(drivers),
            'net_kinds': sorted(net_kinds),
            'vendor': _usb_read(os.path.join(d, 'idVendor')).lower(),
            'product': _usb_read(os.path.join(d, 'idProduct')).lower(),
            'description': _usb_read(os.path.join(d, 'product')),
        }
    return info


def _usb_text_has(text, words):
    return any(w in text for w in words)


_USB_WIFI_WORDS = ('wireless', 'wlan', 'wi-fi', 'wifi', '802.11', '无线网卡', '无线适配器')
_USB_WIFI_DRIVERS = ('rtw_', 'rtl8', 'rtl8187', 'rtl8192', 'rtl88', 'rt2800', 'rt2500', 'rt73',
                     'mt76', 'mt7601', 'mt7612', 'mt7921', 'ath9k_htc', 'ath10k_usb', 'ath11k',
                     'carl9170', 'p54usb', 'zd1211', 'rndis_wlan', 'brcmfmac', 'brcmsmac', 'iwlwifi',
                     '8812au', '8821au', '8188eu', '8192cu')
_USB_STORAGE_WORDS = ('mass storage', 'flash drive', 'flash disk', 'usb flash', 'usb disk',
                      'usb stick', 'thumb drive', 'card reader', 'cardreader', 'memory card',
                      'external hard', 'portable ssd', 'datatraveler', 'usb 3.0 drive',
                      'optical drive', 'dvd', 'cd-rw')
_USB_SERIAL_WORDS = ('usb-serial', 'usb serial', 'serial adapter', 'ch340', 'ch341', 'cp210',
                     'ft232', 'ftdi', 'pl2303', 'uart')
_USB_SERIAL_DRIVERS = ('ch341', 'cp210x', 'ftdi_sio', 'pl2303', 'usbserial', 'cdc_acm', 'ti_usb_3410_5052')
_USB_NET_WORDS = ('ethernet', 'usb lan', 'usb to lan', 'usb-to-lan', 'gigabit', '有线网卡', 'usb网卡')
_USB_NET_DRIVERS = ('cdc_ether', 'cdc_ncm', 'r8152', 'ax88179_178a', 'usbnet', 'rndis_host', 'plusb')
_USB_MOBILE_RE = re.compile(
    r'(?:^|[^a-z0-9])(?:lte|wwan|cellular|quectel|mobile broadband|usb modem'
    r'|(?:4g|5g)\s*(?:dongle|modem))(?:[^a-z0-9]|$)|移动网络')


def _usb_is_mobile(text):
    """4G/5G 上网卡关键词按词边界匹配，避免 Realtek 里的 lte 被误判。"""
    return bool(_USB_MOBILE_RE.search(text or ''))


def classify_usb_device(desc, info=None):
    """把 USB 设备归类为中文类型：存储设备 / 无线网卡 / 键盘 / 鼠标 / 集线器等。

    优先用 sysfs 的接口类别码、驱动名与网卡类型判断，描述关键词作为补充；
    纯函数，info 可为空（此时仅凭描述判断），便于离线测试。
    """
    desc_l = (desc or '').lower()
    info = info or {}
    ifaces = info.get('interfaces') or []
    classes = set([info.get('device_class', -1)])
    for ic, isc, ipr, drv in ifaces:
        classes.add(ic)
    subclasses = set(i[1] for i in ifaces)
    protocols = set(i[2] for i in ifaces)
    drivers = ' '.join(info.get('drivers') or []).lower()
    net_kinds = set(info.get('net_kinds') or [])

    if 'root hub' in desc_l:
        return '根集线器'
    if _usb_is_mobile(desc_l):
        return '移动网络设备（4G/5G）'
    if 11 in classes or 'smart card' in desc_l or '智能卡' in desc_l:
        return '智能卡读卡器'
    wifi = ('wireless' in net_kinds or _usb_text_has(desc_l, _USB_WIFI_WORDS)
            or _usb_text_has(drivers, _USB_WIFI_DRIVERS))
    bt = ('bluetooth' in desc_l or 'btusb' in drivers or 'btmtk' in drivers or '蓝牙' in desc_l)
    if wifi and bt:
        return '无线网卡/蓝牙'
    if wifi:
        return '无线网卡'
    if bt:
        return '蓝牙设备'
    if ('wired' in net_kinds or _usb_text_has(desc_l, _USB_NET_WORDS)
            or _usb_text_has(drivers, _USB_NET_DRIVERS)):
        return '有线网卡'
    if (8 in classes or 'usb-storage' in drivers or 'uas' in drivers
            or _usb_text_has(desc_l, _USB_STORAGE_WORDS)):
        return '存储设备'
    if 9 in classes or 'hub' in desc_l:
        return '集线器'
    if (14 in classes or _usb_text_has(desc_l, ('webcam', 'camera', 'video capture', '摄像头'))):
        return '摄像头'
    if (1 in classes or _usb_text_has(desc_l, ('audio', 'headset', 'headphone', 'earphone',
                                               'microphone', 'sound card', 'speaker', '声卡', '耳麦'))):
        return '音频设备'
    if 7 in classes or 'printer' in desc_l or '打印机' in desc_l:
        return '打印机'
    if 'scanner' in desc_l or '扫描仪' in desc_l:
        return '扫描仪'
    if 6 in classes:
        return '成像设备（扫描仪/相机）'
    if (2 in classes and 2 in subclasses) or _usb_text_has(desc_l, _USB_SERIAL_WORDS) \
            or _usb_text_has(drivers, _USB_SERIAL_DRIVERS):
        return '串口设备'
    if 0x42 in subclasses or _usb_text_has(desc_l, ('android', 'mtp', 'iphone', 'ipad', '手机')):
        return '手机/MTP 设备'
    if 13 in classes or _usb_text_has(desc_l, ('加密狗', 'security key', 'fido', 'hardware token',
                                               'crypto token', 'yubikey', 'yubico')):
        return '加密狗/安全令牌'
    if 'fingerprint' in desc_l or '指纹' in desc_l:
        return '指纹识别器'
    if 3 in classes or 'hid' in drivers or _usb_text_has(desc_l, ('keyboard', 'mouse', 'gamepad', 'joystick', 'receiver')):
        if 'receiver' in desc_l or '接收器' in desc_l:
            return '键鼠接收器'
        if 'gamepad' in desc_l or 'joystick' in desc_l:
            return '游戏手柄'
        kb = 1 in protocols or 'keyboard' in desc_l or '键盘' in desc_l
        mouse = 2 in protocols or 'mouse' in desc_l or '鼠标' in desc_l
        if kb and mouse:
            return '键鼠一体设备'
        if kb:
            return '键盘'
        if mouse:
            return '鼠标'
        if _usb_text_has(desc_l, ('touch', 'tablet', 'pen')):
            return '手写板/触摸设备'
        if _usb_text_has(desc_l, ('barcode', '扫码')):
            return '扫码枪'
        return '人机设备（键鼠/手柄）'
    if 2 in classes or 10 in classes:
        return '通信设备'
    if 0xff in classes:
        return '厂商专用设备'
    return '其他 USB 设备'


def usb_devices():
    """枚举 USB 设备并识别类型，返回 [总线, 设备号, VID:PID, 设备类型, 设备描述]。"""
    rows = []
    rc, out = core.sh('lsusb 2>/dev/null')
    sysfs = {}
    try:
        sysfs = usb_sysfs_info()
    except Exception:
        sysfs = {}
    if rc == 0:
        for line in out.splitlines():
            m = re.match(r'Bus (\d+) Device (\d+): ID (\w+:\w+) ?(.*)', line)
            if not m:
                continue
            bus, dev, vidpid, desc = m.group(1), m.group(2), m.group(3), m.group(4).strip()
            if not desc:
                desc = '未知设备'
            idx = (int(bus), int(dev))
            info = sysfs.get(idx)
            if not info:
                for (b, d), val in sysfs.items():
                    if b == idx[0] and d == idx[1]:
                        info = val
                        break
            rows.append([bus, dev, vidpid, classify_usb_device(desc, info), desc])
    if rows:
        return rows
    # lsusb 不可用时退回 sysfs，至少把设备类型列出来
    for (bus, dev), info in sorted(sysfs.items()):
        vidpid = '%s:%s' % (info.get('vendor') or '????', info.get('product') or '????')
        desc = info.get('description') or '未知 USB 设备'
        rows.append([str(bus), str(dev), vidpid, classify_usb_device(desc, info), desc])
    return rows


def usb_storage_devices():
    """可移除存储设备（U 盘/移动硬盘，以及光驱）：lsblk 的 TRAN=usb 或 RM=1。"""
    rc, out = core.sh('lsblk -P -o NAME,TYPE,TRAN,SIZE,MOUNTPOINT,RM,MODEL 2>/dev/null')
    disks = {}
    order = []
    for line in out.splitlines():
        kv = dict(re.findall(r'(\w+)="([^"]*)"', line))
        if not kv:
            continue
        name, typ = kv.get('NAME', ''), kv.get('TYPE', '')
        if typ in ('disk', 'rom'):
            removable = kv.get('RM', '0') == '1' or kv.get('TRAN', '') == 'usb'
            if removable:
                disks[name] = {'disk': name, 'size': kv.get('SIZE', ''), 'model': kv.get('MODEL', '').strip() or '可移除设备',
                               'tran': kv.get('TRAN', '') or 'usb', 'partitions': [], 'mounts': []}
                order.append(name)
        elif typ == 'part' and name:
            parent = name.rstrip('0123456789')
            if parent in disks:
                disks[parent]['partitions'].append(name)
                if kv.get('MOUNTPOINT'):
                    disks[parent]['mounts'].append(kv.get('MOUNTPOINT'))
    return [disks[n] for n in order]


def usb_safe_remove(disk, partitions=None, tran='usb'):
    """安全移除：先 udisksctl unmount 各分区（光驱等整盘挂载的还要卸整盘），再 power-off 断电。"""
    if not core.is_root():
        return False, '安全移除需要管理员权限'
    msgs = []
    targets = list(partitions or [])
    rc, mp = core.sh('lsblk -n -o MOUNTPOINT /dev/%s 2>/dev/null' % disk)
    if mp.strip():
        targets.append(disk)   # 光驱这类没有分区表、整盘直接挂载的设备
    all_unmounted = True
    for p in targets:
        rc, out = core.sh('udisksctl unmount -b /dev/%s 2>&1' % p, 30)
        if rc != 0:
            all_unmounted = False
        msgs.append('/dev/%s：%s' % (p, '已卸载' if rc == 0 else (out.strip().splitlines() or ['卸载失败'])[-1]))
    rc, out = core.sh('udisksctl power-off -b /dev/%s 2>&1' % disk, 30)
    if rc == 0:
        msgs.append('/dev/%s：已断电，可以拔出' % disk)
        return True, '；'.join(msgs)
    err = (out.strip().splitlines() or ['断电失败'])[-1]
    if tran != 'usb' and 'No usb device' in err and all_unmounted:
        # 光驱/读卡器这类走 SATA 的可移除介质不支持 USB 断电，卸载完成即可安全取出
        msgs.append('/dev/%s：非 USB 设备，已卸载完成，可直接取出' % disk)
        return True, '；'.join(msgs)
    msgs.append('/dev/%s：%s' % (disk, err))
    return False, '；'.join(msgs)


def usb_authority_status():
    """授权/证书诊断：kysec 状态 + 每个 USB 设备的 authorized 标记与驱动绑定情况。"""
    rows = []
    rc, out = core.sh('getstatus 2>/dev/null')
    for line in out.splitlines():
        s = line.strip()
        if s and ('control' in s.lower() or 'status' in s.lower()):
            rows.append(['kysec 安全状态', s, '系统级安全开关'])
    for vf in sorted(glob.glob('/sys/bus/usb/devices/*/idVendor')):
        d = os.path.dirname(vf)
        try:
            vid = core.read_file(os.path.join(d, 'idVendor')).strip()
            pid = core.read_file(os.path.join(d, 'idProduct')).strip()
            prod = core.read_file(os.path.join(d, 'product')).strip() or '未知 USB 设备'
            auth = core.read_file(os.path.join(d, 'authorized')).strip()
            drv = ''
            try:
                for n in os.listdir(d):
                    if n.startswith('driver'):
                        drv = os.path.basename(os.path.realpath(os.path.join(d, n)))
                        break
            except Exception:
                pass
            rows.append(['USB %s:%s' % (vid, pid), prod,
                         ('已授权' if auth == '1' else '未授权(authorized=0)') + (' · 驱动：%s' % drv if drv else ' · 无驱动')])
        except Exception:
            continue
    return rows


# ================================================================ 网络管家：无线连接
def wifi_list():
    rows = []
    rc, out = core.sh('nmcli -t -f SSID,SIGNAL,SECURITY device wifi list --rescan yes 2>/dev/null', 40)
    seen = set()
    for line in out.splitlines():
        parts = line.split(':')
        if not parts or not parts[0].strip():
            continue
        ssid = parts[0].strip()
        if ssid in seen:
            continue
        seen.add(ssid)
        rows.append([ssid, parts[1] if len(parts) > 1 else '', parts[2] if len(parts) > 2 else ''])
    return rows


def wifi_connect(ssid, password=''):
    if not core.is_root():
        return False, '连接无线需要管理员权限'
    if password:
        cmd = 'nmcli device wifi connect %s password %s 2>&1' % (_q(ssid), _q(password))
    else:
        cmd = 'nmcli device wifi connect %s 2>&1' % _q(ssid)
    rc, out = core.sh(cmd, 60)
    msg = (out.strip().splitlines() or [''])[-1] if out.strip() else ''
    return rc == 0, ('已连接无线「%s」' % ssid) if rc == 0 else ('连接失败：%s' % (msg or '无输出'))


# ================================================================ 日志哨兵：故障修复建议
LOG_RULES = [
    (('no space left', 'disk quota', '磁盘空间不足', 'read-only file system'),
     '磁盘写满或只读：用「目录管家 → 空间分析 / 大文件 Top 20」定位，清理 ~/.cache、APT 缓存与旧日志（journalctl --vacuum-size=200M）。'),
    (('out of memory', 'oom-kill', 'oom killer', 'cannot allocate memory'),
     '内存耗尽触发 OOM：用 free -h 查看占用，关闭大内存进程，或增加 swap。'),
    (('permission denied', 'operation not permitted', '拒绝访问'),
     '权限不足：ls -l 查看属主与权限位，必要时用管理员权限（pkexec / sudo）执行。'),
    (('failed to start', 'failed with result', 'dependency failed', 'start request repeated'),
     '有服务启动失败：systemctl status <单元> -l 看原因，修正后 systemctl restart <单元>。'),
    (('segmentation fault', 'core dumped', 'segfault'),
     '程序崩溃（段错误）：用「运行库医生」扫描依赖库缺失，或用 dmesg 看内核报错。'),
    (('networkmanager', 'dhcp', 'link is down', 'name resolution', 'temporary failure in name resolution'),
     '网络异常：用「网络管家」检查 IP/网关/DNS，或执行「系统修复 → 修复网络栈」。'),
    (('apparmor', 'kysec', 'avc:  denied'),
     '被安全策略（kysec / AppArmor）拒绝：查看安全中心日志，确认程序可信后再放行。'),
    (('i/o error', 'ata', 'buffer i/o', 'medium error'),
     '磁盘 I/O 错误：尽快备份数据，并用 smartctl -a /dev/sdX 检查硬盘健康。'),
    (('usb ', 'xhci', 'disconnect'),
     'USB 设备异常：用「USB 值守」看插拔记录和授权诊断，或重新插拔。'),
    (('cups', 'printer', '打印'),
     '打印相关错误：用「打印雷达」查看 CUPS 队列状态，或 systemctl restart cups。'),
    (('bluetooth', 'firmware', 'iwlwifi', 'amdgpu', 'nvidia'),
     '硬件/固件告警：用「驱动备份」先备份当前模块与配置，再查 dmesg 对应驱动。'),
]


def log_suggest(text):
    """按关键词规则从日志文本里给出修复建议（每条带命中次数）。"""
    low = (text or '').lower()
    hits = []
    for keys, advice in LOG_RULES:
        n = sum(low.count(k.lower()) for k in keys)
        if n > 0:
            hits.append({'hits': n, 'advice': advice})
    hits.sort(key=lambda x: -x['hits'])
    return hits


# ================================================================ 系统修复：网络栈 / 时间同步
def repair_network_stack():
    """Windows「netsh winsock reset」的麒麟对应物：重启 NetworkManager、清 DNS 缓存、拉起网络连接。"""
    if not core.is_root():
        return False, '修复网络栈需要管理员权限'
    msgs = []
    rc, out = core.sh('systemctl restart NetworkManager 2>&1', 60)
    msgs.append('NetworkManager 重启：%s' % ('成功' if rc == 0 else '失败'))
    rc, out = core.sh('resolvectl flush-caches 2>&1', 30)
    msgs.append('DNS 缓存已清空' if rc == 0 else '清 DNS 缓存失败')
    rc, out = core.sh('nmcli networking on 2>&1', 30)
    msgs.append('网络已开启' if rc == 0 else 'nmcli networking on 失败')
    return True, '；'.join(msgs)


def repair_time_sync():
    """时间同步修复：timedatectl set-ntp true + 重启 systemd-timesyncd（或 chronyd）。"""
    if not core.is_root():
        return False, '时间同步修复需要管理员权限'
    core.sh('timedatectl set-ntp true 2>&1', 30)
    for svc in ('systemd-timesyncd', 'chronyd', 'ntp'):
        rc, out = core.sh('systemctl is-active %s 2>/dev/null' % svc)
        if out.strip() in ('active', 'activating', 'reloading'):
            rc, out = core.sh('systemctl restart %s 2>&1' % svc, 30)
            return rc == 0, '已开启 NTP 并重启 %s' % svc
    return True, '已开启 NTP（timedatectl set-ntp true）'