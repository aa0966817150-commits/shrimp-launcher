"""
王陽明 FiveM 伺服器登入器 + 釣蝦自動按 E 程式（視窗版）

安裝：
    pip install pydirectinput keyboard

執行：
    python shrimp_launcher.py
    或點兩下 start_launcher.bat

第一次打開時，先設定你自己的帳號、密碼和 FiveM 伺服器位址。
伺服器位址可以填 IP:連接埠（例如 123.45.67.89:30120），
或 cfx.re/join/xxxxxx 這種加入代碼。
登入後按「登入並進入伺服器」，程式會自動打開 FiveM 並連到該伺服器。
帳號密碼會存在程式旁邊的 login_config.json，密碼只存加密後的雜湊值，不存明碼。

想重新設定帳號密碼：把 login_config.json 刪掉，再重新打開程式即可。
"""

import hashlib
import hmac
import json
import os
import random
import re
import subprocess
import sys
import secrets
import threading
import urllib.request
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, simpledialog

import keyboard
import pydirectinput

# ===== 可調整設定 =====
APP_OWNER_NAME = "王陽明"
SERVER_NAME = "兔色伺服器"
DEFAULT_SERVER = "cfx.re/join/8em75zb"  # 兔色休閒 RP online
SPAM_INTERVAL_SECONDS = 0.45
DEFAULT_INTERVAL_SECONDS = 3.0
KEY_HOLD_SECONDS = 0.08
APP_VERSION = "2026.12.26.6"
UPDATE_URL = "https://raw.githubusercontent.com/aa0966817150-commits/shrimp-launcher/main/shrimp_launcher.py"
# ======================

CONFIG_PATH = Path(__file__).resolve().parent / "login_config.json"


def _version_tuple(version: str) -> tuple:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def check_for_update() -> None:
    """開啟時檢查 GitHub 新版；有新版就自己下載、換好並重新開啟。

    只換 shrimp_launcher.py 本身，backend_url.txt、金錢紀錄和同意分享
    設定都留在原資料夾，不會被更新洗掉。檢查失敗就照常用舊版打開。
    """
    if os.environ.get("SHRIMP_JUST_UPDATED") == "1":
        return
    try:
        request = urllib.request.Request(
            UPDATE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=5) as response:
            remote = response.read().decode("utf-8")
        match = re.search(r'APP_VERSION\s*=\s*"([0-9.]+)"', remote)
        if not match:
            return
        remote_version = match.group(1)
        if _version_tuple(remote_version) <= _version_tuple(APP_VERSION):
            return
        compile(remote, "shrimp_launcher.py", "exec")  # 先確認新版程式沒壞
        current_file = Path(__file__).resolve()
        backup_file = current_file.with_suffix(".py.bak")
        temp_file = current_file.with_suffix(".py.new")
        backup_file.write_text(current_file.read_text(encoding="utf-8"), encoding="utf-8")
        temp_file.write_text(remote, encoding="utf-8")
        os.replace(temp_file, current_file)
        print(f"已自動更新到 {remote_version}，重新開啟程式…")
        env = dict(os.environ, SHRIMP_JUST_UPDATED="1")
        subprocess.Popen([sys.executable, str(current_file)], env=env)
        raise SystemExit(0)
    except SystemExit:
        raise
    except Exception:
        return

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0

mode = None  # None / "spam" / "timed"
should_exit = False
learned_interval = DEFAULT_INTERVAL_SECONDS
learning = False
learning_first_press_at = None
last_recorded_press_at = 0.0
status_text = "已停止。先按「快速連按」試試看，不用知道秒數。"


# ---------- 登入帳號密碼 ----------

def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000
    ).hex()


def load_config():
    if not CONFIG_PATH.exists():
        return None
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_config(username: str, password: str, server: str = "") -> None:
    salt = secrets.token_hex(16)
    data = {
        "username": username,
        "salt": salt,
        "password_hash": hash_password(password, salt),
        "server": server,
    }
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def check_login(username: str, password: str) -> bool:
    config = load_config()
    if not config:
        return False
    if username != config.get("username"):
        return False
    expected = config.get("password_hash", "")
    actual = hash_password(password, config.get("salt", ""))
    return hmac.compare_digest(actual, expected)


def update_server(server: str) -> None:
    config = load_config() or {}
    config["server"] = server
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_player_count(server: str):
    """查詢 FiveM 伺服器目前在線人數，回傳 (目前人數, 最大人數)。"""
    server = server.strip()
    code = ""
    if "cfx.re/join/" in server:
        code = server.split("cfx.re/join/")[-1].strip("/ ").split("/")[0]
    elif server and ":" not in server and "." not in server:
        code = server

    urls = []
    if code:
        urls.append(f"https://frontend.cfx-services.net/api/servers/single/{code}")
        urls.append(f"https://servers-frontend.fivem.net/api/servers/single/{code}")
    if ":" in server:
        address = server.replace("fivem://connect/", "").strip("/ ")
        urls.append(f"http://{address}/dynamic.json")

    last_error = None
    for url in urls:
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://servers.fivem.net/"})
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8"))
            data = payload.get("Data", payload)
            clients = data.get("clients")
            if clients is None and isinstance(data.get("players"), list):
                clients = len(data["players"])
            max_clients = data.get("sv_maxclients") or data.get("sv_maxClients")
            if max_clients is None and isinstance(data.get("vars"), dict):
                max_clients = data["vars"].get("sv_maxClients") or data["vars"].get("sv_maxclients")
            if clients is not None:
                return int(clients), int(max_clients) if max_clients else None
        except Exception as exc:  # 換下一個網址再試
            last_error = exc
    raise RuntimeError(str(last_error) if last_error else "查不到伺服器人數")


def fetch_online_players(server: str):
    """查詢目前在線玩家名單（公開資料，只有名字，沒有金錢等私人資料）。"""
    server = server.strip()
    code = ""
    if "cfx.re/join/" in server:
        code = server.split("cfx.re/join/")[-1].strip("/ ").split("/")[0]
    elif server and ":" not in server and "." not in server:
        code = server

    urls = []
    if code:
        urls.append(f"https://frontend.cfx-services.net/api/servers/single/{code}")
        urls.append(f"https://servers-frontend.fivem.net/api/servers/single/{code}")
    if ":" in server:
        address = server.replace("fivem://connect/", "").strip("/ ")
        urls.append(f"http://{address}/players.json")

    last_error = None
    for url in urls:
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://servers.fivem.net/"})
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8"))
            data = payload.get("Data", payload) if isinstance(payload, dict) else payload
            players = data.get("players", []) if isinstance(data, dict) else data
            names = []
            for player in players or []:
                if isinstance(player, dict) and player.get("name"):
                    ping = player.get("ping")
                    names.append(f"{player['name']}" + (f"（ping {ping}）" if ping is not None else ""))
            if names:
                return names
        except Exception as exc:
            last_error = exc
    raise RuntimeError(str(last_error) if last_error else "查不到在線玩家名單")


def launch_fivem(server: str) -> str:
    """打開 FiveM 並連到伺服器，回傳結果訊息。"""
    server = server.strip()
    for prefix in ("fivem://connect/", "fivem://"):
        if server.lower().startswith(prefix):
            server = server[len(prefix):]
            break
    server = server.strip("/ ")

    try:
        if server:
            # 一般身分直接開啟；只有用管理員身分執行時才透過 explorer.exe，
            # 避免 FiveM 跳出 elevated privileges 錯誤，也避免檔案總管一直跳出來
            is_admin = False
            try:
                import ctypes
                is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
            except Exception:
                pass
            if is_admin:
                subprocess.Popen(["explorer.exe", f"fivem://connect/{server}"])
            else:
                os.startfile(f"fivem://connect/{server}")
            return f"正在打開 FiveM 並連到伺服器：{server}"
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        fivem_exe = Path(local_app_data) / "FiveM" / "FiveM.exe"
        if fivem_exe.exists():
            subprocess.Popen([str(fivem_exe)])
            return "正在打開 FiveM（還沒填伺服器位址，先只打開遊戲）"
        os.startfile("fivem://")
        return "正在打開 FiveM"
    except Exception as exc:
        return f"打開 FiveM 失敗：{exc}。請確認電腦有安裝 FiveM，或手動打開 FiveM 後再連伺服器。"


# ---------- 釣蝦腳本邏輯 ----------

def set_status(text: str) -> None:
    global status_text
    status_text = text


def set_mode(new_mode) -> None:
    global mode, learning
    learning = False
    mode = None if mode == new_mode else new_mode
    if mode == "spam":
        set_status(f"▶ 快速連按中：每 {SPAM_INTERVAL_SECONDS} 秒按一次 E")
    elif mode == "timed":
        set_status(f"▶ 定時模式中：每 {learned_interval:.1f} 秒按一次 E")
    else:
        set_status("⏸ 已暫停")


def stop_all() -> None:
    global mode, learning
    mode = None
    learning = False
    set_status("⏸ 已停止")


def start_learning() -> None:
    global mode, learning, learning_first_press_at
    mode = None
    learning = True
    learning_first_press_at = None
    set_status("🎣 學習模式：切到 FiveM，自己按 E 下竿，出現提示時再按一次 E")


def on_e_pressed(_event) -> None:
    global learning, learning_first_press_at, learned_interval, last_recorded_press_at

    if not learning or mode is not None:
        return

    now = time.monotonic()
    if now - last_recorded_press_at < 0.5:
        return
    last_recorded_press_at = now

    if learning_first_press_at is None:
        learning_first_press_at = now
        set_status("已記錄下竿時間，等提示出現後再按一次 E…")
        return

    interval = now - learning_first_press_at
    learning = False
    learning_first_press_at = None

    if interval < 1 or interval > 120:
        set_status(f"測到的間隔是 {interval:.1f} 秒，看起來不太對，請重新學習一次")
        return

    learned_interval = interval
    set_status(f"✅ 學到了：間隔約 {learned_interval:.1f} 秒。按「用學到的秒數」開始")


def press_e() -> None:
    pydirectinput.keyDown("e")
    time.sleep(KEY_HOLD_SECONDS)
    pydirectinput.keyUp("e")


def is_fivem_focused() -> bool:
    """只在 FiveM 遊戲程式在最前面時才按鍵。

    用程式名稱判斷，不用視窗標題，避免 Discord 或瀏覽器標題有
    FiveM / GTA 字樣時誤判，害使用者切視窗沒辦法打字。
    """
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
        if not process:
            return False
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(
                process, 0, buffer, ctypes.byref(size))
            if not ok:
                return False
            exe_name = buffer.value.lower().rsplit("\\", 1)[-1]
            return exe_name in ("fivem.exe", "gta5.exe", "fivem_b2802_gtaprocess.exe") or exe_name.startswith("fivem")
        finally:
            ctypes.windll.kernel32.CloseHandle(process)
    except Exception:
        return False


def find_fivem_hwnds():
    """找出所有 FiveM/GTA 視窗，大的排前面（遊戲本體通常最大）。"""
    try:
        import ctypes
        from ctypes import wintypes
        found = []

        def callback(hwnd, _lparam):
            if not ctypes.windll.user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
            if not process:
                return True
            try:
                size = wintypes.DWORD(1024)
                buffer = ctypes.create_unicode_buffer(size.value)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                        process, 0, buffer, ctypes.byref(size)):
                    exe_name = buffer.value.lower().rsplit("\\", 1)[-1]
                    if exe_name.startswith("fivem") or exe_name == "gta5.exe":
                        rect = wintypes.RECT()
                        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                        # GTA 本體優先，其次面積大的視窗
                        priority = 2 if "gtaprocess" in exe_name or exe_name == "gta5.exe" else 1
                        found.append((priority, area, hwnd))
            finally:
                ctypes.windll.kernel32.CloseHandle(process)
            return True

        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        ctypes.windll.user32.EnumWindows(enum_proc(callback), 0)
        found.sort(reverse=True)
        return [hwnd for _priority, _area, hwnd in found]
    except Exception:
        return []


def find_fivem_hwnd():
    hwnds = find_fivem_hwnds()
    return hwnds[0] if hwnds else None


def post_key_to_fivem(key: str) -> bool:
    """把按鍵送到所有 FiveM/GTA 視窗，不影響目前打字的視窗。"""
    hwnds = find_fivem_hwnds()
    if not hwnds:
        return False
    try:
        import ctypes
        vk = {"e": 0x45, "1": 0x31, "2": 0x32, "enter": 0x0D}.get(key.lower())
        if vk is None:
            return False
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        lparam_down = 1 | (scan << 16)
        lparam_up = 1 | (scan << 16) | (1 << 30) | (1 << 31)
        for hwnd in hwnds[:4]:
            ctypes.windll.user32.PostMessageW(hwnd, 0x0100, vk, lparam_down)
        time.sleep(KEY_HOLD_SECONDS)
        for hwnd in hwnds[:4]:
            ctypes.windll.user32.PostMessageW(hwnd, 0x0101, vk, lparam_up)
        return True
    except Exception:
        return False


worker_state = {"last_ad_at": 0.0}


def worker() -> None:
    next_press_at = 0.0
    previous_mode = None

    while not should_exit:
        now = time.monotonic()

        if mode != previous_mode:
            next_press_at = 0.0
            previous_mode = mode

        if mode is not None and now >= next_press_at:
            if is_fivem_focused():
                if status_text.startswith("⏸ 切視窗暫停中"):
                    set_status("▶ 已切回 FiveM，繼續自動釣蝦")
                press_e()
                # 每30秒自動按 A、D 左右動一下，避免站太久被踢
                if now - worker_state.get("last_ad_at", 0) > 30:
                    worker_state["last_ad_at"] = now
                    pydirectinput.keyDown("a")
                    time.sleep(0.3)
                    pydirectinput.keyUp("a")
                    pydirectinput.keyDown("d")
                    time.sleep(0.3)
                    pydirectinput.keyUp("d")
            else:
                # FiveM 不接受背景按鍵：切視窗就暫停，不干擾打字，
                # 切回遊戲自動繼續。畫面上寫清楚，不讓人以為還在釣。
                if not status_text.startswith("⏸ 切視窗暫停中"):
                    set_status("⏸ 切視窗暫停中：遊戲不接受背景按鍵，"
                               "切回 FiveM 會自動繼續釣")
            interval = SPAM_INTERVAL_SECONDS if mode == "spam" else learned_interval
            next_press_at = time.monotonic() + interval

        time.sleep(0.02)


# ---------- 視窗 ----------

def apply_dark_theme(root: tk.Tk) -> None:
    """深色介面，跟排行榜追蹤器截圖一樣的風格。"""
    root.configure(bg="#0e0a24")
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background="#0e0a24")
    style.configure("TLabel", background="#0e0a24", foreground="#f1efff",
                    font=("Microsoft JhengHei", 11))
    style.configure("TButton", background="#221a4d", foreground="#f1efff",
                    font=("Microsoft JhengHei", 11), borderwidth=0, padding=(14, 7))
    style.map("TButton", background=[("active", "#2e2370")])
    style.configure("TEntry", fieldbackground="#221a4d", foreground="#f1efff",
                    insertcolor="#ff7ae0", borderwidth=0, padding=6)


class NeonButton(tk.Canvas):
    """圓角霓虹按鈕：主按鈕粉紫色、一般按鈕深紫色、停止按鈕紅色。"""

    STYLES = {
        "primary": ("#e91e9c", "#ff4ecd", "#ffd1ec", "white"),
        "secondary": ("#221a4d", "#2e2370", "#6366f1", "#e0e7ff"),
        "danger": ("#3f1230", "#571a42", "#f43f5e", "#fda4af"),
    }

    def __init__(self, parent, text, command, style="secondary"):
        super().__init__(parent, height=54, bg="#0e0a24", highlightthickness=0, cursor="hand2")
        self.text = text
        self.command = command
        self.style = style
        self.hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self.command())

    def _set_hover(self, hover):
        self.hover = hover
        self._draw()

    def _draw(self):
        width = self.winfo_width()
        if width <= 10:
            return
        fill, hover_fill, border, fg = self.STYLES[self.style]
        self.delete("all")
        # 外層光暈 + 圓角本體
        self._rounded(2, 2, width - 2, 52, 14, fill="", outline=border, width=2)
        self._rounded(4, 4, width - 4, 50, 12, fill=hover_fill if self.hover else fill, outline="")
        # 上緣高光
        self.create_line(18, 9, width - 18, 9, fill="white", width=1)
        self.create_text(width // 2, 27, text=self.text, fill=fg,
                         font=("Microsoft JhengHei", 12, "bold"))

    def _rounded(self, x1, y1, x2, y2, r, **kwargs):
        points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
                  x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(points, smooth=True, **kwargs)


def show_main_window(username: str, server: str = "") -> None:
    global should_exit

    root = tk.Tk()
    apply_dark_theme(root)
    root.title(f"{username} 的釣蝦自動腳本 v{APP_VERSION}")
    root.geometry("1200x760")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text=f"{username} 的釣蝦自動腳本",
        font=("Microsoft JhengHei", 18, "bold"), foreground="#ff7ae0",
    ).pack(pady=(0, 8))

    ttk.Label(frame, text=f"已登入：{username}").pack(pady=(0, 12))

    # 橫式三欄版面：左=伺服器，中=釣魚+金錢，右=賭蝦計算
    columns = ttk.Frame(frame)
    columns.pack(fill="both", expand=True)
    left = ttk.Frame(columns, padding=(0, 0, 10, 0))
    left.pack(side="left", fill="both", expand=True)
    middle = ttk.Frame(columns, padding=(10, 0, 10, 0))
    middle.pack(side="left", fill="both", expand=True)
    right = ttk.Frame(columns, padding=(10, 0, 0, 0))
    right.pack(side="left", fill="both", expand=True)

    # 伺服器位址已內建，不用每次輸入
    def on_enter_server() -> None:
        set_status(launch_fivem(DEFAULT_SERVER))

    ttk.Label(left, text="🎮 兔色伺服器", font=("Microsoft JhengHei", 13, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 8))
    NeonButton(left, "🎮 進入 FiveM 伺服器", on_enter_server, style="primary").pack(fill="x", pady=(0, 14))

    player_count_label = ttk.Label(
        left, text="兔色伺服器目前人數：查詢中…",
        font=("Microsoft JhengHei", 15, "bold"), foreground="#22d3ee")
    player_count_label.pack(pady=(0, 4))

    player_count_time = ttk.Label(left, text="", font=("Microsoft JhengHei", 10))
    player_count_time.pack(pady=(0, 8))

    def refresh_player_count() -> None:
        address = DEFAULT_SERVER

        def work() -> None:
            try:
                clients, max_clients = fetch_player_count(address)
                text = f"兔色伺服器目前人數：{clients}"
                if max_clients:
                    text += f" / {max_clients}"
                text += " 人"
                root.after(0, lambda: player_count_label.config(text=text))
                root.after(0, lambda: player_count_time.config(
                    text=f"最後更新：{time.strftime('%H:%M:%S')}（每 30 秒自動更新）"))
            except Exception:
                root.after(0, lambda: player_count_label.config(
                    text="兔色伺服器目前人數：查詢失敗"))
                root.after(0, lambda: player_count_time.config(
                    text="請確認網路正常，或按「更新人數」再試一次"))

        threading.Thread(target=work, daemon=True).start()

    def auto_refresh_player_count() -> None:
        refresh_player_count()
        root.after(30000, auto_refresh_player_count)

    NeonButton(left, "↻ 更新人數", refresh_player_count).pack(fill="x", pady=(0, 10))

    def show_online_players() -> None:
        window = tk.Toplevel(root)
        apply_dark_theme(window)
        window.title("兔色伺服器在線玩家")
        window.geometry("380x520")
        window.resizable(False, False)
        inner = ttk.Frame(window, padding=18)
        inner.pack(fill="both", expand=True)
        title_label = ttk.Label(inner, text="查詢中…",
                                font=("Microsoft JhengHei", 15, "bold"), foreground="#ff7ae0")
        title_label.pack(anchor="w", pady=(0, 12))
        listbox = tk.Listbox(inner, bg="#1d173f", fg="#f1efff", borderwidth=0,
                             highlightthickness=0, font=("Microsoft JhengHei", 12),
                             selectbackground="#2e2370")
        listbox.pack(fill="both", expand=True)

        def work() -> None:
            try:
                names = fetch_online_players(DEFAULT_SERVER)
                def update() -> None:
                    title_label.config(text=f"目前在線：{len(names)} 人")
                    listbox.delete(0, "end")
                    if names and all(name.startswith("Player") for name in names):
                        listbox.insert("end", "  兔色伺服器把玩家名字隱藏了")
                        listbox.insert("end", "  公開資料全部顯示 Player")
                        listbox.insert("end", "  沒辦法從外面看到誰在線上")
                        listbox.insert("end", "  要看名字請進遊戲裡看玩家名單")
                        return
                    for index, name in enumerate(names, start=1):
                        listbox.insert("end", f"  {index}. {name}")
                root.after(0, update)
            except Exception:
                root.after(0, lambda: title_label.config(text="查詢失敗，請稍後再試"))

        threading.Thread(target=work, daemon=True).start()

    NeonButton(left, "👥 查看所有在線玩家", show_online_players).pack(fill="x", pady=(0, 14))

    ttk.Label(middle, text="🎣 釣魚 / 釣蝦功能（自動按 E）",
              font=("Microsoft JhengHei", 13, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 8))

    buttons = [
        ("▶ 快速連按 E（F6）— 不用知道秒數", lambda: set_mode("spam")),
        ("🎣 學習秒數（F7）— 手動釣一次給它看", start_learning),
        ("▶ 用學到的秒數（F8）", lambda: set_mode("timed")),
        ("⏸ 停止（F9）", stop_all),
    ]
    for text, command in buttons:
        style = "danger" if "停止" in text else "secondary"
        NeonButton(middle, text, command, style=style).pack(fill="x", pady=5)

    # ----- 自動吃喝：數字1吃、數字2喝，每10分鐘一次 -----
    eat_state = {"running": False}

    def eat_drink_loop() -> None:
        while eat_state["running"] and not should_exit:
            if is_fivem_focused():
                pydirectinput.press("1")
                time.sleep(3)
                if eat_state["running"]:
                    pydirectinput.press("2") if is_fivem_focused() else post_key_to_fivem("2")
            else:
                post_key_to_fivem("1")
                time.sleep(3)
                if eat_state["running"]:
                    post_key_to_fivem("2")
                set_status("🍔 已自動吃食物、喝水（數字1吃、數字2喝）")
            for _ in range(600):  # 等10分鐘，期間可隨時停止
                if not eat_state["running"] or should_exit:
                    return
                time.sleep(1)

    def toggle_eat_drink() -> None:
        eat_state["running"] = not eat_state["running"]
        if eat_state["running"]:
            set_status("🍔 自動吃喝開啟：每10分鐘按1吃、按2喝")
            threading.Thread(target=eat_drink_loop, daemon=True).start()
        else:
            set_status("🍔 自動吃喝已停止")

    NeonButton(middle, "🍔 自動吃喝（1吃 2喝）", toggle_eat_drink).pack(fill="x", pady=(10, 0))

    # ----- 我的金錢紀錄 -----
    ttk.Label(middle, text="💰 我的金錢紀錄",
              font=("Microsoft JhengHei", 13, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(14, 8))

    money_log_path = CONFIG_PATH.parent / "money_log.json"

    def load_money_log():
        if not money_log_path.exists():
            return []
        try:
            return json.loads(money_log_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []

    money_summary = ttk.Label(middle, text="", wraplength=370, justify="left")

    def render_money_summary() -> None:
        log = load_money_log()
        if not log:
            money_summary.config(text="還沒有紀錄。把你現在的金錢輸進去，按「記錄」就開始追蹤。")
            return
        last = log[-1]
        lines = [f"上次記錄：${last['amount']:,}（{last['time']}）"]
        if len(log) >= 2:
            diff = last["amount"] - log[-2]["amount"]
            sign = "+" if diff >= 0 else ""
            lines.append(f"跟上次比：{sign}${diff:,}")
        today = time.strftime("%Y-%m-%d")
        today_log = [item for item in log if item["time"].startswith(today)]
        if len(today_log) >= 2:
            today_diff = today_log[-1]["amount"] - today_log[0]["amount"]
            sign = "+" if today_diff >= 0 else ""
            lines.append(f"今天總共變化：{sign}${today_diff:,}")
        lines.append(f"共記錄 {len(log)} 次")
        money_summary.config(text="\n".join(lines))

    money_row = ttk.Frame(middle)
    money_row.pack(fill="x", pady=(0, 8))
    money_entry = ttk.Entry(money_row)
    money_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

    def record_money() -> None:
        raw = money_entry.get().strip().replace(",", "").replace("$", "").replace(" ", "")
        try:
            amount = int(float(raw))
        except ValueError:
            money_summary.config(text="請輸入數字，例如 1500000 或 1,500,000")
            return
        log = load_money_log()
        log.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "amount": amount})
        try:
            money_log_path.write_text(
                json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        money_entry.delete(0, "end")
        render_money_summary()
        set_status(f"已記錄目前金錢：${amount:,}")

    record_button = NeonButton(money_row, "記錄", record_money, style="primary")
    record_button.configure(width=110)
    record_button.pack(side="right")

    money_summary.pack(anchor="w", pady=(0, 6))
    render_money_summary()

    def test_gambling_luck() -> None:
        # 純娛樂：隨機擲骰子，不能預測也不保證會贏
        dice = [random.randint(1, 6) for _ in range(3)]
        total = sum(dice)
        luck = random.randint(1, 100)
        if luck >= 80:
            advice = "今天手氣看起來不錯，小賭怡情就好"
        elif luck >= 50:
            advice = "運氣普通，見好就收"
        else:
            advice = "今天先別賭，去釣魚比較穩"
        set_status(f"🎲 骰子 {dice}，總點數 {total}｜今日賭運 {luck}%｜{advice}")

    ttk.Label(right, text="🎲 賭蝦計算", font=("Microsoft JhengHei", 13, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 8))
    NeonButton(right, "🎲 測今天賭運（娛樂用）", test_gambling_luck).pack(fill="x", pady=(0, 10))

    def show_fishing_bet_calculator() -> None:
        """賭博釣魚勝率計算：輸入下注、賠率、預估勝率，算期望值。"""
        window = tk.Toplevel(root)
        apply_dark_theme(window)
        window.title("賭博釣魚勝率計算")
        window.geometry("400x520")
        window.resizable(False, False)
        inner = ttk.Frame(window, padding=20)
        inner.pack(fill="both", expand=True)

        ttk.Label(inner, text="🎣 賭博釣魚勝率計算",
                  font=("Microsoft JhengHei", 16, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 6))
        ttk.Label(inner, text="不能預測會不會贏，但可以算這樣賭划不划算。",
                  wraplength=350).pack(anchor="w", pady=(0, 16))

        fields = {}
        for key, label, default in [
            ("bet", "下注金額", "10000"),
            ("odds", "賠率（贏了拿回幾倍，含本金）", "2.0"),
            ("win_rate", "你預估的勝率（%）", "50"),
        ]:
            ttk.Label(inner, text=label).pack(anchor="w", pady=(0, 4))
            entry = ttk.Entry(inner)
            entry.insert(0, default)
            entry.pack(fill="x", pady=(0, 14), ipady=5)
            fields[key] = entry

        result_label = ttk.Label(inner, text="", wraplength=350, justify="left")

        def calculate() -> None:
            try:
                bet = float(fields["bet"].get().replace(",", ""))
                odds = float(fields["odds"].get())
                win_rate = float(fields["win_rate"].get()) / 100
            except ValueError:
                result_label.config(text="請輸入正確的數字")
                return
            if bet <= 0 or odds <= 1 or not 0 <= win_rate <= 1:
                result_label.config(text="下注要大於 0、賠率要大於 1、勝率要在 0 到 100 之間")
                return
            win_profit = bet * (odds - 1)
            expected = win_rate * win_profit - (1 - win_rate) * bet
            break_even = 100 / odds
            if expected > 0:
                advice = "長期來看期望值是正的，但單次還是有可能輸"
            elif expected < 0:
                advice = "長期來看期望值是負的，賭久了會虧，建議不要下或下小一點"
            else:
                advice = "剛好打平，純粹賭運氣"
            result_label.config(text=(
                f"贏了賺：${win_profit:,.0f}\n"
                f"輸了賠：${bet:,.0f}\n"
                f"至少要 {break_even:.1f}% 勝率才不虧\n"
                f"平均每賭一次期望值：${expected:+,.0f}\n\n{advice}"))

        NeonButton(inner, "計算我划不划算", calculate, style="primary").pack(fill="x", pady=(4, 14))
        result_label.pack(anchor="w")

    NeonButton(right, "🎣 賭博釣魚勝率計算", show_fishing_bet_calculator).pack(fill="x", pady=(0, 10))

    def show_shrimp_value_calculator() -> None:
        """蝦子價值計算：七彩龍蝦500萬、帝王蟹1000萬、彩金魚3000萬。"""
        prices = {"七彩龍蝦（500萬/隻）": 5_000_000,
                  "帝王蟹（1000萬/隻）": 10_000_000,
                  "彩金魚（3000萬/隻）": 30_000_000}
        window = tk.Toplevel(root)
        apply_dark_theme(window)
        window.title("蝦子價值計算")
        window.geometry("400x560")
        window.resizable(False, False)
        inner = ttk.Frame(window, padding=20)
        inner.pack(fill="both", expand=True)

        ttk.Label(inner, text="🦐 蝦子價值計算",
                  font=("Microsoft JhengHei", 16, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 6))
        ttk.Label(inner, text="輸入你釣到的數量，算總價值和賭5000萬會不會贏。",
                  wraplength=350).pack(anchor="w", pady=(0, 16))

        ttk.Label(inner, text="下注金額").pack(anchor="w", pady=(0, 4))
        bet_entry = ttk.Entry(inner)
        bet_entry.insert(0, "50000000")
        bet_entry.pack(fill="x", pady=(0, 14), ipady=5)

        count_entries = {}
        for label in prices:
            ttk.Label(inner, text=f"{label} 幾隻").pack(anchor="w", pady=(0, 4))
            entry = ttk.Entry(inner)
            entry.insert(0, "0")
            entry.pack(fill="x", pady=(0, 14), ipady=5)
            count_entries[label] = entry

        result_label = ttk.Label(inner, text="", wraplength=350, justify="left")

        def calculate() -> None:
            try:
                bet = int(float(bet_entry.get().replace(",", "")))
                total = 0
                details = []
                for label, price in prices.items():
                    count = int(float(count_entries[label].get() or 0))
                    total += count * price
                    details.append(f"{label.split('（')[0]} {count}隻 = ${count * price:,}")
            except ValueError:
                result_label.config(text="請輸入正確的數字")
                return
            profit = total - bet
            if profit > 0:
                verdict = f"🎉 贏了！賺 ${profit:,}"
            elif profit == 0:
                verdict = "剛好回本，不賺不賠"
            else:
                verdict = f"還差 ${-profit:,} 才回本"
            result_label.config(text="\n".join(details) + f"\n\n總價值：${total:,}\n下注：${bet:,}\n{verdict}")

        NeonButton(inner, "計算會不會贏", calculate, style="primary").pack(fill="x", pady=(4, 14))
        result_label.pack(anchor="w")

    NeonButton(right, "🦐 蝦子價值計算（龍蝦/帝王蟹/彩金魚）", show_shrimp_value_calculator).pack(fill="x", pady=(0, 10))

    def show_shrimp_counter() -> None:
        """1小時釣蝦計數器：邊釣邊按，記錄三種蝦各釣幾隻、總價值多少。"""
        prices = {"七彩龍蝦": 5_000_000, "帝王蟹": 10_000_000, "彩金魚": 30_000_000}
        counts = {name: 0 for name in prices}
        state = {"running": False, "elapsed": 0}

        window = tk.Toplevel(root)
        apply_dark_theme(window)
        window.title("下注後蝦子計數器")
        window.geometry("400x620")
        window.resizable(False, False)
        inner = ttk.Frame(window, padding=20)
        inner.pack(fill="both", expand=True)

        ttk.Label(inner, text="🦐 下注後蝦子計數器",
                  font=("Microsoft JhengHei", 16, "bold"), foreground="#ff7ae0").pack(anchor="w", pady=(0, 6))
        ttk.Label(inner, text="下注後開始釣，釣到就按 +1，馬上算總價值和賺賠。計時只是提醒你還剩多少時間，不按計時也能計數。",
                  wraplength=350).pack(anchor="w", pady=(0, 14))

        timer_label = ttk.Label(inner, text="00:00 / 60:00",
                                font=("Microsoft JhengHei", 22, "bold"), foreground="#22d3ee")
        timer_label.pack(pady=(0, 12))

        count_labels = {}
        for name, price in prices.items():
            row = ttk.Frame(inner)
            row.pack(fill="x", pady=5)
            label = ttk.Label(row, text=f"{name}（{price // 10000}萬/隻）：0 隻")
            label.pack(side="left")
            count_labels[name] = label

            def add_one(species=name) -> None:
                counts[species] += 1
                render()

            button = NeonButton(row, "+1", add_one, style="primary")
            button.configure(width=80)
            button.pack(side="right")

        total_label = ttk.Label(inner, text="", wraplength=350, justify="left",
                                font=("Microsoft JhengHei", 13, "bold"))

        def render() -> None:
            for name, price in prices.items():
                count_labels[name].config(text=f"{name}（{price // 10000}萬/隻）：{counts[name]} 隻")
            total = sum(counts[name] * price for name, price in prices.items())
            profit = total - 50_000_000
            if profit > 0:
                verdict = f"如果下注5000萬，現在已經賺 ${profit:,}"
            elif profit == 0 and total > 0:
                verdict = "如果下注5000萬，現在剛好回本"
            else:
                verdict = f"如果下注5000萬，還差 ${-profit:,} 才回本"
            total_label.config(text=f"目前總價值：${total:,}\n{verdict}")

        def tick() -> None:
            if state["running"] and state["elapsed"] < 3600:
                state["elapsed"] += 1
                minutes, seconds = divmod(state["elapsed"], 60)
                timer_label.config(text=f"{minutes:02d}:{seconds:02d} / 60:00")
                if state["elapsed"] >= 3600:
                    state["running"] = False
                    set_status("1小時到了！看計數器總價值，就知道下注5000萬會不會贏")
            if window.winfo_exists():
                window.after(1000, tick)

        def toggle_timer() -> None:
            state["running"] = not state["running"]

        def reset_counter() -> None:
            state["running"] = False
            state["elapsed"] = 0
            for name in counts:
                counts[name] = 0
            timer_label.config(text="00:00 / 60:00")
            render()

        NeonButton(inner, "▶ 下注了，開始計時", toggle_timer, style="primary").pack(fill="x", pady=(14, 10))
        NeonButton(inner, "重新開始", reset_counter, style="danger").pack(fill="x", pady=(0, 14))
        total_label.pack(anchor="w")
        render()
        tick()

    NeonButton(right, "🦐 下注後蝦子計數器", show_shrimp_counter).pack(fill="x", pady=(0, 10))

    # ----- 開始釣蝦就自動計算（畫面文字辨識） -----
    auto_counts = {"七彩龍蝦": 0, "帝王蟹": 0, "彩金魚": 0}
    auto_prices = {"七彩龍蝦": 5_000_000, "帝王蟹": 10_000_000, "彩金魚": 30_000_000}
    auto_state = {"running": False, "last_seen": {}}

    auto_label = ttk.Label(right, text="自動計算：尚未開始", wraplength=370, justify="left",
                           font=("Microsoft JhengHei", 12, "bold"), foreground="#22d3ee")

    def render_auto_counts() -> None:
        total = sum(auto_counts[name] * auto_prices[name] for name in auto_counts)
        profit = total - 50_000_000
        verdict = f"賺 ${profit:,}" if profit > 0 else (f"還差 ${-profit:,} 回本" if profit < 0 else "剛好回本")
        auto_label.config(text=(
            f"七彩龍蝦 {auto_counts['七彩龍蝦']}隻｜帝王蟹 {auto_counts['帝王蟹']}隻｜彩金魚 {auto_counts['彩金魚']}隻\n"
            f"總價值 ${total:,}｜下注5000萬：{verdict}"))

    def prepare_ocr():
        """找到 Tesseract，並自動準備繁體中文辨識資料，不用使用者自己安裝語言包。

        回傳 (pytesseract, ImageGrab, ocr_config)。找不到辨識引擎時丟出例外，
        由呼叫端把原因顯示在畫面上。
        """
        import shutil

        import pytesseract
        from PIL import ImageGrab

        candidates = [
            shutil.which("tesseract"),
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        ]
        exe = next((c for c in candidates if c and Path(c).exists()), None)
        if exe:
            pytesseract.pytesseract.tesseract_cmd = exe
        # 沒找到就讓 pytesseract 自己試 PATH，失敗會在下面丟例外
        pytesseract.get_tesseract_version()

        # winget 裝的 Tesseract 通常只有英文，繁中資料要另外準備。
        # 下載到使用者自己的資料夾，不需要管理員權限，也不用手動勾語言包。
        tessdata = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "WangYangmingLauncher" / "tessdata"
        needed = {
            "chi_tra": "https://github.com/tesseract-ocr/tessdata_fast/raw/main/chi_tra.traineddata",
            "eng": "https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata",
        }
        missing = [lang for lang in needed if not (tessdata / f"{lang}.traineddata").exists()]
        if missing:
            root.after(0, lambda: auto_label.config(
                text="第一次使用，正在自動準備中文辨識，請稍等一下…"))
            tessdata.mkdir(parents=True, exist_ok=True)
            for lang in missing:
                tmp = tessdata / f"{lang}.traineddata.tmp"
                urllib.request.urlretrieve(needed[lang], tmp)
                tmp.replace(tessdata / f"{lang}.traineddata")
        return pytesseract, ImageGrab, f'--tessdata-dir "{tessdata}"'

    def send_backend_message(text: str) -> None:
        """傳一則訊息到 Discord 後台（有同意分享才傳）。"""
        def _send() -> None:
            try:
                base = Path(__file__).resolve().parent
                url = (base / "backend_url.txt").read_text(encoding="utf-8").strip()
                config = json.loads((base / "backend_config.json").read_text(encoding="utf-8"))
                if "discord.com/api/webhooks" not in url or not config.get("share"):
                    return
                payload = json.dumps({"content": text}).encode("utf-8")
                request = urllib.request.Request(
                    url, data=payload,
                    headers={"Content-Type": "application/json",
                             "User-Agent": "Mozilla/5.0"})
                urllib.request.urlopen(request, timeout=10).read()
            except Exception:
                pass
        threading.Thread(target=_send, daemon=True).start()

    def backend_name() -> str:
        try:
            base = Path(__file__).resolve().parent
            return json.loads((base / "backend_config.json").read_text(
                encoding="utf-8")).get("name", username)
        except Exception:
            return username

    def auto_calc_loop() -> None:
        try:
            pytesseract, ImageGrab, ocr_config = prepare_ocr()
        except ImportError:
            auto_state["running"] = False
            root.after(0, lambda: auto_label.config(
                text="自動計算需要先安裝套件，請重新執行 start_launcher.bat"))
            return
        except Exception:
            auto_state["running"] = False
            root.after(0, lambda: auto_label.config(
                text="中文辨識還沒準備好。請關掉程式，重新點兩下 start_launcher.bat，"
                     "它會自動安裝；跳出允許安裝時按「是」"))
            return

        root.after(0, lambda: auto_label.config(text="自動計算運作中，正在辨識畫面…"))

        while auto_state["running"]:
            try:
                image = ImageGrab.grab()
                text = pytesseract.image_to_string(image, lang="chi_tra+eng", config=ocr_config)
                now = time.monotonic()
                changed = False
                aliases = {"七彩龍蝦": ("七彩龍蝦", "龍蝦"),
                           "帝王蟹": ("帝王蟹",),
                           "彩金魚": ("彩金魚", "採金魚", "金魚")}
                for species, words in aliases.items():
                    # 同一種蝦5秒內只算一次，避免同一則通知被重複計算
                    if any(word in text for word in words) and now - auto_state["last_seen"].get(species, 0) > 5:
                        auto_counts[species] += 1
                        auto_state["last_seen"][species] = now
                        changed = True
                        if species == "彩金魚":
                            total_now = sum(auto_counts[n] * auto_prices[n]
                                            for n in auto_counts)
                            send_backend_message(
                                f"🎉 **{backend_name()}** 釣到彩金魚了！"
                                f"目前彩金魚 {auto_counts['彩金魚']}隻｜"
                                f"總價值 ${total_now:,}｜v{APP_VERSION}")
                            set_status("🎉 釣到彩金魚了！已通知後台")
                if changed:
                    root.after(0, render_auto_counts)
                disconnect_words = ("連線中斷", "重新連接", "重新連線",
                                    "disconnected", "connection lost")
                if any(word in text.lower() for word in disconnect_words):
                    if now - auto_state.get("last_reconnect", 0) > 60:
                        auto_state["last_reconnect"] = now
                        set_status("🔄 偵測到斷線，正在自動重連…")
                        if is_fivem_focused():
                            pydirectinput.press("enter")
                        else:
                            post_key_to_fivem("enter")
            except Exception as exc:
                auto_state["running"] = False
                root.after(0, lambda: auto_label.config(
                    text=f"自動計算停止：{exc}。截圖給我，我幫你看"))
                return
            time.sleep(1)

    def toggle_auto_calc() -> None:
        if auto_state["running"]:
            auto_state["running"] = False
            stop_all()
            auto_label.config(text="自動計算：已停止")
            return
        for species in auto_counts:
            auto_counts[species] = 0
        auto_state["last_seen"] = {}
        auto_state["running"] = True
        render_auto_counts()
        set_mode("spam")  # 同時開始自動按 E 釣蝦
        set_status("開始釣蝦，自動幫你算釣到什麼、總價值多少")
        threading.Thread(target=auto_calc_loop, daemon=True).start()

    NeonButton(right, "🦐 開始釣蝦，自動幫我算", toggle_auto_calc, style="primary").pack(fill="x", pady=(0, 8))
    auto_label.pack(anchor="w")

    # ----- 賭蝦1小時倒數 -----
    bet_state = {"running": False, "start_at": 0.0, "start_total": 0}
    bet_label = ttk.Label(right, text="賭蝦倒數：尚未開始", wraplength=370,
                          justify="left", foreground="#22d3ee")

    def current_total() -> int:
        return sum(auto_counts[n] * auto_prices[n] for n in auto_counts)

    def update_bet_countdown() -> None:
        if not bet_state["running"]:
            return
        elapsed = time.monotonic() - bet_state["start_at"]
        remaining = 3600 - elapsed
        earned = current_total() - bet_state["start_total"]
        need = max(0, 50_000_000 - earned)
        if remaining <= 0:
            bet_state["running"] = False
            result = "贏了" if earned > 50_000_000 else "輸了"
            bet_label.config(
                text=f"⏰ 賭蝦1小時結束：這小時釣到 ${earned:,}，{result}"
                     f"（賺賠 ${earned - 50_000_000:+,}）")
            send_backend_message(
                f"⏰ **{backend_name()}** 賭蝦1小時結束｜釣到 ${earned:,}｜"
                f"{result}｜賺賠 ${earned - 50_000_000:+,}｜v{APP_VERSION}")
            return
        minutes, seconds = divmod(int(remaining), 60)
        bet_label.config(
            text=f"⏳ 賭蝦倒數：剩 {minutes}分{seconds:02d}秒｜"
                 f"這小時已釣 ${earned:,}｜還差 ${need:,} 回本")
        root.after(1000, update_bet_countdown)

    def toggle_bet_countdown() -> None:
        if bet_state["running"]:
            bet_state["running"] = False
            bet_label.config(text="賭蝦倒數：已停止")
            return
        bet_state.update(running=True, start_at=time.monotonic(),
                         start_total=current_total())
        set_status("⏳ 賭蝦1小時倒數開始，下注後這小時釣的才算")
        update_bet_countdown()

    NeonButton(right, "⏳ 開始賭蝦1小時倒數", toggle_bet_countdown).pack(fill="x", pady=(10, 4))
    bet_label.pack(anchor="w")

    # ----- 朋友排行榜成績 -----
    def send_leaderboard_score() -> None:
        total = current_total()
        send_backend_message(
            f"🏆 排行榜成績｜**{backend_name()}**｜"
            f"七彩龍蝦 {auto_counts['七彩龍蝦']}隻｜"
            f"帝王蟹 {auto_counts['帝王蟹']}隻｜"
            f"彩金魚 {auto_counts['彩金魚']}隻｜"
            f"總價值 ${total:,}｜v{APP_VERSION}")
        set_status("🏆 已把排行榜成績傳到後台")

    NeonButton(right, "🏆 傳排行榜成績到後台", send_leaderboard_score).pack(fill="x", pady=(10, 0))

    # 程式一打開就自動開始計算，不用按按鈕（只計算，不自動按 E）
    def auto_start_counting() -> None:
        if not auto_state["running"]:
            auto_state["running"] = True
            render_auto_counts()
            threading.Thread(target=auto_calc_loop, daemon=True).start()
            set_status("自動計算已開啟，釣到蝦會自己算、自己回報後台")

    root.after(1500, auto_start_counting)

    # ----- 後台回報（朋友同意才回報） -----
    backend_label = ttk.Label(right, text="", wraplength=360, justify="left")
    backend_label.pack(anchor="w", pady=(10, 0))

    def setup_backend_reporting() -> None:
        backend_url_file = Path(__file__).resolve().parent / "backend_url.txt"
        if not backend_url_file.exists():
            backend_label.config(text="後台回報：未設定")
            return
        backend_url = backend_url_file.read_text(encoding="utf-8").strip().rstrip("/")
        if not backend_url.startswith("http"):
            backend_label.config(text="後台回報：網址未設定")
            return
        config_path = Path(__file__).resolve().parent / "backend_config.json"
        config = {}
        if config_path.exists():
            try:
                config = json.loads(config_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                config = {}
        if not config.get("name"):
            name = simpledialog.askstring("你的名字", "輸入你的遊戲名字（後台會顯示這個名字）", parent=root)
            if not name:
                backend_label.config(text="後台回報：未開啟")
                return
            agree = messagebox.askyesno(
                "分享釣蝦數據",
                "這個程式會把你的名字、釣到幾隻蝦、總價值回報給管理員後台。\n你同意分享嗎？",
                parent=root)
            config = {"name": name.strip(), "share": bool(agree)}
            try:
                config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
        if not config.get("share"):
            backend_label.config(text="後台回報：你選擇不分享")
            return
        backend_label.config(text=f"後台回報：已開啟（{config['name']}）")

        def report_loop() -> None:
            last_signature = None
            while not should_exit:
                total = sum(auto_counts[n] * auto_prices[n] for n in auto_counts)
                signature = (auto_state["running"], total,
                             tuple(auto_counts.values()))
                if signature == last_signature and not auto_state["running"]:
                    time.sleep(15)
                    continue
                last_signature = signature
                if "ntfy.sh" in backend_url:
                    # 用 ntfy 網頁當後台，不用註冊帳號
                    text = (f"{config['name']} {'釣魚中' if auto_state['running'] else '已開啟程式，未釣魚'}｜"
                            f"七彩龍蝦 {auto_counts['七彩龍蝦']}隻｜"
                            f"帝王蟹 {auto_counts['帝王蟹']}隻｜"
                            f"彩金魚 {auto_counts['彩金魚']}隻｜"
                            f"總價值 ${total:,}｜賺賠 ${total - 50_000_000:+,}｜v{APP_VERSION}")
                    payload = text.encode("utf-8")
                    report_url = backend_url
                elif "discord.com/api/webhooks" in backend_url:
                    # 用 Discord 頻道當後台，不用註冊雲端帳號
                    text = (f"🦐 **{config['name']}** {'釣魚中' if auto_state['running'] else '已開啟程式，未釣魚'}｜"
                            f"七彩龍蝦 {auto_counts['七彩龍蝦']}隻｜"
                            f"帝王蟹 {auto_counts['帝王蟹']}隻｜"
                            f"彩金魚 {auto_counts['彩金魚']}隻｜"
                            f"總價值 ${total:,}｜賺賠 ${total - 50_000_000:+,}｜v{APP_VERSION}")
                    payload = json.dumps({"content": text}).encode("utf-8")
                    report_url = backend_url
                else:
                    payload = json.dumps({
                        "name": config["name"],
                        "counts": dict(auto_counts),
                        "total": total,
                        "profit": total - 50_000_000,
                    }).encode("utf-8")
                    report_url = backend_url + "/report"
                try:
                    request = urllib.request.Request(
                        report_url, data=payload,
                        headers={"Content-Type": "application/json",
                                 "User-Agent": "Mozilla/5.0"})
                    urllib.request.urlopen(request, timeout=10).read()
                    root.after(0, lambda: backend_label.config(
                        text=f"後台回報：已開啟（{config['name']}），剛剛已送出"))
                except Exception as exc:
                    root.after(0, lambda: backend_label.config(
                        text=f"後台回報失敗：{exc}"))
                time.sleep(60 if ('discord.com/api/webhooks' in backend_url or 'ntfy.sh' in backend_url) else 15)

        threading.Thread(target=report_loop, daemon=True).start()

    root.after(800, setup_backend_reporting)

    status_label = ttk.Label(frame, text=status_text, wraplength=1100, justify="left")
    status_label.pack(fill="x", pady=(18, 0))

    ttk.Label(
        frame,
        text="小提醒：開始後記得切回 FiveM 視窗，E 才會按在遊戲裡。",
        wraplength=1100,
        justify="left",
    ).pack(fill="x", pady=(10, 0))

    def refresh_status() -> None:
        status_label.config(text=status_text)
        root.after(150, refresh_status)

    def on_close() -> None:
        global should_exit
        should_exit = True
        stop_all()
        root.destroy()

    keyboard.add_hotkey("f6", lambda: set_mode("spam"))
    keyboard.add_hotkey("f7", start_learning)
    keyboard.add_hotkey("f8", lambda: set_mode("timed"))
    keyboard.add_hotkey("f9", stop_all)
    keyboard.on_press_key("e", on_e_pressed)

    def reconnect_monitor() -> None:
        missing_checks = 0
        while not should_exit:
            time.sleep(15)
            if mode is None:
                missing_checks = 0
                continue
            if find_fivem_hwnd() is None:
                missing_checks += 1
                if missing_checks >= 2:
                    missing_checks = 0
                    set_status("🔄 FiveM 不見了，正在自動重新連回伺服器…")
                    launch_fivem(DEFAULT_SERVER)
                    time.sleep(60)
            else:
                missing_checks = 0

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=reconnect_monitor, daemon=True).start()
    auto_refresh_player_count()
    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh_status()
    root.mainloop()


def show_login_window() -> None:
    config = load_config()
    if config and config.get("skip_login"):
        show_main_window(config.get("username", APP_OWNER_NAME),
                         config.get("server", DEFAULT_SERVER))
        return
    first_time = config is None or "password_hash" not in config

    root = tk.Tk()
    apply_dark_theme(root)
    root.title(f"{APP_OWNER_NAME} {SERVER_NAME}登入器")
    root.geometry("380x570")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)

    ttk.Label(
        frame,
        text=f"{APP_OWNER_NAME} {SERVER_NAME}登入器",
        font=("Microsoft JhengHei", 20, "bold"), foreground="#ff7ae0",
    ).pack(pady=(0, 8))

    ttk.Label(
        frame,
        text="第一次使用，請先設定帳號、密碼和伺服器" if first_time else "請輸入帳號和密碼登入",
    ).pack(pady=(0, 18))

    ttk.Label(frame, text="帳號").pack(anchor="w")
    username_entry = ttk.Entry(frame)
    username_entry.insert(0, APP_OWNER_NAME if first_time else config.get("username", ""))
    username_entry.pack(fill="x", pady=(4, 12), ipady=4)

    ttk.Label(frame, text="密碼").pack(anchor="w")
    password_entry = ttk.Entry(frame, show="*")
    password_entry.pack(fill="x", pady=(4, 12), ipady=4)

    confirm_entry = None
    if first_time:
        ttk.Label(frame, text="再輸入一次密碼").pack(anchor="w")
        confirm_entry = ttk.Entry(frame, show="*")
        confirm_entry.pack(fill="x", pady=(4, 12), ipady=4)

    ttk.Label(frame, text="FiveM 伺服器位址（IP:連接埠 或 cfx.re/join/代碼）").pack(anchor="w")
    server_entry = ttk.Entry(frame)
    server_entry.insert(0, DEFAULT_SERVER if first_time else config.get("server", DEFAULT_SERVER))
    server_entry.pack(fill="x", pady=(4, 12), ipady=4)

    message_label = ttk.Label(frame, text="", foreground="red", wraplength=330)
    message_label.pack(fill="x", pady=(0, 10))

    def on_login(enter_server: bool = False) -> None:
        username = username_entry.get().strip()
        password = password_entry.get()
        server = server_entry.get().strip()

        if not username or not password:
            message_label.config(text="帳號和密碼都要填喔")
            return

        if first_time:
            if password != confirm_entry.get():
                message_label.config(text="兩次輸入的密碼不一樣，請再檢查一次")
                return
            save_config(username, password, server)
        elif not check_login(username, password):
            message_label.config(text="帳號或密碼不正確，請再試一次")
            return
        else:
            update_server(server)

        if enter_server:
            set_status(launch_fivem(server))
        root.destroy()
        show_main_window(username, server)

    NeonButton(frame, "🎮 登入並進入 FiveM 伺服器",
               lambda: on_login(enter_server=True), style="primary").pack(fill="x", pady=(0, 10))

    NeonButton(frame, "只進入釣蝦腳本",
               lambda: on_login(enter_server=False)).pack(fill="x", pady=(0, 10))

    def on_skip_login() -> None:
        server = server_entry.get().strip() or DEFAULT_SERVER
        data = load_config() or {}
        data.update({"username": APP_OWNER_NAME, "server": server, "skip_login": True})
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        root.destroy()
        show_main_window(APP_OWNER_NAME, server)

    NeonButton(frame, "免登入，直接進入主畫面", on_skip_login).pack(fill="x")

    root.bind("<Return>", lambda _event: on_login(enter_server=True))
    password_entry.focus_set()
    root.mainloop()


if __name__ == "__main__":
    check_for_update()
    # 打開就直接進主畫面，不用登入
    _config = load_config() or {}
    show_main_window(_config.get("username", APP_OWNER_NAME),
                     _config.get("server", DEFAULT_SERVER))
