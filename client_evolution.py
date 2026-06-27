# client_evolution.py
"""
可进化的个人桌面客户端 — 主入口
pywebview 窗口 + pystray 系统托盘 + WebSocket 通信

进化能力由内嵌 HTML/JS 实现（见 assets/evo_index.html），
Python 端只提供窗口/托盘/资源注入，保持轻量。

特性:
  - 420×680 无边框圆角窗口，可拖拽
  - 系统托盘：关闭窗口 → 隐藏到托盘，右键退出
  - WebSocket 连接 ws://localhost:8767，断线自动重连
  - 程序内嵌托盘图标（Pillow 生成，无需外部文件）
"""

import os
import sys
import json
import threading
import subprocess
import ctypes
import webview
import pystray
from PIL import Image, ImageDraw


# ═══════════════════════════════════════════════════════════════
#  配置
# ═══════════════════════════════════════════════════════════════

WINDOW_WIDTH  = 880
WINDOW_HEIGHT = 620
WINDOW_TITLE  = "龙神"
WS_URL        = "ws://localhost:8767"
MUTEX_NAME    = "Global\\LoongAgentSingleInstanceMutex_v1"

# ═══════════════════════════════════════════════════════════════
#  内嵌图标（程序生成，无需外部文件）
# ═══════════════════════════════════════════════════════════════

def create_tray_icon():
    """加载 app.ico 作为托盘图标，找不到时降级为 Pillow 程序绘制"""
    # 打包后 app.ico 在 _MEIPASS 目录，开发时在脚本同目录
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    ico_path = os.path.join(base, "app.ico")
    try:
        return Image.open(ico_path).resize((64, 64), Image.LANCZOS).convert("RGBA")
    except Exception:
        pass
    # 降级：程序绘制
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((2, 2, 62, 62), fill=(60, 70, 140, 255))
    draw.ellipse((6, 6, 58, 58), fill=(90, 110, 200, 255))
    draw.ellipse((16, 16, 48, 48), fill=(220, 230, 255, 255))
    draw.ellipse((26, 26, 38, 38), fill=(100, 130, 240, 255))
    return img


# ═══════════════════════════════════════════════════════════════
#  系统托盘
# ═══════════════════════════════════════════════════════════════

class TrayManager:
    """管理系统托盘图标和菜单"""

    def __init__(self, window):
        self.window = window
        self.tray: pystray.Icon = None
        self._setup()

    def _setup(self):
        icon_img = create_tray_icon()
        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self._show_window, default=True),
            pystray.MenuItem("退出", self._quit),
        )
        self.tray = pystray.Icon(WINDOW_TITLE, icon_img, WINDOW_TITLE, menu)

    def run(self):
        """在独立线程启动托盘"""
        threading.Thread(target=self.tray.run, daemon=True).start()

    def _show_window(self, icon, item=None):
        """从托盘恢复窗口"""
        if self.window:
            self.window.show()
            self.window.restore()

    def _quit(self, icon, item=None):
        """彻底退出：销毁窗口 + 停止托盘"""
        if self.window:
            self.window.destroy()
        if self.tray:
            self.tray.stop()
        os._exit(0)

    def stop(self):
        if self.tray:
            self.tray.stop()


# ═══════════════════════════════════════════════════════════════
#  窗口事件回调
# ═══════════════════════════════════════════════════════════════

class WindowCallbacks:
    """pywebview JS→Python 桥接 & 窗口生命周期"""

    def __init__(self, window, tray_mgr: TrayManager):
        self.window = window
        self.tray  = tray_mgr
        self._drag_start = None
        self._drag_win_pos = None

    def on_closing(self):
        """关闭窗口 → 隐藏到托盘（不退出）"""
        self.window.hide()
        return False  # 阻止默认关闭行为

    # JS → Python: 窗口拖拽
    def js_drag_start(self, screen_x, screen_y):
        self._drag_start = (screen_x, screen_y)
        self._drag_win_pos = (self.window.x, self.window.y)

    def js_drag_move(self, screen_x, screen_y):
        if not self._drag_start: return
        dx = screen_x - self._drag_start[0]
        dy = screen_y - self._drag_start[1]
        self.window.move(self._drag_win_pos[0] + dx, self._drag_win_pos[1] + dy)

    def js_drag_end(self):
        self._drag_start = None

    def js_minimize(self):
        """JS 触发最小化"""
        self.window.minimize()

    def js_hide(self):
        """JS 触发隐藏到托盘"""
        self.window.hide()

    def js_quit(self):
        """JS 触发退出"""
        self.tray._quit(None, None)

    def js_toggle_fullscreen(self):
        """JS 触发全屏切换"""
        self.window.toggle_fullscreen()


# ═══════════════════════════════════════════════════════════════
#  主入口
# ═══════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════
#  单例检测（Windows 全局互斥体）
# ═══════════════════════════════════════════════════════════════

def _try_activate_existing_instance():
    """
    尝试查找并激活已运行的龙神窗口。
    通过枚举所有顶级窗口，匹配标题来定位。
    返回 True 表示已找到并激活了已有实例（当前进程应退出）。
    """
    if os.name != 'nt':
        return False

    try:
        user32 = ctypes.windll.user32
        found_hwnd = ctypes.c_int(0)

        def enum_proc(hwnd, _lparam):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value

            if title == WINDOW_TITLE:
                if user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    if user32.IsIconic(hwnd):
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(hwnd)
                    user32.BringWindowToTop(hwnd)
                    found_hwnd.value = 1
                    return False
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
        user32.EnumWindows(WNDENUMPROC(enum_proc), 0)
        return found_hwnd.value != 0
    except Exception:
        return False


def _ensure_single_instance():
    """
    使用 Windows 全局互斥体确保单例运行。
    返回 True 表示当前进程是唯一的（或非 Windows 环境），
    返回 False 表示已有实例在运行（调用方应退出）。
    """
    if os.name != 'nt':
        return True

    try:
        kernel32 = ctypes.windll.kernel32
        mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        last_error = kernel32.GetLastError()

        if last_error == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(mutex)
            _try_activate_existing_instance()
            return False

        return True
    except Exception:
        return True


def _wsl_startupinfo():
    """创建隐藏窗口的 STARTUPINFO（兼容性优于 CREATE_NO_WINDOW）"""
    if os.name != 'nt':
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return si


def _wsl_run(cmd: str, timeout: int = 10) -> tuple:
    """在 WSL 中执行命令，返回 (returncode, stdout)"""
    try:
        r = subprocess.run(
            ["wsl.exe", "-d", "Hermes", "bash", "-c", cmd],
            capture_output=True, text=True, timeout=timeout,
            startupinfo=_wsl_startupinfo(),
        )
        return r.returncode, r.stdout.strip()
    except Exception as e:
        return -1, str(e)


def _wsl_popen(cmd: str) -> subprocess.Popen:
    """在 WSL 中后台启动进程（隐藏窗口）"""
    return subprocess.Popen(
        ["wsl.exe", "-d", "Hermes", "bash", "-c", cmd],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        startupinfo=_wsl_startupinfo(),
    )


def _check_port(port: int) -> bool:
    """检测 WSL 侧端口是否真正在监听（避免 portproxy 误判）"""
    rc, out = _wsl_run(f"ss -tln | grep ':{port} '", timeout=5)
    return rc == 0 and f":{port}" in out


def _log(msg: str):
    """写诊断日志到文件"""
    try:
        if getattr(sys, 'frozen', False):
            base = os.path.dirname(sys.executable)
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        log_path = os.path.join(base, "loong-client.log")
        with open(log_path, "a", encoding="utf-8") as f:
            import datetime
            f.write(f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n")
    except Exception:
        pass


def _ensure_services(window=None):
    """后台线程：检测并启动缺失的服务，就绪后通知客户端"""
    import time

    def _notify(msg):
        _log(msg)
        try:
            print(f"[启动] {msg}")
        except UnicodeEncodeError:
            print(f"[启动] {msg.encode('gbk', errors='replace').decode('gbk')}")
        if window:
            try:
                window.evaluate_js(f"addMessage('notify', '🐉 {msg}')")
            except Exception:
                pass

    try:
        _ensure_services_inner(_notify, window)
    except Exception as e:
        _log(f"‼ 线程崩溃: {type(e).__name__}: {e}")
        _notify(f"‼ 服务启动线程异常: {e}")


def _ensure_services_inner(_notify, window):
    import time

    # 检测 wsl.exe 是否可用
    rc, out = _wsl_run("echo ok", timeout=5)
    if rc != 0:
        _notify(f"⚠ WSL 不可用 (rc={rc}): {out}")
        _notify("💡 请手动启动: wsl.exe 中运行龙神服务")
        return

    _notify("⏳ 正在检测服务...")

    # 1. Ollama
    _log("检查 Ollama 端口 11434...")
    ollama_ok = _check_port(11434)
    _log(f"Ollama 端口结果: {ollama_ok}")
    if ollama_ok:
        _notify("✅ Ollama 已运行")
    else:
        _notify("⏳ 启动 Ollama...")
        try:
            _log("调用 _wsl_popen 启动 Ollama...")
            _wsl_popen("nohup ollama serve > /dev/null 2>&1 &")
            _log("_wsl_popen Ollama 完成")
        except Exception as e:
            _notify(f"⚠ 启动 Ollama 失败: {e}")
        for i in range(15):
            time.sleep(1)
            if _check_port(11434):
                _notify("✅ Ollama 就绪")
                break
        else:
            _notify("⚠ Ollama 启动超时(15s)")

    # 2. 龙神 server.py
    _log("检查龙神端口 8767...")
    server_ok = _check_port(8767)
    _log(f"龙神端口结果: {server_ok}")
    if server_ok:
        _notify("✅ 龙神服务端已运行")
    else:
        _notify("⏳ 启动龙神服务端...")
        try:
            _log("调用 _wsl_popen 启动龙神...")
            _wsl_popen(
                "cd ~/symbiotic-agent && "
                "PYTHONUNBUFFERED=1 nohup .venv/bin/python -u server.py "
                ">> /mnt/d/soso/projects/Loong-agent/dist/loong-server.log 2>&1 &"
            )
            _log("_wsl_popen 龙神 完成")
        except Exception as e:
            _notify(f"⚠ 启动龙神失败: {e}")
        for i in range(15):
            time.sleep(1)
            if _check_port(8767):
                _notify("✅ 龙神服务端就绪")
                break
        else:
            # 读取日志帮助诊断
            _, tail = _wsl_run("tail -5 /mnt/d/soso/projects/Loong-agent/dist/loong-server.log 2>/dev/null")
            _notify(f"⚠ 龙神启动超时(15s)，日志: {tail or '(空)'}")

    # 3. 龙珠 run_forest
    rc, out = _wsl_run("pgrep -f 'run_forest.py' | head -1")
    if rc == 0 and out:
        _notify(f"✅ 龙珠已运行 (PID {out})")
    else:
        _notify("⏳ 启动龙珠...")
        try:
            _log("调用 _wsl_popen 启动龙珠...")
            _wsl_popen(
                "cd ~/agent_data/dragonball && "
                "PYTHONUNBUFFERED=1 nohup python3 -u run_forest.py --resume "
                "> forest.log 2>&1 &"
            )
            _log("_wsl_popen 龙珠 完成")
        except Exception as e:
            _notify(f"⚠ 启动龙珠失败: {e}")
        for i in range(8):
            time.sleep(1)
            rc, out = _wsl_run("pgrep -f 'run_forest.py' | head -1")
            if rc == 0 and out:
                _notify(f"✅ 龙珠就绪 (PID {out})")
                break
        else:
            _, tail = _wsl_run("tail -5 ~/agent_data/dragonball/forest.log 2>/dev/null")
            _notify(f"⚠ 龙珠启动超时(8s)，日志: {tail or '(空)'}")

    _notify("🎉 服务检测完成")


def main():
    # 单例检测
    if not _ensure_single_instance():
        print("龙神已在运行，已切换到现有窗口。")
        sys.exit(0)

    # 清空启动日志（只保留最新一次）
    _log_path = os.path.join(
        os.path.dirname(sys.executable) if getattr(sys, 'frozen', False)
        else os.path.dirname(os.path.abspath(__file__)),
        "loong-client.log"
    )
    open(_log_path, "w", encoding="utf-8").close()

    # HTML 路径：支持 PyInstaller 打包后的路径解析
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    html_path = os.path.join(base, "assets", "evo_index.html")

    # 创建窗口
    window = webview.create_window(
        title=WINDOW_TITLE,
        url=f"file://{html_path}",
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        frameless=True,       # 无边框 → 自定义标题栏
        easy_drag=False,      # 由 HTML 自定义拖拽区控制
        on_top=False,
        resizable=True,
        min_size=(340, 500),
    )

    # 托盘
    tray_mgr = TrayManager(window)
    tray_mgr.run()

    # 窗口回调
    cb = WindowCallbacks(window, tray_mgr)
    window.events.closing += cb.on_closing

    # 暴露 JS→Python 接口
    window.expose(cb.js_drag_start)
    window.expose(cb.js_drag_move)
    window.expose(cb.js_drag_end)
    window.expose(cb.js_minimize)
    window.expose(cb.js_hide)
    window.expose(cb.js_quit)
    window.expose(cb.js_toggle_fullscreen)

    # 后台线程：检测并启动服务（不阻塞窗口显示）
    threading.Thread(target=_ensure_services, args=(window,), daemon=True).start()

    # 启动
    webview.start(debug=False, gui='edgechromium' if os.name == 'nt' else None)


if __name__ == '__main__':
    main()
