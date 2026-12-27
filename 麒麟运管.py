#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""麒麟运管 启动入口（默认以最高权限启动）。

用法：
    python3 麒麟运管.py            # 自动提权：sudo 免密 -> pkexec -> 图形密码框
    ./麒麟运管                     # 打包后的可执行文件，行为一样
    ./麒麟运管 --no-elevate        # 强制用标准权限启动（只看不改）
    KYLINOPS_NO_ELEVATE=1 ./麒麟运管 --self-test    # 无界面自检
"""

import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

os.environ.setdefault('QT_AUTO_SCREEN_SCALE_FACTOR', '1')
os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')
# 中文环境默认
if not os.environ.get('LANG'):
    os.environ['LANG'] = 'zh_CN.UTF-8'

try:
    from PyQt5.QtWidgets import QApplication  # noqa
except ImportError:
    sys.stderr.write(
        '缺少图形界面依赖 PyQt5。\n'
        '银河麒麟 V10 上安装：sudo apt install -y python3-pyqt5\n')
    sys.exit(1)


def main():
    from kylinops.app import run
    return run(sys.argv)


if __name__ == '__main__':
    sys.exit(main())
