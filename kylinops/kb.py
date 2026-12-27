# -*- coding: utf-8 -*-
"""智能问答的本地知识库：全部是银河麒麟 V10 上真实可执行的命令与排查路径。"""

KB = [
    {
        'id': 'smb_not_visible',
        'tags': '共享 windows 看不到 网络邻居 发现 访问不了',
        'q': 'Windows 在「网络」里看不到麒麟的共享怎么办？',
        'a': '1) 确认 smbd 在运行：systemctl status smbd；\n'
             '2) 麒麟安全中心默认按「白名单」拦入站，必须放行 139/445，否则 Windows 连不上；\n'
             '3) 网络发现依赖 nmbd 与 avahi-daemon，两者都起来后 Windows 的「网络」才能自动列出本机；\n'
             '4) 直接在 Windows 资源管理器输入 \\\\IP 用地址访问，可绕开发现机制先验证共享本身是否正常。',
        'cmds': [('查看 Samba 服务状态', 'systemctl status smbd --no-pager -l', False),
                 ('查看 139/445 的防火墙规则', 'iptables -S | grep -E "445|139"', True),
                 ('启动网络发现相关服务', 'systemctl enable --now nmbd avahi-daemon', True)],
    },
    {
        'id': 'smb_permission',
        'tags': '权限 拒绝访问 只读 读写 无法写入 密码',
        'q': '能打开共享但提示「拒绝访问 / 没有权限写入」？',
        'a': 'Samba 的权限是「共享权限 × 文件系统权限」取交集：\n'
             '1) smb.conf 里 read only = no 才是读写共享；\n'
             '2) 目录本身要有对应属主/属组权限，否则 Samba 也写不进去；\n'
             '3) 指定了 valid users 时，Windows 输入的账号必须是该 Samba 用户；\n'
             '4) 修改后执行 smbcontrol all reload-config 或重启 smbd 生效。',
        'cmds': [('查看共享段配置', 'testparm -s 2>/dev/null | sed -n "/\\[/,/^$/p"', False),
                 ('查看目录权限', 'ls -ld /srv/share', False),
                 ('重载 Samba 配置', 'smbcontrol all reload-config', True)],
    },
    {
        'id': 'smb_user',
        'tags': '用户 samba 账号 密码 新增 登录失败',
        'q': '怎么新增一个能访问共享的账号？',
        'a': 'Samba 账号独立于系统账号：\n'
             '1) 先有系统用户（控制面板→用户账户 或 useradd）；\n'
             '2) sudo smbpasswd -a 用户名 设置 Samba 密码；\n'
             '3) sudo smbpasswd -e 用户名 启用账号；\n'
             '4) pdbedit -L 可查看已启用的 Samba 账号。',
        'cmds': [('列出 Samba 账号', 'pdbedit -L', True),
                 ('查看系统普通用户', "awk -F: '$3>=1000 && $3<65000 {print $1}' /etc/passwd", False)],
    },
    {
        'id': 'printer',
        'tags': '打印机 cups 打印 驱动 添加',
        'q': '打印机连不上 / 想共享打印机给 Windows？',
        'a': '麒麟用 CUPS 管打印机：\n'
             '1) lpstat -p 看已装打印机状态，lpinfo -v 看可用后端；\n'
             '2) 浏览器打开 http://localhost:631 可图形化管理 CUPS；\n'
             '3) 通过 Samba 共享需要在 smb.conf 有 [printers] 段且 printable = yes，\n'
             '   同时在 global 段设置 printing = cups、load printers = yes。',
        'cmds': [('查看打印机列表', 'lpstat -p -d', False),
                 ('查看可用打印后端', 'lpinfo -v 2>/dev/null | head -20', True),
                 ('检查 Samba 打印配置', 'testparm -s 2>/dev/null | grep -A5 "\\[printers\\]"', False)],
    },
    {
        'id': 'net_dns',
        'tags': 'dns 网络 不通 无法上网 ip 网关',
        'q': '网络能连上但域名解析不了？',
        'a': '按顺序排查：\n'
             '1) ip a 看地址、ip route 看默认网关；\n'
             '2) resolvectl status 或 cat /etc/resolv.conf 看 DNS；\n'
             '3) nmcli connection modify "连接名" ipv4.dns "223.5.5.5" 后 nmcli c up 重连；\n'
             '4) 麒麟安全中心「网络」里若为公用网络，部分端口会被拦，排查完记得按需调整。',
        'cmds': [('查看地址与路由', 'ip -br a; echo; ip route', False),
                 ('查看 DNS', 'resolvectl status 2>/dev/null | head -30', False),
                 ('连接状态', 'nmcli -t -f NAME,TYPE,DEVICE,STATE connection show --active', False)],
    },
    {
        'id': 'disk_full',
        'tags': '磁盘 满了 空间 清理 大文件',
        'q': '提示磁盘空间不足，怎么快速定位？',
        'a': '1) df -h 找占用高的分区；\n'
             '2) du -x -h --max-depth=1 / 排序找出大户；\n'
             '3) /var/log、/var/cache/apt、~/.cache 是最常见的增长点；\n'
             '4) journalctl --vacuum-size=200M 可压缩系统日志。',
        'cmds': [('分区占用', 'df -hT -x tmpfs -x devtmpfs', False),
                 ('根目录一级目录占用', "du -x -h --max-depth=1 / 2>/dev/null | sort -hr | head -12", True),
                 ('清理 apt 缓存', 'apt-get clean', True)],
    },
    {
        'id': 'boot_slow',
        'tags': '开机 慢 启动 卡 时间',
        'q': '开机变慢了，怎么查原因？',
        'a': '1) systemd-analyze blame 看各单元耗时；\n'
             '2) systemd-analyze critical-chain 看关键路径；\n'
             '3) journalctl -b -p err 看本次启动的错误；\n'
             '4) 常见元凶：等待网络的单元、显卡/打印服务、磁盘自检。',
        'cmds': [('启动耗时排行', 'systemd-analyze blame 2>/dev/null | head -15', False),
                 ('启动关键链', 'systemd-analyze critical-chain 2>/dev/null | head -15', False),
                 ('本次启动错误', 'journalctl -b -p err --no-pager | tail -30', False)],
    },
    {
        'id': 'apt_broken',
        'tags': 'apt dpkg 依赖 损坏 安装失败 报错',
        'q': '软件安装报依赖错误 / dpkg 被中断？',
        'a': '标准三步修复：\n'
             '1) sudo dpkg --configure -a 完成被中断的配置；\n'
             '2) sudo apt-get -f install 修复依赖；\n'
             '3) sudo apt-get update && sudo apt-get upgrade 再重试。\n'
             '若提示锁被占用，检查是否有其它 apt 进程在跑。',
        'cmds': [('完成未完成的配置', 'dpkg --configure -a', True),
                 ('修复依赖', 'apt-get -f install -y', True),
                 ('检查 apt 锁', 'fuser -v /var/lib/dpkg/lock 2>&1 | head', True)],
    },
    {
        'id': 'service_fail',
        'tags': '服务 启动失败 systemd 报错 unit',
        'q': '某个服务起不来，怎么定位？',
        'a': '1) systemctl status 服务名 -l 看退出码；\n'
             '2) journalctl -u 服务名 -n 100 --no-pager 看日志；\n'
             '3) 常见原因：配置文件语法、端口被占用、权限不足、依赖单元未启动。',
        'cmds': [('失败的服务', 'systemctl --failed --no-pager', False),
                 ('最近的错误日志', 'journalctl -p err -n 40 --no-pager', False)],
    },
    {
        'id': 'usb',
        'tags': 'usb 优盘 识别 不识别 移除 设备',
        'q': 'U 盘插上没反应 / 想安全移除？',
        'a': '1) lsusb 看设备是否被识别；\n'
             '2) dmesg | tail 看内核有没有报错；\n'
             '3) lsblk -f 看是否有块设备；\n'
             '4) 安全移除：udisksctl unmount -b /dev/sdb1 && udisksctl power-off -b /dev/sdb；\n'
             '5) 麒麟安全中心的「设备控制」可能禁用 USB 存储，需在安全中心放行。',
        'cmds': [('USB 设备列表', 'lsusb', False),
                 ('块设备', 'lsblk -f', False),
                 ('最近内核消息', 'dmesg 2>/dev/null | tail -20', True)],
    },
    {
        'id': 'kysec',
        'tags': 'kysec 权限不够 无法执行 脚本 签名',
        'q': '自己写的程序/脚本提示「权限不够」？',
        'a': '这是麒麟 kysec 的执行控制：默认只允许执行签名或白名单内的程序。\n'
             '1) getstatus 查看 exec control 状态；\n'
             '2) 图形化：安全中心 → 应用控制 → 添加信任；\n'
             '3) 命令行（谨慎）：sudo setstatus -f exectl off；\n'
             '4) 用解释器运行脚本（例如 bash 脚本.sh）通常不受该限制。',
        'cmds': [('查看 kysec 状态', 'getstatus', False),
                 ('本程序运行方式', 'echo "python3 麒麟运管.py 或 ./麒麟运管"', False)],
    },
    {
        'id': 'nvidia',
        'tags': '显卡 驱动 分辨率 黑屏 花屏',
        'q': '显卡驱动异常 / 分辨率不对？',
        'a': '1) lspci | grep -i vga 看显卡型号；\n'
             '2) 麒麟「设置→显示」里先切分辨率；\n'
             '3) 专有驱动可在「麒麟软件中心→驱动」或 apt 安装对应版本；\n'
             '4) 虚拟机里请关闭 3D 加速，否则容易出现花屏。',
        'cmds': [('显卡信息', 'lspci | grep -iE "vga|3d|display"', False),
                 ('已加载显卡模块', 'lsmod | grep -iE "nvidia|i915|amdgpu|vmwgfx"', False)],
    },
    {
        'id': 'hosts',
        'tags': 'hosts 域名 解析 内网 映射',
        'q': '想给内网机器起个名字，直接用名字访问共享？',
        'a': '编辑 /etc/hosts 添加「IP 主机名」即可，Samba 共享可直接用 hostname 访问。\n'
             '本程序的「网络管家 → hosts 编辑」提供了图形化编辑与备份。',
        'cmds': [('查看 hosts', 'cat /etc/hosts', False)],
    },
    {
        'id': 'share_conf',
        'tags': '共享 配置 smb.conf 语法 testparm 路径',
        'q': '手工改完 smb.conf 不生效？',
        'a': '1) testparm -s 先校验语法（本程序保存前会自动校验）；\n'
             '2) smbcontrol all reload-config 热加载，或 systemctl restart smbd；\n'
             '3) 注意 sambe 的「有效配置」以 testparm 输出为准，重复段会以最后一次为准。',
        'cmds': [('有效配置', 'testparm -s 2>/dev/null', False),
                 ('热加载配置', 'smbcontrol all reload-config', True)],
    },
    {
        'id': 'restore_smb',
        'tags': '还原 备份 恢复 smb.conf 回滚',
        'q': '改坏了 Samba 配置怎么回滚？',
        'a': '本程序每次写入前都会把原配置备份到 /var/lib/kylinops/backups/smb.conf.<时间>.bak。\n'
             '复制回去再用 testparm 校验、重启 smbd 即可。',
        'cmds': [('查看备份', 'ls -lt /var/lib/kylinops/backups | head', True)],
    },
    {
        'id': 'session',
        'tags': '会话 连接 谁在用 smbstatus 踢掉',
        'q': '怎么看谁在用我的共享？',
        'a': 'smbstatus -b 列出登录会话，-L 列出打开的文件；\n'
             '「共享管家 → 在线会话」做了图形化展示。需要时可 smbcontrol <pid> close-share 断开。',
        'cmds': [('在线会话', 'smbstatus -b', True),
                 ('打开的文件', 'smbstatus -L', True)],
    },
    {
        'id': 'firewall',
        'tags': '防火墙 端口 放行 安全中心 ksc',
        'q': '麒麟安全中心怎么放行某个端口？',
        'a': '麒麟 V10 的防火墙是白名单式（KSC 链）：\n'
             '1) 图形化：安全中心 → 网络保护 → 自定义规则；\n'
             '2) 规则文件在 /etc/kylin-firewall/custom_rules/*.xml，格式为 policy + filter；\n'
             '3) 本程序「共享管家 → 系统体检 → 放行端口」会自动写入 SMB.xml 并建开机放行服务。',
        'cmds': [('当前白名单', 'iptables -S KSC_IN_PRIVATE_ALLOW 2>/dev/null', True),
                 ('自定义规则文件', 'ls -l /etc/kylin-firewall/custom_rules', False)],
    },
    {
        'id': 'lib_missing',
        'tags': '运行库 so 缺失 依赖 打不开 程序',
        'q': '程序启动报 “error while loading shared libraries” ？',
        'a': '1) ldd 程序路径 | grep "not found" 找出缺的库；\n'
             '2) apt-file search 库名 找所属包，apt install 安装；\n'
             '3) ldconfig 刷新缓存。\n'
             '「运行库医生」可以扫描整个目录的 ELF 依赖。',
        'cmds': [('系统库缓存', 'ldconfig -p | wc -l', True),
                 ('glibc 版本', 'ldd --version | head -1', False)],
    },
    {
        'id': 'dconf',
        'tags': '配置 dconf gsettings 桌面 注册表 主题',
        'q': '麒麟有没有类似「注册表」的东西？',
        'a': 'Linux 桌面用 dconf/gsettings 存配置，路径形如 org.ukui.style.icon-theme：\n'
             'gsettings list-recursively 可全量导出，gsettings set 修改，dconf dump 可备份成文件。\n'
             '「桌面配置备份」模块提供了浏览、搜索、修改与导入导出。',
        'cmds': [('桌面配置总量', 'gsettings list-recursively | wc -l', False),
                 ('导出 ukui 配置', 'dconf dump /org/ukui/ | head -30', False)],
    },
    {
        'id': 'log_export',
        'tags': '日志 导出 报告 支持 反馈',
        'q': '怎么把故障日志打包给支持人员？',
        'a': '「日志哨兵」支持按级别/单元筛选并导出 Markdown 报告；\n'
             '命令行等价做法：journalctl --since today -p warning > 日志.txt。',
        'cmds': [('导出今日警告以上日志', "journalctl --since today -p warning --no-pager > ~/日志-$(date +%F).txt; echo 已导出", False)],
    },
    {
        'id': 'share_mount',
        'tags': '挂载 映射 网络驱动器 cifs smb',
        'q': '想把 Windows 或别的机器的共享挂到麒麟上？',
        'a': '1) 文件管理器地址栏输入 smb://IP/共享名 即可浏览（gio）；\n'
             '2) 长期使用：mount -t cifs -o username=xxx //IP/共享 /mnt/xx，可写入 /etc/fstab；\n'
             '3) 本程序「共享管家 → 管理驱动器」封装了这两种方式。',
        'cmds': [('已挂载的网络共享', 'gio mount -l 2>/dev/null | grep smb', False),
                 ('cifs 工具是否安装', 'which mount.cifs', False)],
    },
    # ---------------- v1.3 新增：按常见问题 9 大类补充 ----------------
    {
        'id': 'boot_stuck_logo',
        'tags': '卡logo 开不了机 进不去系统 emergency fsck 黑屏 grub',
        'q': '开机卡在麒麟 logo / 掉进 emergency mode / 黑屏进不去怎么办？',
        'a': '先在 GRUB 里临时加救援参数判断原因：\n'
             '1) 开机立刻按住 Shift（或反复按 Esc）进入 GRUB 菜单，选中银河麒麟按 e；\n'
             '2) 找到 linux 开头那一行，在 quiet splash 后面加 fsck.mode=force fsck.repair=yes（修文件系统）；\n'
             '3) 黑屏 / 花屏改加 nomodeset（禁用显卡驱动）；\n'
             '4) 按 F10 启动。能进系统后到「引导修复」点「写入救援参数」持久化，改前会自动备份可还原；\n'
             '5) 同一页面会核对 /etc/fstab 与 blkid 是否一致，fstab 写错设备是掉 emergency 的头号原因。',
        'cmds': [('当前内核启动参数', 'cat /proc/cmdline', False),
                 ('校验 fstab 是否有错', 'findmnt --verify', True),
                 ('查看 GRUB 启动参数', 'grep CMDLINE_LINUX_DEFAULT /etc/default/grub', False)],
    },
    {
        'id': 'login_flash_back',
        'tags': '登录 闪回 输密码 进不去 桌面 会话 黑屏',
        'q': '输入密码后又闪回登录界面 / 登录后黑屏？',
        'a': '按概率排查：\n'
             '1) 根分区满了（df -h 看 / 是否 100%）——最常见，先清日志/缓存；\n'
             '2) ~/.config 或 ~/.Xauthority / ~/.ICEauthority 属主权限不对（应为该用户自己）；\n'
             '3) ~/.face、~/.config 损坏：改名备份再重登，让它重新生成；\n'
             '4) 账号被锁或被设了过期时间：passwd -S 用户名 / chage -l 用户名；\n'
             '5) 都进不去时：GRUB 选 recovery 或加 init=/bin/bash，用 passwd 重置密码。\n'
             '「用户管理」可查看账号状态、解锁与修改生效时间。',
        'cmds': [('根分区与 /home 占用', 'df -h / /home 2>/dev/null', False),
                 ('查看账号锁定状态', 'passwd -S kylin', True),
                 ('查看用户目录权限', 'ls -ld ~ ~/.config ~/.Xauthority 2>/dev/null', False)],
    },
    {
        'id': 'ime_gone',
        'tags': '输入法 图标 消失 打不了中文 ctrl空格 fcitx 搜狗',
        'q': '输入法图标消失 / Ctrl+空格 切不出中文怎么办？',
        'a': '1) 先看进程：pgrep -a -f fcitx，没有就跑 fcitx -d（或 fcitx -r 重启）；\n'
             '2) 只有某个软件打不了中文：先重启那个软件，不要重装输入法；\n'
             '3) ~/.config/fcitx 损坏：改名成 fcitx.bak-时间（不要删），重启输入法或注销重登；\n'
             '4) 检查自启 /etc/xdg/autostart/fcitx-autostart.desktop 是否存在；\n'
             '5) 「输入法守护」页面提供诊断、重启、备份重建配置、补自启项。',
        'cmds': [('输入法进程', "pgrep -a -f 'fcitx|ibus' | head -5", False),
                 ('重启输入法（当前用户）', 'fcitx -r', False),
                 ('是否安装了 fcitx', "dpkg -l | grep -E '^ii.*fcitx' | awk '{print $2, $3}'", False)],
    },
    {
        'id': 'sogou_ime',
        'tags': '搜狗 输入法 不兼容 版本 崩溃 降级',
        'q': '搜狗输入法装不上 / 装了不能用？',
        'a': '官方与社区经验：搜狗高版本在部分银河麒麟镜像上不兼容，需要降到 2.6.0.3571 左右；\n'
             '1) dpkg -l | grep -i sogou 看当前版本；\n'
             '2) 卸载当前版本，装回兼容版本的 deb 包；\n'
             '3) 实在不行改用系统自带 fcitx + 拼音/五笔，更稳。',
        'cmds': [('查看搜狗版本', "dpkg -l | grep -i sogou | awk '{print $2, $3}'", False),
                 ('查看 fcitx 版本', 'fcitx --version 2>&1 | head -2', False)],
    },
    {
        'id': 'printer_no_print',
        'tags': '打印机 打不出来 ppd 驱动 foomatic 佳能 lbp cups',
        'q': '打印机驱动装了却打不出来 / 提示过滤失败？',
        'a': '1) 「打印雷达 → 环境体检」看 CUPS 是否运行、foomatic-rip 是否存在、队列是否卡住；\n'
             '2) 驱动包解出的 .ppd 没注册：用「注册 PPD 驱动」复制到 /usr/share/cups/model 并重启 cups；\n'
             '3) foomatic 被误删：apt-get install -f foomatic-db-engine foomatic-filters；\n'
             '4) 卡住任务：cancel -a 清空队列，再停用/启用打印机；\n'
             '5) 佳能 LBP 等型号需要先跑厂商 install.sh 指定设备，再回来添加；\n'
             '6) 实在不行用「IPP 直连添加」：ipp://打印机IP:631/printers/名称，绕过驱动成功率最高。',
        'cmds': [('打印服务状态', 'systemctl is-active cups', False),
                 ('队列与任务总览', 'lpstat -t 2>&1 | head -20', False),
                 ('最近的打印错误', 'journalctl -u cups -b -p err --no-pager | tail -10', True)],
    },
    {
        'id': 'pkg_broken',
        'tags': '软件 装不上 依赖 dpkg 中断 软件商店 空白 deb',
        'q': '软件装不上 / 双击 deb 没反应 / 修复依赖失败？',
        'a': '1) dpkg --audit 看有没有半装的包；\n'
             '2) apt-get -f install 补依赖；dpkg --configure -a 完成被中断的配置；\n'
             '3) 检查锁残留：/var/lib/dpkg/lock、lock-frontend、/var/cache/apt/archives/lock；\n'
             '   确认没有 apt 在跑后，可 fuser -k 锁文件或删除残留锁；\n'
             '4) 软件商店空白先看网络与软件源：apt-get update 逐源计时，看哪个源超时；\n'
             '5) 离线环境：把 deb 放同一目录，dpkg -i *.deb 失败后 apt-get -f install 补依赖。\n'
             '「系统修复」有「修复依赖」按钮（后台任务）。',
        'cmds': [('半装/损坏的包', 'dpkg --audit 2>&1 | head -10', True),
                 ('检查依赖完整性', 'apt-get check 2>&1 | tail -3', True),
                 ('查看锁文件', 'ls -l /var/lib/dpkg/lock* /var/cache/apt/archives/lock 2>&1', False)],
    },
    {
        'id': 'usb_not_mount',
        'tags': 'u盘 不挂载 只读 exfat ntfs 移动硬盘 看不到文件',
        'q': 'U 盘插上没反应 / 只读 / 看不到里面的文件？',
        'a': '1) 服务：systemctl is-active udisks2，必须 active；\n'
             '2) 残留目录：/media/用户名 下有同名空目录会导致不自动挂载，先清掉残留挂载点；\n'
             '3) 只读挂载：dmesg | grep -i ext4 看是否有文件系统错误（需 fsck），或是否被 kysec 设备管控拦；\n'
             '4) exfat / ntfs 看不到文件：确认 exfat-fuse / ntfs-3g 已安装；\n'
             '5) 「USB 值守」可列设备、安全移除（先卸载再断电）、看授权诊断。',
        'cmds': [('可移除存储设备', "lsblk -P -o NAME,TYPE,TRAN,SIZE,MOUNTPOINT,RM | grep -E 'TRAN=\"usb\"|RM=\"1\"'", False),
                 ('udisks2 服务状态', 'systemctl is-active udisks2', False),
                 ('exfat/ntfs 支持', 'which mount.exfat-fuse mount.ntfs 2>&1', False)],
    },
    {
        'id': 'kysec_block',
        'tags': 'kysec 拦截 安全 应用程序 来源不明 杀不掉 进程 白名单',
        'q': '程序提示「应用程序来源不明」被拦 / 进程杀不掉？',
        'a': '1) 查看安全状态：getstatus 看 exec control、process protect 等；\n'
             '2) 把可信程序加白名单：kysec_set -n exectl -v original /路径/程序；\n'
             '3) 临时只警告：setstatus -f exectl warning（排查用，别长期关）；\n'
             '4) 进程杀不掉 / 模块卸不掉：多半是 kysec 进程保护 / 内核模块保护，不是故障；\n'
             '5) 「安全策略助手」可集中查看与切换，并提供本程序一键入白名单；\n'
             '6) 防病毒请用奇安信/前兆等麒麟适配产品，不要装 360。',
        'cmds': [('kysec 当前状态', 'getstatus 2>&1', True),
                 ('查看程序执行标签', 'kysec_get -n exectl /usr/bin/ls', True),
                 ('查看进程保护', 'kysec_get -p 1 2>&1', True)],
    },
    {
        'id': 'wechat_inactive',
        'tags': '微信 系统未激活 激活 kylin-activation 打不开',
        'q': '微信提示「系统未激活」打不开？',
        'a': '社区与官方反馈：多数不是真没激活，而是激活组件版本问题；\n'
             '1) dpkg -l | grep kylin-activation 看版本；\n'
             '2) 异常时降级到 1.3.11-23 左右版本即可恢复；\n'
             '3) 用「系统修复 → 修复依赖」排除半装包影响。本软件只做检查与建议，不修改激活状态。',
        'cmds': [('激活组件版本', "dpkg -l | grep -i activation | awk '{print $2, $3}'", False),
                 ('激活服务状态', 'systemctl is-active kylin-activation 2>&1', False)],
    },
    {
        'id': 'slow_mutter',
        'tags': '卡顿 慢 mutter cpu 内存 文件管理器 启动',
        'q': '桌面卡顿 / 风扇狂转 / 文件管理器很慢？',
        'a': '1) top 或 ps 看谁占 CPU，mutter 高于 50% 时：设置 → 显示 → 高级 → 开启兼容模式；\n'
             '2) 内存与交换：free -h，交换使用高说明内存不足；\n'
             '3) 开机慢：systemd-analyze blame 看 Top 耗时单元；\n'
             '4) 文件管理器慢：清理缩略图缓存 ~/.cache/thumbnails，或检查磁盘是否将满（>90% 会明显变慢）；\n'
             '5) WPS 格式错乱、浏览器新窗口慢属于应用层问题，本软件只做记录与建议，不强行优化。',
        'cmds': [('内存与交换', 'free -h', False),
                 ('CPU 占用前 8', 'ps -eo pid,user,pcpu,pmem,comm --sort=-pcpu | head -9', False),
                 ('启动耗时 Top 8', 'systemd-analyze blame 2>/dev/null | head -8', False)],
    },
    {
        'id': 'sleep_display',
        'tags': '休眠 睡眠 唤醒 双屏 4k 蓝牙 花屏 分辨率',
        'q': '休眠唤醒后黑屏 / 双屏 4K 显示异常 / 蓝牙连不上？',
        'a': '1) 唤醒黑屏：先切到 TTY（Ctrl+Alt+F2）看是否活着，再切回；或改用「仅关闭显示器」；\n'
             '2) 双屏/4K：用 xrandr 看输出与分辨率，UKUI 显示设置里调整缩放；刷新率过高可能花屏；\n'
             '3) 蓝牙：systemctl status bluetooth，bluetoothctl 重新配对；\n'
             '4) 显卡驱动问题导致的黑屏：GRUB 加 nomodeset 先进系统（「引导修复」可写入）。',
        'cmds': [('显示输出与分辨率', 'xrandr --current 2>/dev/null | head -15', False),
                 ('蓝牙服务状态', 'systemctl is-active bluetooth 2>&1', False),
                 ('本次启动错误', 'journalctl -b -p err --no-pager | tail -10', True)],
    },
    {
        'id': 'user_account',
        'tags': '用户 账号 密码 过期 锁定 用户组 新增用户',
        'q': '怎么新增用户 / 改密码 / 设置账号到期时间？',
        'a': '「用户管理」模块按 Windows 本地用户和组的习惯做了图形化：\n'
             '1) 添加用户：用户名、全名、密码、主组/附加组、Shell、账户到期时间；\n'
             '2) 修改密码：chpasswd 写入，可勾选「下次登录必须修改」并同时解锁；\n'
             '3) 用户组：主组（-g）与附加组（-G，如 sudo、sambashare、lpadmin）；\n'
             '4) 生效时间：账户到期日（chage -E）、密码有效期（-M）、到期前提醒（-W）、过期宽限（-I）；\n'
             '5) 禁用/启用账户：usermod -L / -U；删除用户可选是否同时删除主目录。\n'
             '命令行等价：useradd -m 用户名；passwd 用户名；chage -E 2027-06-30 用户名。',
        'cmds': [('列出可登录用户', "awk -F: '$3>=1000 && $3<60000 {print $1, $3, $6, $7}' /etc/passwd", False),
                 ('查看某账号有效期', 'chage -l kylin', True),
                 ('查看账号锁定状态', 'passwd -S kylin', True)],
    },
]
