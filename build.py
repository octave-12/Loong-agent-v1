# build.py
"""
PyInstaller 打包脚本 — 龙神桌面客户端

用法:
    pip install pyinstaller pillow pystray pywebview
    python build.py

输出: dist/龙神.exe (Windows) 或 dist/龙神 (Linux)

注意:
  - Windows 打包需要 Windows 环境执行
  - Linux 打包生成可执行文件
  - --add-data 将 assets/ 内嵌到打包中
"""

import os, sys
import PyInstaller.__main__

# 确定路径分隔符（Windows ; / Linux :）
sep = ';' if sys.platform == 'win32' else ':'

PyInstaller.__main__.run([
    'client_evolution.py',
    '--name=龙神',
    '--onefile',
    '--windowed',                    # 无控制台窗口
    '--icon=app.ico',                # 任务栏图标
    '--clean',
    f'--add-data=assets{sep}assets', # 打包内嵌 HTML
    f'--add-data=app.ico{sep}.',      # 任务栏+系统托盘图标
    '--hidden-import=webview.platforms.edgechromium',
    '--hidden-import=pystray._win32',
    '--hidden-import=PIL._imaging',
    '--hidden-import=json',
    '--hidden-import=threading',
    '--exclude-module=torch',        # 客户端不依赖 torch
    '--noconfirm',
])
