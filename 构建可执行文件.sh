#!/bin/bash
# 在银河麒麟上重新打包单文件可执行程序（用于换架构 / 改代码后重打包）
# 用法： bash 构建可执行文件.sh
# 输出： dist/麒麟运管（本机架构的单文件程序），并覆盖到脚本所在目录的「麒麟运管」
#
# 注意：PyInstaller 不能跨架构打包。本脚本打出来的程序只能在当前 CPU 架构上运行。
#       飞腾/鲲鹏（ARM64）等机器如果只是要运行，不需要构建：
#       直接双击「启动麒麟运管.sh」或运行 bash 启动麒麟运管.sh，会自动用源码方式启动。
set -e

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

show_msg() {
    # 图形界面双击运行时，出错信息额外弹框，避免终端一闪而过看起来“没反应”
    echo "$1" >&2
    if [ -n "${DISPLAY:-}" ]; then
        if command -v zenity >/dev/null 2>&1 && zenity --error --title="麒麟运管 · 构建" --width=520 --text="$1" 2>/dev/null; then
            return 0
        fi
        if command -v kdialog >/dev/null 2>&1 && kdialog --title "麒麟运管 · 构建" --error "$1" 2>/dev/null; then
            return 0
        fi
        if command -v xmessage >/dev/null 2>&1 && xmessage -center "$1" 2>/dev/null; then
            return 0
        fi
        if command -v python3 >/dev/null 2>&1; then
            python3 - "$1" <<'PY' 2>/dev/null && return 0
import sys
try:
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("麒麟运管 · 构建", sys.argv[1])
except Exception:
    sys.exit(1)
PY
        fi
    fi
}

# 读取 ELF 文件的 CPU 架构（e_machine 在文件偏移 18 处，占 2 字节）
elf_arch() {
    [ -f "$1" ] || return 1
    local magic m
    magic="$(od -An -t x1 -N 4 "$1" 2>/dev/null | tr -d ' \n')"
    if [ "$magic" != "7f454c46" ]; then
        echo "非ELF"
        return 0
    fi
    m="$(od -An -t u2 -j 18 -N 2 "$1" 2>/dev/null | tr -d ' ')"
    case "$m" in
        62)  echo "x86_64" ;;
        183) echo "aarch64" ;;
        258) echo "loongarch64" ;;
        *)   echo "unknown($m)" ;;
    esac
}

on_error() {
    rc=$?
    [ "$rc" = "0" ] && return 0
    echo "" >&2
    echo "[构建失败] 出错行：$1，退出码：$rc" >&2
    echo "常见原因：当前目录不完整（缺 源码/）；未安装 python3-pyqt5；无法联网安装 PyInstaller；本机架构没有对应的编译环境。" >&2
    echo "提示：ARM（飞腾/鲲鹏）等机器只是要运行的话，不需要构建；直接运行 bash 启动麒麟运管.sh，会自动用源码启动。" >&2
    show_msg "构建失败（退出码 $rc）。
请先看终端里的错误信息。
ARM 机器不需要构建：直接运行 bash 启动麒麟运管.sh 即可用源码启动。"
    exit "$rc"
}
trap 'on_error $LINENO' ERR

# 兼容两种摆放：① 脚本与 源码/ 同级（标准交付包） ② 脚本就在 源码/ 目录里
if [ -f "$HERE/源码/麒麟运管.py" ]; then
    SRC="$HERE/源码"
elif [ -f "$HERE/麒麟运管.py" ]; then
    SRC="$HERE"
else
    echo "找不到 源码/麒麟运管.py。" >&2
    echo "请确认「构建可执行文件.sh」和「源码」文件夹放在同一个目录下，再在终端运行：bash 构建可执行文件.sh" >&2
    show_msg "找不到 源码/麒麟运管.py。
请确认「构建可执行文件.sh」和「源码」文件夹在同一个目录下，再在终端运行：
bash 构建可执行文件.sh"
    exit 1
fi
cd "$SRC"

ARCH="$(uname -m)"
echo "[1/3] 检查依赖与架构…"
echo "  当前架构：$ARCH　系统：$(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | cut -d= -f2- | tr -d '\"')"
if ! command -v python3 >/dev/null 2>&1; then
    echo "缺少 python3，请先安装：sudo apt install -y python3 python3-pyqt5" >&2
    exit 1
fi

if ! python3 -c "import PyQt5.QtWidgets" 2>/dev/null; then
    echo "缺少 python3-pyqt5，正在尝试安装…" >&2
    if command -v pkexec >/dev/null 2>&1 && pkexec apt-get install -y python3-pyqt5; then
        :
    elif sudo -n apt-get install -y python3-pyqt5 2>/dev/null; then
        :
    elif sudo apt-get install -y python3-pyqt5; then
        :
    else
        echo "安装 python3-pyqt5 失败，请手动执行： sudo apt install -y python3-pyqt5" >&2
        exit 1
    fi
fi
python3 -c "import PyQt5.QtWidgets" 2>/dev/null || {
    echo "PyQt5 仍不可用，请先装好 python3-pyqt5 再构建。" >&2
    exit 1
}

if ! python3 -m PyInstaller --version >/dev/null 2>&1; then
    echo "未安装 PyInstaller，正在安装 4.10（Python 3.8 用 4.10 最稳）…" >&2
    if ! python3 -m pip --version >/dev/null 2>&1; then
        if command -v pkexec >/dev/null 2>&1 && pkexec apt-get install -y python3-pip; then
            :
        elif sudo -n apt-get install -y python3-pip 2>/dev/null; then
            :
        elif sudo apt-get install -y python3-pip; then
            :
        fi
    fi
    python3 -m pip --version >/dev/null 2>&1 || {
        echo "缺少 pip，无法安装 PyInstaller。请先执行： sudo apt install -y python3-pip" >&2
        exit 1
    }
    python3 -m pip install --user -i https://pypi.tuna.tsinghua.edu.cn/simple "pyinstaller==4.10" \
        || python3 -m pip install --user -i https://pypi.tuna.tsinghua.edu.cn/simple "pyinstaller==4.10" --break-system-packages \
        || {
            echo "安装 PyInstaller 失败（可能没有联网）。请联网后重试，或直接运行 bash 启动麒麟运管.sh 用源码启动。" >&2
            exit 1
        }
fi
PYI_VER="$(python3 -m PyInstaller --version 2>/dev/null | head -1)"
echo "  PyInstaller：$PYI_VER"
case "$PYI_VER" in
  4.10*) ;;
  *) echo "  [警告] 建议使用 PyInstaller 4.10（Python 3.8 + PyQt5 5.14 环境下兼容性最好），当前为 $PYI_VER，继续打包…" ;;
esac

echo "[2/3] 打包（本机架构 $ARCH）…"
rm -rf build dist *.spec
python3 -m PyInstaller --noconfirm --clean --onefile --windowed --name 麒麟运管 麒麟运管.py

if [ ! -f ./dist/麒麟运管 ]; then
    echo "打包命令结束但没有生成 dist/麒麟运管，构建失败。" >&2
    exit 1
fi

echo "[3/3] 自检…"
QT_QPA_PLATFORM=offscreen KYLINOPS_SELFTEST=1 KYLINOPS_NO_ELEVATE=1 ./dist/麒麟运管

cp -f ./dist/麒麟运管 "$HERE/麒麟运管-$ARCH"
chmod +x "$HERE/麒麟运管-$ARCH"
# 默认名「麒麟运管」只在它不存在或本来就是同架构时才覆盖，避免把另一个架构的二进制冲掉
DEFAULT_BIN="$HERE/麒麟运管"
if [ ! -f "$DEFAULT_BIN" ] || [ "$(elf_arch "$DEFAULT_BIN")" = "$ARCH" ]; then
    cp -f ./dist/麒麟运管 "$DEFAULT_BIN"
    chmod +x "$DEFAULT_BIN"
    echo "已更新：$DEFAULT_BIN 与 $HERE/麒麟运管-$ARCH"
else
    echo "已更新：$HERE/麒麟运管-$ARCH（原有 $DEFAULT_BIN 是其它架构，已保留；启动器会自动按架构选择）"
fi
ls -lh "$HERE/麒麟运管-$ARCH"
sha256sum "$HERE/麒麟运管-$ARCH" 2>/dev/null || sha256sum ./dist/麒麟运管
echo "完成。本机架构 $ARCH 的可执行文件已保存为：$HERE/麒麟运管-$ARCH（仅适用于 $ARCH，其它架构请在该架构机器上重新运行本脚本）"
echo "提示：其它架构的机器不需要重新构建也可以运行——带上「源码」文件夹，双击 启动麒麟运管.sh 即可（会自动用源码启动）。"