# -*- coding: utf-8 -*-
"""系统还原点（对应 Windows「系统还原」的思路）：关键系统配置快照的创建 / 还原 / 删除。

快照内容（只含配置，不含大文件）：
  /etc/default/grub、/etc/fstab、/etc/samba/smb.conf、/etc/hosts、/etc/hostname、
  /etc/rc.local、/etc/lightdm/lightdm.conf、/etc/apt/sources.list、
  /etc/sudoers.d/*、/etc/lightdm/lightdm.conf.d/*
  加上纯文本记录：dconf 桌面配置、kysec getstatus、dpkg 包清单、nmcli 连接清单、账号/组清单。

还原只写回配置类文件（不装/不删软件包，网络连接只比对不覆盖，避免把远程连接切断）；
还原前自动先为当前状态创建一个「还原前自动备份」。
"""

import glob
import json
import os
import pwd
import grp
import shutil
import tarfile
import time

from . import core

SNAP_DIR = os.path.join(core.STATE_DIR, 'snapshots')
ETC_FILES = [
    '/etc/default/grub',
    '/etc/fstab',
    '/etc/samba/smb.conf',
    '/etc/hosts',
    '/etc/hostname',
    '/etc/rc.local',
    '/etc/lightdm/lightdm.conf',
    '/etc/apt/sources.list',
]
ETC_DIRS = [
    '/etc/sudoers.d',
    '/etc/lightdm/lightdm.conf.d',
]
TAG_LABELS = {'manual': '手动', 'auto': '自动', 'before-restore': '还原前自动'}


def _stamp():
    return time.strftime('%Y%m%d-%H%M%S')


def _kc(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


# ---------------------------------------------------------------- 创建
def create_snapshot(tag='manual', note=''):
    """创建还原点。返回 (ok, msg, path)。"""
    if not core.is_root():
        return False, '需要管理员权限', ''
    core.ensure_dir(SNAP_DIR)
    stamp = _stamp()
    name = 'snap-%s.tar.gz' % stamp
    path = os.path.join(SNAP_DIR, name)
    n = 1
    while os.path.exists(path):
        name = 'snap-%s-%d.tar.gz' % (stamp, n)
        path = os.path.join(SNAP_DIR, name)
        n += 1
    stage = os.path.join(SNAP_DIR, '_stage_%s' % stamp)
    if os.path.isdir(stage):
        shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    contents = []
    try:
        for src in ETC_FILES:
            if os.path.isfile(src):
                dst = os.path.join(stage, src.lstrip('/'))
                core.ensure_dir(os.path.dirname(dst))
                shutil.copy2(src, dst)
                contents.append(src)
        for d in ETC_DIRS:
            if os.path.isdir(d):
                dst = os.path.join(stage, d.lstrip('/'))
                core.ensure_dir(dst)
                cnt = 0
                for fn in sorted(os.listdir(d)):
                    p = os.path.join(d, fn)
                    if os.path.isfile(p) and '.kylinops' not in fn and not fn.endswith(('.bak', '~')):
                        shutil.copy2(p, os.path.join(dst, fn))
                        cnt += 1
                if cnt:
                    contents.append('%s/（%d 个文件）' % (d, cnt))
        # dconf：以登录用户身份导出
        rc, out = core.run_as_user('dconf dump /', timeout=20)
        if rc == 0 and out.strip():
            with open(os.path.join(stage, 'dconf.ini'), 'w', encoding='utf-8') as fp:
                fp.write(out)
            contents.append('桌面配置 dconf（dconf dump /）')
        # 文本记录
        rc, out = core.sh('getstatus 2>/dev/null', 10)
        if out.strip():
            with open(os.path.join(stage, 'kysec.txt'), 'w', encoding='utf-8') as fp:
                fp.write(out)
        rc, out = core.sh('dpkg --get-selections 2>/dev/null | grep -v deinstall', 20)
        with open(os.path.join(stage, 'packages.txt'), 'w', encoding='utf-8') as fp:
            fp.write(out or '')
        rc, out = core.sh('nmcli -t -f NAME,UUID,TYPE,DEVICE connection show 2>/dev/null', 10)
        with open(os.path.join(stage, 'nmcli.txt'), 'w', encoding='utf-8') as fp:
            fp.write(out or '')
        rc, out = core.sh('getent passwd 2>/dev/null; echo "--- groups ---"; getent group 2>/dev/null', 10)
        with open(os.path.join(stage, 'accounts.txt'), 'w', encoding='utf-8') as fp:
            fp.write(out or '')
        if os.path.exists(os.path.join(stage, 'kysec.txt')):
            contents.append('kysec 安全状态（kysec.txt）')
        contents.append('软件包清单（packages.txt，只比对不自动增删）')
        contents.append('网络连接清单（nmcli.txt，只记录不自动还原）')
        contents.append('账号/组清单（accounts.txt）')
        meta = {
            'name': name, 'tag': tag, 'note': (note or '').strip()[:120],
            'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'host': core.sh('hostname 2>/dev/null')[1].strip(),
            'kernel': core.sh('uname -rm 2>/dev/null')[1].strip(),
            'version': getattr(core, 'APP_VERSION', ''),
            'contents': contents,
        }
        with open(os.path.join(stage, 'meta.json'), 'w', encoding='utf-8') as fp:
            json.dump(meta, fp, ensure_ascii=False, indent=2)
        with open(os.path.join(stage, 'README.txt'), 'w', encoding='utf-8') as fp:
            fp.write('麒麟运管 系统还原点\n创建时间：%s\n类型：%s\n备注：%s\n'
                     '包含：%s\n\n还原方法：在「麒麟运管 → 系统还原点」选中本快照点「还原选中」；\n'
                     '或在命令行：tar -xzf 本文件 -C / （会写回其中 etc/ 下的文件）。\n'
                     '注意：软件包清单只用于比对，不会自动安装/降级软件包；网络连接不会自动改写。\n'
                     % (meta['time'], TAG_LABELS.get(tag, tag), meta['note'] or '（无）', '、'.join(contents)))
        with tarfile.open(path, 'w:gz') as tf:
            for fn in sorted(os.listdir(stage)):
                tf.add(os.path.join(stage, fn), arcname=fn)
        size = os.path.getsize(path)
        core.audit('创建系统还原点', '%s（%s）' % (name, note or TAG_LABELS.get(tag, tag)), True, name)
        return True, '已创建还原点 %s（%s，%d 项配置，%s）' % (name, TAG_LABELS.get(tag, tag), len(contents), core.human_size(size)), path
    except Exception as exc:  # noqa
        return False, '创建还原点失败：%s' % exc, ''
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def auto_snapshot(reason):
    """写系统配置前的自动还原点；失败不影响主操作。返回 (ok, msg, path)。"""
    try:
        return create_snapshot('auto', reason)
    except Exception as exc:  # noqa
        return False, str(exc), ''


# ---------------------------------------------------------------- 查询
def _read_meta(path):
    meta = {}
    try:
        with tarfile.open(path, 'r:gz') as tf:
            member = tf.getmember('meta.json')
            fp = tf.extractfile(member)
            meta = json.loads(fp.read().decode('utf-8'))
    except Exception:
        pass
    return meta


def list_snapshots():
    """返回按时间倒序的快照列表：[{name, path, size, time, tag, note, contents}]"""
    items = []
    if not os.path.isdir(SNAP_DIR):
        return items
    for fn in os.listdir(SNAP_DIR):
        if not fn.startswith('snap-') or not fn.endswith('.tar.gz'):
            continue
        path = os.path.join(SNAP_DIR, fn)
        if not os.path.isfile(path):
            continue
        meta = _read_meta(path)
        st = os.stat(path)
        items.append({
            'name': fn, 'path': path, 'size': st.st_size,
            'time': meta.get('time') or time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
            'tag': meta.get('tag', 'manual'), 'note': meta.get('note', ''),
            'contents': meta.get('contents', []),
        })
    items.sort(key=lambda it: it['name'], reverse=True)
    return items


def snapshot_detail(path):
    meta = _read_meta(path)
    lines = ['快照文件：%s' % os.path.basename(path),
             '创建时间：%s' % meta.get('time', '—'),
             '类    型：%s' % TAG_LABELS.get(meta.get('tag', ''), meta.get('tag', '—')),
             '备    注：%s' % (meta.get('note') or '（无）'),
             '主 机 名：%s' % meta.get('host', '—'),
             '内    核：%s' % meta.get('kernel', '—'),
             '', '包含内容：']
    for c in meta.get('contents', []):
        lines.append('  · %s' % c)
    return '\n'.join(lines)


def _read_text(path, member):
    try:
        with tarfile.open(path, 'r:gz') as tf:
            fp = tf.extractfile(member)
            return fp.read().decode('utf-8', 'ignore') if fp else ''
    except Exception:
        return ''


# ---------------------------------------------------------------- 还原 / 删除
def _safe_member(name):
    if not name.startswith('etc/'):
        return False
    parts = name.split('/')
    return '..' not in parts and not name.startswith('/')


def restore_snapshot(path, make_backup=True):
    """把快照里的 etc/ 配置写回系统。返回 (ok, msg 多行)。"""
    if not core.is_root():
        return False, '需要管理员权限'
    if not path or not os.path.isfile(path):
        return False, '还原点文件不存在：%s' % path
    lines = []
    if make_backup:
        okb, msgb, pb = create_snapshot('before-restore', '还原 %s 之前自动备份' % os.path.basename(path))
        if okb:
            lines.append('已自动创建还原前快照：%s' % os.path.basename(pb))
        else:
            lines.append('警告：还原前自动快照失败（%s），继续还原' % msgb)
    tmp = '/tmp/kylinops-restore-%s' % _stamp()
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    restored = []
    try:
        with tarfile.open(path, 'r:gz') as tf:
            for m in tf.getmembers():
                if not m.isfile() or not _safe_member(m.name):
                    continue
                target_tmp = os.path.join(tmp, m.name)
                core.ensure_dir(os.path.dirname(target_tmp))
                src = tf.extractfile(m)
                if src is None:
                    continue
                with open(target_tmp, 'wb') as fp:
                    fp.write(src.read())
                try:
                    os.chmod(target_tmp, m.mode)
                except Exception:
                    pass
                target = '/' + m.name
                core.ensure_dir(os.path.dirname(target))
                # 写前把现有文件另存 .before-restore.<时间>，多一层保险
                if os.path.isfile(target) and '.kylinops-restore.bak' not in target:
                    try:
                        shutil.copy2(target, target + '.kylinops-restore.bak')
                    except Exception:
                        pass
                shutil.copy2(target_tmp, target)
                restored.append('/' + m.name)
        lines.append('已写回 %d 个文件：%s' % (len(restored), '、'.join(restored[:8]) + (' …' if len(restored) > 8 else '')))
    except Exception as exc:  # noqa
        shutil.rmtree(tmp, ignore_errors=True)
        return False, '\n'.join(lines + ['还原失败：%s' % exc])
    shutil.rmtree(tmp, ignore_errors=True)
    # 关联服务重新加载
    if '/etc/default/grub' in restored:
        rc, out = core.sh('update-grub 2>&1 | tail -3', 60)
        lines.append('已重新生成 GRUB 配置（update-grub %s）' % ('成功' if rc == 0 else '失败：' + out.strip()[:120]))
    if '/etc/samba/smb.conf' in restored:
        rc, out = core.sh('systemctl reload smbd 2>/dev/null || systemctl restart smbd 2>&1', 30)
        lines.append('Samba 配置已重新加载（%s）' % ('成功' if rc == 0 else '失败，请检查 smb.conf'))
    # dconf 以登录用户身份导入
    dconf_text = _read_text(path, 'dconf.ini')
    if dconf_text.strip():
        dtmp = '/tmp/kylinops-dconf-restore.ini'
        try:
            with open(dtmp, 'w', encoding='utf-8') as fp:
                fp.write(dconf_text)
            os.chmod(dtmp, 0o644)
            rc, out = core.run_as_user('dconf load / < %s' % dtmp, timeout=20)
            lines.append('桌面配置 dconf %s' % ('已导入' if rc == 0 else '导入失败：' + (out or '').strip()[:100]))
        except Exception as exc:  # noqa
            lines.append('dconf 导入异常：%s' % exc)
        finally:
            try:
                os.remove(dtmp)
            except Exception:
                pass
    # 软件包差异（只报告不自动处理）
    old_pkgs = set()
    for line in _read_text(path, 'packages.txt').splitlines():
        parts = line.split()
        if len(parts) >= 2:
            old_pkgs.add(parts[0].split(':')[0])
    rc, cur = core.sh('dpkg --get-selections 2>/dev/null | grep -v deinstall', 20)
    cur_pkgs = set(l.split()[0].split(':')[0] for l in (cur or '').splitlines() if l.split())
    if old_pkgs and cur_pkgs:
        added = sorted(cur_pkgs - old_pkgs)
        removed = sorted(old_pkgs - cur_pkgs)
        if added or removed:
            lines.append('软件包差异（仅提示，不自动增删）：现多出 %d 个%s；缺少 %d 个%s' % (
                len(added), '（%s）' % '、'.join(added[:6]) if added else '',
                len(removed), '（%s）' % '、'.join(removed[:6]) if removed else ''))
        else:
            lines.append('软件包清单与快照一致')
    lines.append('说明：网络连接（nmcli）不会自动覆盖，避免切断远程管理；需要时请对照快照内 nmcli.txt 手工恢复。')
    core.audit('还原系统还原点', os.path.basename(path), True, os.path.basename(path))
    return True, '\n'.join(lines)


def delete_snapshot(path):
    if not path:
        return False, '未选择还原点'
    real = os.path.realpath(path)
    base = os.path.realpath(SNAP_DIR)
    if not real.startswith(base + os.sep) or not os.path.isfile(real):
        return False, '只能删除还原点目录内的文件'
    try:
        os.remove(real)
        core.audit('删除系统还原点', os.path.basename(real), True, os.path.basename(real))
        return True, '已删除还原点 %s' % os.path.basename(real)
    except Exception as exc:  # noqa
        return False, '删除失败：%s' % exc