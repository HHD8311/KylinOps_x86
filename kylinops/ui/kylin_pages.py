# -*- coding: utf-8 -*-
"""麒麟专项页面：引导修复、安全策略助手、输入法守护（v1.3）、系统还原点（v1.4）。"""

import os
import sys
import time

from PyQt5.QtWidgets import QDialog, QFileDialog, QInputDialog

from .. import core, deepops, maintenance, snapshot
from .modules import BaseModule, TextDialog


def _app_path():
    for p in ('/opt/kylinops/麒麟运管', os.path.abspath(sys.argv[0] if sys.argv else '')):
        if p and os.path.exists(p):
            return p
    return os.path.abspath(sys.argv[0]) if sys.argv else ''


# ---------------------------------------------------------------- 引导修复
class BootModule(BaseModule):
    key = 'boot'
    title = '引导修复'
    subtitle = '开机卡 logo / 黑屏 / emergency mode：fstab 核对 · fsck 预演 · GRUB 救援参数（写前备份，可还原）'
    columns = ['检查项', '检查对象', '结果 / 说明']
    widths = [210, 190, 520]

    def build_actions(self):
        self.add_action('刷新检查', self.refresh, primary=True)
        self.add_action('写入「文件系统修复」参数', self._enable_fsck)
        self.add_action('写入「黑屏兼容」参数', self._enable_nomodeset)
        self.add_action('移除救援参数', self._disable_all)
        self.add_action('还原上次 GRUB 配置', self._restore, danger=True)
        self.add_stretch()
        self.add_action('GRUB 手动救援卡片', self._card)

    def refresh(self):
        try:
            rows, problems = maintenance.boot_check()
        except Exception as exc:  # noqa
            self.logi('引导检查失败：%s' % exc, 'err')
            rows, problems = [], -1
        self.set_rows(rows, '没有检查结果')
        idx = len([r for r in rows if r[0].startswith('fstab')])
        self.logi('引导检查完成：fstab 条目 %d 条，风险项 %d 个；救援参数 %s' % (
            idx, max(0, problems),
            '已启用' if any(maintenance.rescue_state().values()) else '未启用'),
            'ok' if problems == 0 else 'warn')

    def _apply(self, key, enable):
        ok, msg = maintenance.set_rescue(key, enable)
        core.audit('%s GRUB 救援参数' % ('写入' if enable else '移除'), msg, ok, key)
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self.refresh()
        return ok

    def _enable_fsck(self):
        if not self.ask('向 /etc/default/grub 的启动参数追加：\n    fsck.mode=force fsck.repair=yes\n\n'
                        '作用：开机时强制检查并修复根文件系统（卡 logo / emergency mode 时用）。\n'
                        '写入前自动备份原配置，update-grub 失败会自动回滚。继续？'):
            return
        self._apply('fsck', True)

    def _enable_nomodeset(self):
        if not self.ask('向 /etc/default/grub 的启动参数追加：\n    nomodeset\n\n'
                        '作用：禁用内核显卡驱动，用兼容显示模式进系统（开机黑屏 / 花屏时用）。\n'
                        '注意：显卡加速会关闭，进系统排障后建议用「移除救援参数」恢复。继续？'):
            return
        self._apply('nomodeset', True)

    def _disable_all(self):
        st = maintenance.rescue_state()
        if not any(st.values()):
            self.logi('当前没有启用救援参数', 'warn')
            return
        if not self.ask('从 GRUB 启动参数里移除 fsck / nomodeset 救援参数并重新生成 grub.cfg？'):
            return
        ok1 = self._apply('fsck', False)
        ok2 = self._apply('nomodeset', False)
        self.logi('救援参数已移除' if (ok1 and ok2) else '移除过程中有失败，请看上方日志', 'ok' if (ok1 and ok2) else 'err')

    def _restore(self):
        items = maintenance.grub_backups()
        if not items:
            self.logi('还没有 GRUB 配置备份（只有写入/移除过救援参数才会生成）', 'warn')
            return
        default = maintenance.default_restore_path()
        items.sort(key=lambda it: 0 if it['path'] == default else 1)   # 原始配置排第一并默认选中
        labels = ['%s   %s%s' % (it['time'], it['name'], '（改动前的原始配置）' if it['path'] == default else '')
                  for it in items]
        label, ok = QInputDialog.getItem(self, '还原 GRUB 配置', '选择要还原的备份（默认选中改动前的原始配置）：', labels, 0, False)
        if not ok:
            return
        path = items[labels.index(label)]['path']
        if not self.ask('用备份 %s 覆盖 /etc/default/grub 并重新生成 grub.cfg？' % os.path.basename(path)):
            return
        ok, msg = maintenance.restore_grub(path)
        core.audit('还原 GRUB 配置', msg, ok, os.path.basename(path))
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self.refresh()

    def _card(self):
        TextDialog(self, self.mode, 'GRUB 手动救援卡片（可截图给现场人员）',
                   maintenance.rescue_card()).exec_()


# ---------------------------------------------------------------- 安全策略助手
class SecurityModule(BaseModule):
    key = 'security'
    title = '安全策略助手'
    subtitle = 'kysec 执行控制 / 文件保护 / 防火墙位置 / 应用执行白名单 / sudoers 体检 —— 麒麟特有故障一处看全'
    columns = ['检查项', '状态', '说明 / 对应命令']
    widths = [250, 150, 500]

    def build_actions(self):
        self.add_action('刷新', self.refresh, primary=True)
        self.add_action('设置执行控制…', self._set_exec)
        self.add_action('设置网络控制…', self._set_net)
        self.add_action('切换文件保护', self._toggle_file)
        self.add_action('本程序加入执行白名单', self._whitelist)
        self.add_action('sudoers 体检', self._sudo_check)
        self.add_action('安全基线检查', self._baseline)
        self.add_action('导出基线报告', self._export_baseline)
        self.add_stretch()
        self.add_action('常见问题说明', self._help)

    def _baseline(self):
        try:
            res = deepops.security_baseline()
        except Exception as exc:  # noqa
            self.logi('安全基线检查失败：%s' % exc, 'err')
            return
        self._baseline_res = res
        self.set_rows(res['rows'], '没有基线结果')
        bad = len([r for r in res['rows'] if r[1] == '异常'])
        warn = len([r for r in res['rows'] if r[1] == '关注'])
        self.logi('安全基线检查完成：得分 %d / 100，异常 %d 项，关注 %d 项（逐项结果见上表）' % (res['score'], bad, warn),
                  'ok' if bad == 0 else 'warn')
        core.audit('安全基线检查', '得分 %d，异常 %d，关注 %d' % (res['score'], bad, warn), bad == 0)

    def _export_baseline(self):
        res = getattr(self, '_baseline_res', None)
        if not res:
            try:
                res = deepops.security_baseline()
                self._baseline_res = res
            except Exception as exc:  # noqa
                self.logi('安全基线检查失败：%s' % exc, 'err')
                return
        path, _ = QFileDialog.getSaveFileName(self, '导出安全基线报告',
                                              os.path.expanduser('~/安全基线报告-%s.md' % time.strftime('%Y%m%d')),
                                              'Markdown (*.md)')
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as fp:
                fp.write(res['report'])
            core.audit('导出安全基线报告', path)
            self.logi('安全基线报告已导出：%s' % path, 'ok')
        except Exception as exc:  # noqa
            self.logi('导出失败：%s' % exc, 'err')

    def refresh(self):
        rows = []
        try:
            ks = maintenance.kysec_status()
        except Exception as exc:  # noqa
            ks = {'available': False, 'enabled': False, 'rows': [], 'raw': str(exc)}
        if ks['available']:
            rows.append(['kysec 总开关', '已启用' if ks['enabled'] else '已关闭', 'getstatus'])
            for r in ks['rows']:
                cmd = ('setstatus -f %s <%s>' % (r['flag'], 'off|warning|enforcing' if r['kind'] == 'tri' else 'off|on')) \
                    if r['flag'] and r['kind'] != 'ro' else '只读（不在本程序修改）'
                rows.append(['  ' + r['name'], r['value'], cmd])
        else:
            rows.append(['kysec 状态', '不可用', (ks.get('raw') or '').strip()[:120] or 'getstatus 不存在（可能不是麒麟安全内核）'])
        try:
            fw = maintenance.firewall_status()
            if fw and not fw.get('error'):
                rows.append(['防火墙网络位置（KSC）', fw.get('mode', '?'),
                             '%s；防火墙 公用=%s 专用=%s' % (fw.get('text', ''),
                                                     '开' if fw.get('public_on') else ('关' if fw.get('public_on') is False else '?'),
                                                     '开' if fw.get('private_on') else ('关' if fw.get('private_on') is False else '?'))])
            else:
                rows.append(['防火墙网络位置（KSC）', '未读取', (fw or {}).get('error', 'kylin-firewall 不可用')[:100]])
        except Exception as exc:  # noqa
            rows.append(['防火墙网络位置（KSC）', '未读取', str(exc)[:100]])
        try:
            sd = maintenance.sudoers_status()
            vis_first = (sd.get('visudo') or '').strip().splitlines()
            rows.append(['sudoers 语法检查', '正常' if sd['ok'] else '有错误',
                         vis_first[-1][:120] if vis_first else 'visudo -c 无输出'])
            rows.append(['/etc/sudoers.d 文件', '%d 个' % len(sd['files']), '、'.join(sd['files']) or '空'])
            rows.append(['用户 %s 的 sudo 权限' % (sd.get('session_user') or '—'),
                         '可用' if sd['user_sudo'] else '不可用',
                         'sudo -l -U %s' % (sd.get('session_user') or '—')])
        except Exception as exc:  # noqa
            rows.append(['sudoers 体检', '失败', str(exc)[:100]])
        path = _app_path()
        try:
            label = maintenance.kysec_label(path) if path else '—'
        except Exception:
            label = '—'
        rows.append(['本程序 kysec 执行标签', label or '—', '%s（白名单应为 original）' % (path or '未找到程序路径')])
        rows.append(['防病毒建议', '—', '麒麟上请使用适配的奇安信 / 前兆等安全软件，不要安装 360（社区有导致系统崩溃的案例）'])
        self.set_rows(rows, '没有安全策略信息')
        self.logi('kysec：%s；执行控制 %s；防火墙 %s' % (
            '已启用' if ks['enabled'] else '未启用',
            next((r['value'] for r in ks['rows'] if r['flag'] == 'exectl'), '—'),
            (maintenance.firewall_status() or {}).get('text', '—')))

    def _set_exec(self):
        self._set_tri('exectl', '执行控制（kysec exectl）', '控制未标记/黑名单程序能否运行；\n'
                                                       '  off 关闭（开发期） / warning 只警告 / enforcing 强制拦截。')

    def _set_net(self):
        self._set_tri('netctl', '网络控制（kysec netctl）', '控制程序联网行为；off 关闭 / warning 只记录 / enforcing 拦截。')

    def _set_tri(self, flag, title, desc):
        cur = ''
        for r in maintenance.kysec_status()['rows']:
            if r['flag'] == flag:
                cur = r['value']
        options = ['off（关闭）', 'warning（只警告）', 'enforcing（强制执行）']
        idx = 0
        for i, o in enumerate(options):
            if o.startswith(cur):
                idx = i
        choice, ok = QInputDialog.getItem(self, title, '%s\n当前值：%s\n\n选择新值：' % (desc, cur or '—'), options, idx, False)
        if not ok:
            return
        value = choice.split('（')[0]
        if value == cur:
            self.logi('未变化（当前已是 %s）' % cur)
            return
        if value == 'enforcing' and not self.ask('切换到 enforcing 会强制拦截未授权程序（可能导致部分软件打不开）。\n确认切换为 enforcing？'):
            return
        ok, msg = maintenance.set_kysec(flag, value)
        core.audit('修改 kysec 策略', msg, ok, flag)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _toggle_file(self):
        cur = ''
        for r in maintenance.kysec_status()['rows']:
            if r['flag'] == 'fpro':
                cur = r['value']
        target = 'off' if cur == 'on' else 'on'
        if not self.ask('文件保护（kysec fpro）当前：%s\n切换为 %s？\n开启后会保护关键系统文件不被篡改。' % (cur or '—', target)):
            return
        ok, msg = maintenance.set_kysec('fpro', target)
        core.audit('修改 kysec 文件保护', msg, ok, 'fpro')
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _whitelist(self):
        path = _app_path()
        if not path:
            self.logi('找不到本程序的可执行文件路径', 'warn')
            return
        ok, msg = maintenance.whitelist_app(path)
        core.audit('加入 kysec 执行白名单', msg, ok, path)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            self.logi('以后 kysec 执行控制开启时，本程序不会再被询问「是否允许执行」', 'info')
        self.refresh()

    def _sudo_check(self):
        sd = maintenance.sudoers_status()
        self.logi('—— sudoers 体检 ——', 'info')
        for line in (sd.get('visudo') or '').splitlines():
            self.logi('  ' + line, 'ok' if sd['ok'] else 'warn')
        self.logi('  /etc/sudoers.d：%s' % ('、'.join(sd['files']) or '空'), 'info')
        self.logi('  用户 %s sudo 权限：%s' % (sd.get('session_user'), '可用' if sd['user_sudo'] else '不可用'), 'ok' if sd['user_sudo'] else 'warn')
        if not sd['user_sudo']:
            self.logi('  修复：以 root 执行  usermod -aG sudo <用户名>  后重新登录；或编辑 /etc/sudoers.d 放行', 'warn')
        core.audit('sudoers 体检', 'ok=%s' % sd['ok'], sd['ok'])

    def _help(self):
        text = (
            '【1】kysec 拦截 / 提示「应用程序来源不明，是否允许执行」\n'
            '    · 执行控制（exectl）为 enforcing 时，未在白名单里的程序会被拦；\n'
            '    · 点「本程序加入执行白名单」把本程序标为 exectl=original；\n'
            '    · 其他程序：kysec_set -n exectl -v original /path/to/program；\n'
            '    · 临时排查：setstatus -f exectl warning（只警告）或 off（关闭）。\n\n'
            '【2】应用进程杀不掉 / 内核模块卸不掉\n'
            '    · 不是故障，多半是 kysec「进程保护 / 内核模块保护」在起作用；\n'
            '    · 反复 kill -9 没用；确认程序可信后在安全中心或本页关闭对应保护项再操作。\n\n'
            '【3】sudo 用不了 / sudoers 报错\n'
            '    · 本页「sudoers 体检」用 visudo -c 校验语法，语法错误会导致所有 sudo 失效；\n'
            '    · 修复：以 root 在 /etc/sudoers.d 下找到报错文件改回，或 visudo -f 编辑。\n\n'
            '【4】公用网络下 SSH / Ping 不通\n'
            '    · 麒麟公用网络默认不放行 22 与 ICMP；到「共享管家」右上角点网络徽标切换，\n'
            '      并保持「保留远程管理」勾选。\n\n'
            '【5】防病毒\n'
            '    · 请使用麒麟适配的安全软件（奇安信 / 前兆等），不要安装 360。')
        TextDialog(self, self.mode, '安全策略助手 · 常见问题说明', text).exec_()


# ---------------------------------------------------------------- 输入法守护
class ImeModule(BaseModule):
    key = 'ime'
    title = '输入法守护'
    subtitle = 'fcitx / fcitx5 / ibus 诊断：图标消失、Ctrl+空格 失效、搜狗版本不兼容 一键处理'
    columns = ['检查项', '状态', '说明']
    widths = [220, 140, 520]

    def build_actions(self):
        self.add_action('刷新诊断', self.refresh, primary=True)
        self.add_action('重启输入法', self._restart)
        self.add_action('备份并重建配置', self._backup)
        self.add_action('补自启项', self._autostart)
        self.add_stretch()
        self.add_action('使用建议', self._tips)

    def refresh(self):
        try:
            st = maintenance.ime_status()
        except Exception as exc:  # noqa
            self.logi('输入法诊断失败：%s' % exc, 'err')
            return
        rows = []
        rows.append(['当前输入法框架', st['framework'], '检测到进程：%d 个' % len(st['procs'])])
        rows.append(['输入法进程', '运行中' if st['procs'] else '未运行',
                     (st['procs'][0][:100] if st['procs'] else 'fcitx / fcitx5 / ibus 均未运行')])
        if st['pkgs']:
            pk = '、'.join('%s %s' % (p['name'], p['version'].split(':')[-1]) for p in st['pkgs'][:4])
        else:
            pk = '未检测到 fcitx / fcitx5 / ibus 软件包'
        rows.append(['已安装输入法框架', '%d 个' % len(st['pkgs']), pk])
        rows.append(['用户配置目录（%s）' % st['user'], '%d 个' % len(st['config_dirs']),
                     '、'.join(st['config_dirs']) or '~/.config/fcitx 不存在（首次登录会自动创建）'])
        rows.append(['配置备份', '%d 份' % len(st['backups']), '、'.join(st['backups'][:4]) or '尚无 .bak 备份'])
        rows.append(['开机自启', '已配置' if st['autostart'] else '缺失',
                     '、'.join(st['autostart']) or '未找到 fcitx 的 .desktop 自启项，可点「补自启项」'])
        rows.append(['/etc/rc.local', '存在' if st['rc_local'] else '不存在', '必要时用于补 fcitx 自启行'])
        sg = st['sogou']
        if sg['installed']:
            rows.append(['搜狗输入法', sg['version'], st['sogou_warn'] or '版本在兼容范围内（兼容版本 2.6.0.3571）'])
        else:
            rows.append(['搜狗输入法', '未安装', '系统自带 fcitx，兼容版本基线 2.6.0.3571'])
        self.set_rows(rows, '没有输入法诊断信息')
        self.logi('输入法：框架 %s，进程 %d 个，配置目录 %d 个，自启 %s' % (
            st['framework'], len(st['procs']), len(st['config_dirs']), '正常' if st['autostart'] else '缺失'),
            'ok' if st['procs'] and st['autostart'] else 'warn')
        if st['sogou_warn']:
            self.logi(st['sogou_warn'], 'warn')

    def _restart(self):
        ok, msg = maintenance.restart_ime()
        core.audit('重启输入法', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _backup(self):
        if not self.ask('把 ~/.config/fcitx（及 fcitx5）改名备份为 .bak-时间，然后重启输入法。\n'
                        '原配置不会删除，可随时改回名字恢复。继续？'):
            return
        ok, msg = maintenance.backup_ime_config()
        core.audit('备份输入法配置', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        if ok:
            ok2, msg2 = maintenance.restart_ime()
            self.logi(msg2, 'ok' if ok2 else 'warn')
            self.logi('如仍未恢复，请注销并重新登录一次桌面会话', 'info')
        self.refresh()

    def _autostart(self):
        ok, msg = maintenance.ensure_ime_autostart()
        core.audit('检查输入法自启', msg, ok)
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _tips(self):
        text = (
            '【1】只有某一个软件打不了中文\n'
            '    先重启那个软件（多数是 Qt/GTK 输入模块没加载），不要重装输入法。\n\n'
            '【2】输入法图标消失 / Ctrl+空格 失效\n'
            '    先点「重启输入法」（fcitx -r，以登录用户身份执行）；\n'
            '    还不行再点「备份并重建配置」，然后注销重新登录。\n\n'
            '【3】搜狗输入法版本不兼容\n'
            '    官方说明：搜狗高版本在部分麒麟镜像上不兼容，需要降级到 2.6.0.3571 左右；\n'
            '    本页「刷新诊断」会比对版本并提示。\n\n'
            '【4】开机后输入法不自启\n'
            '    正常靠 /etc/xdg/autostart/fcitx-autostart.desktop；\n'
            '    若缺失，点「补自启项」会在 /etc/rc.local 补一行 fcitx -d（写前备份）。\n\n'
            '【5】刚重装完 fcitx\n'
            '    sudo apt-get install -f fcitx fcitx-config-gtk 后重新登录。')
        TextDialog(self, self.mode, '输入法守护 · 使用建议', text).exec_()


# ---------------------------------------------------------------- 系统还原点（v1.4）
class SnapshotModule(BaseModule):
    key = 'snapshot'
    title = '系统还原点'
    subtitle = '关键配置快照（GRUB / fstab / Samba / sudoers / hosts / dconf / kysec / 包清单）：改坏了可一键回滚，还原前自动再备份'
    columns = ['还原点', '类型', '说明', '大小', '创建时间']
    widths = [250, 90, 270, 70, 140]

    def build_actions(self):
        self.add_action('创建还原点', self._create, primary=True)
        self.add_action('还原选中', self._restore, danger=True)
        self.add_action('详情', self._detail)
        self.add_action('删除选中', self._delete)
        self.add_action('刷新', self.refresh)
        self.add_stretch()
        self.add_action('打开目录', self._open)

    def build_extra(self):
        self._items = []
        if self.table:
            self.table.doubleClicked.connect(lambda *_: self._detail())

    def refresh(self):
        try:
            self._items = snapshot.list_snapshots()
        except Exception as exc:  # noqa
            self.logi('读取还原点失败：%s' % exc, 'err')
            self._items = []
        rows = []
        for it in self._items:
            tag = snapshot.TAG_LABELS.get(it.get('tag', ''), it.get('tag', '') or '手动')
            rows.append([it['name'], tag, it.get('note') or '—', core.human_size(it['size']), it['time']])
        self.set_rows(rows, '还没有还原点\n点「创建还原点」生成第一份（修改 GRUB / kysec 前也会自动创建）')
        if self._items:
            self.logi('共 %d 个还原点，最近：%s' % (len(self._items), self._items[0]['name']))

    def _selected(self):
        rows = self.table.selectionModel().selectedRows() if (self.table and self.table.selectionModel()) else []
        if not rows:
            return None
        r = rows[0].row()
        if 0 <= r < len(self._items):
            return self._items[r]
        return None

    def _need_root(self):
        if core.is_root():
            return True
        self.logi('该操作需要管理员权限（请以管理员身份运行麒麟运管）', 'warn')
        return False

    def _create(self):
        if not self._need_root():
            return
        note, ok = QInputDialog.getText(self, '创建还原点', '备注（可留空，例如：安装驱动前 / 改共享前）：')
        if not ok:
            return
        ok, msg, path = snapshot.create_snapshot('manual', note or '')
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self.refresh()

    def _restore(self):
        if not self._need_root():
            return
        it = self._selected()
        if not it:
            self.logi('请先在列表里选中一个还原点', 'warn')
            return
        if not self.ask('用还原点 %s（%s）回滚本机关键系统配置？\n\n'
                        '· 会写回：/etc/default/grub、/etc/fstab、/etc/samba/smb.conf、/etc/hosts、/etc/hostname、'
                        '/etc/rc.local、/etc/lightdm、/etc/sudoers.d、sources.list 等快照内文件；\n'
                        '· 还原前会自动先为当前状态创建一个「还原前自动」快照；\n'
                        '· dconf 桌面配置会以登录用户身份导入；\n'
                        '· 软件包只比对不增删，网络连接不覆盖（避免切断远程）。\n\n继续？' % (it['name'], it['tag'])):
            return
        ok, msg = snapshot.restore_snapshot(it['path'])
        for line in msg.splitlines():
            self.logi(line, 'ok' if ok else 'err')
        self.refresh()

    def _detail(self):
        it = self._selected()
        if not it:
            self.logi('请先选中一个还原点', 'warn')
            return
        TextDialog(self, self.mode, '还原点详情', snapshot.snapshot_detail(it['path'])).exec_()

    def _delete(self):
        it = self._selected()
        if not it:
            self.logi('请先选中一个还原点', 'warn')
            return
        if not self.ask('删除还原点 %s？此操作不可撤销。' % it['name']):
            return
        ok, msg = snapshot.delete_snapshot(it['path'])
        self.logi(msg, 'ok' if ok else 'err')
        self.refresh()

    def _open(self):
        core.ensure_dir(snapshot.SNAP_DIR)
        ok, msg = core.open_in_file_manager(snapshot.SNAP_DIR)
        self.logi(msg, 'ok' if ok else 'warn')