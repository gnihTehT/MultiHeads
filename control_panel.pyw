# -*- coding: utf-8 -*-
"""
MultiHeads - 墨水屏通知中心控制面板（流畅版）

改进：
  - 所有网络/文件轮询放到后台线程，主线程只负责刷新 UI，不再冻结
  - netstat 仅在点「停止服务」且非面板启动时才执行一次
  - 所有子进程调用都带 CREATE_NO_WINDOW，彻底消除闪烁黑框
  - 单实例锁，避免多开叠加
  - 文本框仅在内容变化时重绘，避免全量刷新
"""
import json
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.join(BASE_DIR, "server")
LOG_FILE = os.path.join(SERVER_DIR, "server_service.log")
PREVIEW_FILE = os.path.join(SERVER_DIR, "current_preview.png")
PYTHON = r"D:\python\python.exe"
PORT = 8765
HEALTH_URL = f"http://127.0.0.1:{PORT}/health"
RECENT_URL = f"http://127.0.0.1:{PORT}/recent"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
POLL_SEC = 2.0        # 后台轮询间隔
UI_TICK_MS = 300      # 主线程取结果间隔

_mutex_handle = None


def acquire_single_instance():
    """命名互斥锁，防止多开。返回 True=首次启动。"""
    global _mutex_handle
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        # 互斥体名称保持不变：避免与可能仍在运行的旧版实例锁不一致导致多开
        h = k32.CreateMutexW(None, False, "Quote0EinkControlPanel_SingleInstance")
        ERROR_ALREADY_EXISTS = 183
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            return False
        _mutex_handle = h  # 保住句柄，防止被 GC 释放
        return True
    except Exception:
        return True


def find_server_pid():
    """返回监听 8765 的进程 PID。仅在停止服务时调用一次。"""
    try:
        raw = subprocess.run(
            ["netstat", "-ano"], capture_output=True, timeout=5,
            creationflags=CREATE_NO_WINDOW,
        ).stdout
        out = raw.decode("utf-8", errors="ignore")  # 中文系统是 GBK，端口/PID 是 ASCII 够用
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0] == "TCP" \
                    and parts[1].endswith(f":{PORT}") \
                    and parts[3].upper() == "LISTENING":
                try:
                    return int(parts[-1])
                except ValueError:
                    pass
    except Exception:
        pass
    return None


def http_json(url, timeout=1.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def tail_log(max_lines=40):
    if not os.path.exists(LOG_FILE):
        return ""
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return "".join(lines[-max_lines:])
    except Exception:
        return ""


def send_test_toast(title, body):
    """用已注册的 WorkBuddy AppID 发测试 toast（后台线程调用）。"""
    ps = '''
$ErrorActionPreference='Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null
$t = %s
$b = %s
$xml = "<toast><visual><binding template=`"ToastGeneric`"><text>$t</text><text>$b</text></binding></visual></toast>"
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xml)
$toast = New-Object Windows.UI.Notifications.ToastNotification($doc)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('WorkBuddy.WorkBuddy').Show($toast)
''' % (json.dumps(title, ensure_ascii=False), json.dumps(body, ensure_ascii=False))
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True, timeout=15,
        creationflags=CREATE_NO_WINDOW,
    )


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("MultiHeads")
        self.root.geometry("720x600")
        self.root.minsize(640, 520)
        self.proc = None
        self.q = queue.Queue()
        self.last_recent = None
        self.last_log = None

        self._build_ui()
        # 后台轮询线程：所有耗时 IO 都在这里，主线程不再被阻塞
        threading.Thread(target=self._poll_worker, daemon=True).start()
        self._tick()

    def _build_ui(self):
        try:
            ttk.Style().theme_use("clam")
        except Exception:
            pass

        head = ttk.Frame(self.root, padding=(14, 10))
        head.pack(fill="x")
        ttk.Label(head, text="MultiHeads",
                  font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        ttk.Label(head, text="Windows 通知 → 墨水屏",
                  font=("Microsoft YaHei UI", 9), foreground="#666").pack(side="left", padx=12, pady=(6, 0))

        card = ttk.LabelFrame(self.root, text="服务状态", padding=12)
        card.pack(fill="x", padx=12, pady=(4, 8))
        self.lamp = tk.Canvas(card, width=18, height=18, highlightthickness=0)
        self.lamp.create_oval(2, 2, 16, 16, fill="#c0392b", outline="")
        self.lamp.pack(side="left", padx=(0, 10))
        self.status_var = tk.StringVar(value="检测中...")
        ttk.Label(card, textvariable=self.status_var,
                  font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        self.detail_var = tk.StringVar(value="")
        ttk.Label(card, textvariable=self.detail_var,
                  font=("Microsoft YaHei UI", 9), foreground="#666").pack(side="left", padx=14)

        disp = ttk.LabelFrame(self.root, text="当前显示", padding=10)
        disp.pack(fill="x", padx=12, pady=(0, 8))
        self.current_var = tk.StringVar(value="（无）")
        ttk.Label(disp, textvariable=self.current_var, font=("Microsoft YaHei UI", 10),
                  wraplength=660, justify="left").pack(anchor="w")

        bar = ttk.Frame(self.root, padding=(12, 0))
        bar.pack(fill="x", pady=(0, 8))
        self.btn_start = ttk.Button(bar, text="▶ 启动服务", command=self.start_service, width=14)
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_stop = ttk.Button(bar, text="■ 停止服务", command=self.stop_service, width=14)
        self.btn_stop.pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="查看预览", command=self.open_preview, width=12).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="测试弹窗", command=self.test_toast, width=12).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="刷新", command=self.refresh_now, width=8).pack(side="left")

        rf = ttk.LabelFrame(self.root, text="最近通知", padding=8)
        rf.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.recent_text = scrolledtext.ScrolledText(rf, height=8, font=("Consolas", 9),
                                                     wrap="word", state="disabled")
        self.recent_text.pack(fill="both", expand=True)

        lf = ttk.LabelFrame(self.root, text="服务日志", padding=8)
        lf.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.log_text = scrolledtext.ScrolledText(lf, height=8, font=("Consolas", 9),
                                                  wrap="none", state="disabled",
                                                  background="#1e1e1e", foreground="#d4d4d4")
        self.log_text.pack(fill="both", expand=True)

        self.hint = tk.StringVar(value="")
        ttk.Label(self.root, textvariable=self.hint, foreground="#888",
                  font=("Microsoft YaHei UI", 9), padding=(12, 0)).pack(fill="x")

    # ---------- 后台线程 ----------
    def _poll_worker(self):
        while True:
            health = http_json(HEALTH_URL)
            recent = http_json(RECENT_URL)
            log = tail_log()
            self.q.put(("data", health, recent, log))
            time.sleep(POLL_SEC)

    def _tick(self):
        """主线程：非阻塞取后台结果，只做轻量 UI 更新。"""
        try:
            while True:
                kind, health, recent, log = self.q.get_nowait()
                if kind == "data":
                    self._apply(health, recent, log)
                elif kind == "msg":
                    self.hint.set(health)
        except queue.Empty:
            pass
        self.root.after(UI_TICK_MS, self._tick)

    def _apply(self, health, recent, log):
        running = health is not None
        self.lamp.delete("all")
        self.lamp.create_oval(2, 2, 16, 16,
                              fill="#27ae60" if running else "#c0392b", outline="")
        self.status_var.set("运行中" if running else "已停止")
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")

        if health:
            self.detail_var.set(f"帧 #{health.get('seq', 0)} · http://192.168.3.10:{PORT} · 2秒刷新")
            self.current_var.set(health.get("text", "") or "（无）")
        else:
            self.detail_var.set("未启动（点「启动服务」）")
            self.current_var.set("（无）")

        lines = []
        if recent and recent.get("recent"):
            for it in recent["recent"][:12]:
                lines.append(f"#{it.get('seq','?'):>3}  {it.get('time',''):<5} "
                             f"[{it.get('app','?')}] {it.get('title','')} | {it.get('body','')}")
        recent_str = "\n".join(lines) if lines else "（暂无通知）"
        if recent_str != self.last_recent:
            self._set_text(self.recent_text, recent_str)
            self.last_recent = recent_str

        log_str = log or "（暂无日志，启动服务后会显示）"
        if log_str != self.last_log:
            self._set_text(self.log_text, log_str)
            self.log_text.see("end")
            self.last_log = log_str

    def _set_text(self, widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.configure(state="disabled")

    def refresh_now(self):
        self.hint.set("已请求刷新")

    # ---------- 按钮操作（耗时部分放后台线程）----------
    def start_service(self):
        if http_json(HEALTH_URL):
            messagebox.showinfo("提示", "服务已在运行")
            return
        if not os.path.exists(os.path.join(SERVER_DIR, "winnotify.py")):
            messagebox.showerror("错误", "找不到 server/winnotify.py")
            return

        def _do():
            try:
                logf = open(LOG_FILE, "a", encoding="utf-8")
                self.proc = subprocess.Popen(
                    [PYTHON, "winnotify.py"], cwd=SERVER_DIR,
                    stdout=logf, stderr=subprocess.STDOUT,
                    creationflags=CREATE_NO_WINDOW,
                )
                logf.close()
                self.q.put(("msg", f"服务已启动 PID {self.proc.pid}", None, None))
            except Exception as e:
                self.q.put(("msg", f"启动失败: {e}", None, None))
        threading.Thread(target=_do, daemon=True).start()
        self.hint.set("正在启动服务...")

    def stop_service(self):
        if not messagebox.askyesno("确认", "停止服务？停止后墨水屏不再接收通知。"):
            return

        def _do():
            pid = self.proc.pid if (self.proc and self.proc.poll() is None) else find_server_pid()
            if not pid:
                self.q.put(("msg", "服务未在运行", None, None))
                return
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
            self.proc = None
            self.q.put(("msg", f"已停止服务 PID {pid}", None, None))
        threading.Thread(target=_do, daemon=True).start()
        self.hint.set("正在停止服务...")

    def open_preview(self):
        if not os.path.exists(PREVIEW_FILE):
            messagebox.showinfo("提示", "还没有预览图")
            return
        try:
            os.startfile(PREVIEW_FILE)
        except Exception as e:
            messagebox.showerror("错误", str(e))

    def test_toast(self):
        def _do():
            try:
                send_test_toast("MultiHeads 测试通知", "来自 MultiHeads 的测试消息，应显示在墨水屏上")
                self.q.put(("msg", "测试弹窗已发送，约 2 秒后屏幕刷新", None, None))
            except Exception as e:
                self.q.put(("msg", f"发送失败: {e}", None, None))
        threading.Thread(target=_do, daemon=True).start()
        self.hint.set("正在发送测试弹窗...")


if __name__ == "__main__":
    if not acquire_single_instance():
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("已在运行", "MultiHeads 已经打开，请勿重复启动。")
        root.destroy()
        raise SystemExit(0)
    root = tk.Tk()
    App(root)
    root.mainloop()
