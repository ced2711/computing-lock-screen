"""
Computing Lock Screen (Windows / Linux)

Lock your screen while long jobs (vibe coding / training / builds) keep running
in the background. Optional camera, keyboard and mouse activity detection.

No required dependencies. Windows uses native low-level hooks for keyboard/mouse;
Linux (X11) grabs keyboard and pointer through Tk, like xscreensaver / i3lock do.
Camera detection is optional: pip install "opencv-python-headless<5"
"""

import base64
import ctypes
import datetime as dt
import hashlib
import importlib.util
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont, messagebox, ttk

IS_WIN = sys.platform == "win32"
IS_WAYLAND = not IS_WIN and (os.environ.get("XDG_SESSION_TYPE") == "wayland"
                             or bool(os.environ.get("WAYLAND_DISPLAY")))
HAS_CV2 = importlib.util.find_spec("cv2") is not None  # imported lazily, only when the camera is used

APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
CAPTURE_DIR = os.path.join(APP_DIR, "captures")
LOG_DIR = os.path.join(APP_DIR, "logs")
# Linux families are resolved to the first installed one in pick_fonts()
UI_FONT = "Segoe UI"
MONO_FONT = "Consolas"
DISPLAY_FONT = TEXT_FONT = "Segoe UI"  # lock screen; Segoe UI Variable when installed (Windows 11)
PWD_CHAR = "●" if IS_WIN else "•"
REMOTE_MUTEX = "Local\\ced2711.ComputingLock.Remote"

# ---------------------------------------------------------------- strings

STRINGS = {
    "en": {
        "title_default": "This computer is running a job",
        "subtitle": "Don't use the keyboard or mouse, and don't turn off or unplug this computer. "
                    "Interrupting it can lose hours of work.",
        "settings_title": "Computing Lock Screen — Settings",
        "sec_text": "Lock screen text", "title": "Title", "subtitle_lbl": "Subtitle",
        "note": "Note (optional)", "note_hint": "e.g. Back in ~2 hours", "language": "Language",
        "sec_pwd": "Unlock password", "pwd": "Password", "pwd2": "Confirm password",
        "pwd_reuse": "Leave blank to reuse last password",
        "sec_cam": "Camera detection", "cam_enable": "Enable camera detection",
        "cam_missing": 'Camera needs: pip install "opencv-python-headless<5"',
        "cam_missing_exe": "This build has no camera support; use ComputingLock-Camera.exe",
        "cam_index": "Camera index", "cam_index_hint": "0 = default camera",
        "cam_int": "Check interval (s)", "cam_int_hint": "Seconds between analyzed frames",
        "cam_sens": "Sensitivity (%)", "cam_sens_hint": "Alert when this % of the image changes; lower = more sensitive",
        "cam_face": "Also detect faces", "cam_snap": "Save snapshots to captures/ on detection",
        "sec_input": "Keyboard / Mouse", "kb": "Detect key presses", "ms": "Detect mouse movement / clicks",
        "block": "Block Win key, Alt+Tab, Alt+Esc, Alt+F4",
        "block_linux": "Block system shortcuts (grabs keyboard and mouse)",
        "cam_missing_bin": "This build has no camera support; use ComputingLock-Camera",
        "wayland": "Wayland session: shortcuts cannot be blocked and input is only seen while the\n"
                   "lock window has focus. Log in with an X11 session for full protection.",
        "sec_remote": "Remote use", "remote": "Keep remote control working while locked",
        "remote_hint": "This screen shows the lock and ignores its own keyboard and mouse. Moonlight and other "
                       "remote apps see the normal desktop, with a small Locked label that has an Unlock button.",
        "owner_remote": "Owner: type the password, then press Enter",
        "badge": "Screen locked", "badge_unlock": "Unlock",
        "remote_fail": "Windows could not hide the lock screen from remote capture, so remote mode was not started.",
        "remote_twice": "The lock screen is already running.",
        "remote_on": "Remote mode: local keyboard and mouse are off", "remote_unlock": "Unlocked from the remote side",
        "sec_other": "Other", "awake": "Prevent system sleep (recommended, keeps jobs running)",
        "display": "Keep display on", "beep": "Beep when activity is detected",
        "quit": "Quit", "lock": "Lock now",
        "app_sub": "Locks the screen while your jobs keep running.",
        "edit_text": "Edit title and message", "pwd_saved": "Using your saved password",
        "pwd_change": "Change", "pwd_keep": "Keep the saved password", "sec_detect": "Detection",
        "more": "More options", "enter_hint": "Enter = lock now",
        "pwd_short": "Password must be at least 4 characters", "pwd_mismatch": "Passwords do not match",
        "cam_nan": "Camera settings must be numbers", "settings": "Settings",
        "face_na": "Face detection unavailable (needs OpenCV 4.x); motion detection only",
        "cam_fail": "Could not open camera; camera detection disabled", "cam_started": "Camera started",
        "changed": "{:.1f}% of image changed", "faces": "{} face(s) detected", "camera": "Camera: ",
        "key": "Keyboard: key press detected", "key_blocked": " (system shortcut blocked)",
        "mouse": "Mouse: ", "moved": "moved", "clicked": "clicked", "scrolled": "scrolled",
        "started": "Lock screen started",
        "mon_cam": "Activity on this computer is monitored and recorded, including camera images.",
        "mon_input": "Keyboard and mouse activity on this computer is monitored and recorded.",
        "recorded": "Activity recorded at {}.", "owner": "Owner sign-in",
        "running_for": "Running for {}", "lt_min": "less than a minute", "min": "{} min", "h_min": "{} h {} min",
        "weekdays": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
        "months": "January February March April May June July August September October November December",
        "day_fmt": "{}, {} {}",
        "keep_hours": "Auto-delete after (h)", "keep_hint": "Hours after the session ends; 0 = keep forever",
        "snap_count": "{} snapshot(s) in captures/", "delete_all": "Delete all",
        "delete_confirm": "Permanently delete all {} snapshot(s)?",
        "sum_snaps": "{} snapshot(s) taken.", "sum_expire": "They will be deleted automatically in {:g} h.",
        "sum_keep": "They are kept until you delete them.",
        "wrong_n": "Wrong password (attempt {})", "wrong": "Wrong password", "unlocked": "Unlocked",
        "sum_title": "Lock session log", "sum_dur": "Locked for {}",
        "sum_counts": "Keyboard: {}    Mouse: {}    Camera alerts: {}    Wrong passwords: {}",
        "open_snaps": "Open snapshots folder", "open_log": "Open log", "close": "Close",
    },
    "zh": {
        "title_default": "这台电脑正在运行任务",
        "subtitle": "请勿使用键盘或鼠标，也不要关机或拔掉电源。中断会导致数小时的工作丢失。",
        "settings_title": "Computing Lock Screen — 设置",
        "sec_text": "锁屏显示", "title": "主标题", "subtitle_lbl": "副标题",
        "note": "备注（可选）", "note_hint": "例如：预计 2 小时后结束", "language": "语言",
        "sec_pwd": "解锁密码", "pwd": "密码", "pwd2": "确认密码", "pwd_reuse": "留空=使用上次密码",
        "sec_cam": "摄像头检测", "cam_enable": "启用摄像头检测",
        "cam_missing": '摄像头功能需要：pip install "opencv-python-headless<5"',
        "cam_missing_exe": "此版本不含摄像头功能，请使用 ComputingLock-Camera.exe",
        "cam_index": "摄像头编号", "cam_index_hint": "0 = 默认摄像头",
        "cam_int": "检测频率（秒）", "cam_int_hint": "每隔多少秒拍一帧分析",
        "cam_sens": "灵敏度阈值（%）", "cam_sens_hint": "画面变化超过此比例报警，越小越敏感",
        "cam_face": "同时检测人脸", "cam_snap": "检测到时保存快照到 captures/",
        "sec_input": "键盘 / 鼠标", "kb": "检测键盘按键", "ms": "检测鼠标移动 / 点击",
        "block": "拦截 Win 键、Alt+Tab、Alt+Esc、Alt+F4",
        "block_linux": "拦截系统快捷键（独占键盘和鼠标）",
        "cam_missing_bin": "此版本不含摄像头功能，请使用 ComputingLock-Camera",
        "wayland": "当前是 Wayland 会话：无法拦截系统快捷键，且只有锁屏窗口获得焦点时才能检测键鼠。\n"
                   "需要完整保护请用 X11 会话登录。",
        "sec_remote": "远程使用", "remote": "锁屏时仍可远程操作",
        "remote_hint": "本机只显示锁屏，键盘和鼠标无效；Moonlight 等远程软件看到的是正常桌面。"
                       "上方会有一个“已锁屏”小标签，点上面的“解锁”就能解除。",
        "owner_remote": "所有者：直接输入密码，按 Enter 解锁",
        "badge": "本机已锁屏", "badge_unlock": "解锁",
        "remote_fail": "Windows 无法对远程画面隐藏锁屏，所以没有启动远程模式。",
        "remote_twice": "锁屏已经在运行。",
        "remote_on": "远程模式：本机键盘和鼠标已停用", "remote_unlock": "已从远程解锁",
        "sec_other": "其他", "awake": "阻止系统睡眠（推荐，保证任务不中断）",
        "display": "保持屏幕常亮", "beep": "检测到活动时发出提示音",
        "quit": "退出", "lock": "立即锁屏",
        "app_sub": "锁住屏幕，后台任务继续运行。",
        "edit_text": "修改标题和说明", "pwd_saved": "使用上次保存的密码",
        "pwd_change": "修改", "pwd_keep": "继续用上次的密码", "sec_detect": "检测",
        "more": "更多选项", "enter_hint": "按 Enter 立即锁屏",
        "pwd_short": "密码至少 4 位", "pwd_mismatch": "两次输入的密码不一致",
        "cam_nan": "摄像头参数必须是数字", "settings": "设置",
        "face_na": "人脸检测不可用（需要 OpenCV 4.x），仅做画面变化检测",
        "cam_fail": "无法打开摄像头，摄像头检测已停用", "cam_started": "摄像头已启动",
        "changed": "画面变化 {:.1f}%", "faces": "检测到 {} 张人脸", "camera": "摄像头：",
        "key": "键盘：检测到按键", "key_blocked": "（已拦截系统快捷键）",
        "mouse": "鼠标：", "moved": "移动", "clicked": "点击", "scrolled": "滚轮",
        "started": "锁屏已启动",
        "mon_cam": "本机的活动正在被监控和记录，包括摄像头画面。",
        "mon_input": "本机的键盘和鼠标活动正在被监控和记录。",
        "recorded": "已记录 {} 的活动。", "owner": "所有者解锁",
        "running_for": "已运行 {}", "lt_min": "不到 1 分钟", "min": "{} 分钟", "h_min": "{} 小时 {} 分钟",
        "weekdays": "星期一 星期二 星期三 星期四 星期五 星期六 星期日",
        "months": "1 2 3 4 5 6 7 8 9 10 11 12",
        "day_fmt": "{2}月{1}日 {0}",
        "keep_hours": "自动删除（小时）", "keep_hint": "锁屏结束后多少小时删除；0 = 永久保留",
        "snap_count": "captures/ 中有 {} 张快照", "delete_all": "全部删除",
        "delete_confirm": "确定永久删除全部 {} 张快照吗？",
        "sum_snaps": "本次拍下 {} 张快照。", "sum_expire": "将在 {:g} 小时后自动删除。",
        "sum_keep": "会一直保留，直到你手动删除。",
        "wrong_n": "密码错误（第 {} 次）", "wrong": "密码错误", "unlocked": "已解锁",
        "sum_title": "锁屏期间记录", "sum_dur": "锁屏时长 {}",
        "sum_counts": "键盘活动 {} 次    鼠标活动 {} 次    摄像头报警 {} 次    密码错误 {} 次",
        "open_snaps": "打开快照文件夹", "open_log": "打开日志", "close": "关闭",
    },
}
LANG_NAMES = {"en": "English", "zh": "中文"}
_lang = "en"


# Tk on Linux renders through Xft, which crashes (X BadLength) on color-emoji fonts before libXft 2.3.5
_EMOJI = re.compile("[\U0001F300-\U0001FAFF⌨⚠]️? ?")


def T(key, *args):
    s = STRINGS[_lang][key]
    if not IS_WIN:
        s = _EMOJI.sub("", s)
    return s.format(*args) if args else s


DEFAULT_CONFIG = {
    "language": "en",
    "title": STRINGS["en"]["title_default"],
    "subtitle": STRINGS["en"]["subtitle"],
    "note": "",
    "camera_enabled": False,
    "camera_index": 0,
    "camera_interval": 5.0,       # seconds
    "camera_sensitivity": 3.0,    # % of changed pixels that triggers an alert; lower = more sensitive
    "camera_face": True,
    "save_snapshots": True,
    "snapshot_retention_hours": 24,  # delete snapshots this long after the session ends; 0 = keep
    "keyboard_enabled": True,
    "mouse_enabled": True,
    "block_shortcuts": True,      # block Win key / Alt+Tab / Alt+Esc / Alt+F4
    "remote_mode": False,         # Windows: lock this screen only; remote-control software keeps working
    "keep_awake": True,
    "keep_display_on": True,
    "beep_on_alert": False,
    "pwd_salt": "",
    "pwd_hash": "",
}

OLD_SUBTITLES = ("DO NOT TOUCH  ·  Tasks in progress", "DO NOT TOUCH  ·  程序运行中，请勿触碰")

# ---------------------------------------------------------------- helpers

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    # 1.x defaults: move untouched ones to the new wording
    lang = cfg["language"] if cfg["language"] in STRINGS else "en"
    if cfg["title"] == "COMPUTING":
        cfg["title"] = STRINGS[lang]["title_default"]
    if cfg["subtitle"] in OLD_SUBTITLES:
        cfg["subtitle"] = STRINGS[lang]["subtitle"]
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def hash_password(pwd, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"),
                               bytes.fromhex(salt_hex), 200_000).hex()


def set_dpi_aware():
    if not IS_WIN:
        return  # X11 Tk scales from the X server's DPI on its own
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def pick_fonts(root):
    """Segoe UI / Consolas do not exist on Linux: use the first installed look-alike."""
    global UI_FONT, MONO_FONT, DISPLAY_FONT, TEXT_FONT
    have = set(tkfont.families(root))
    if IS_WIN:
        if "Segoe UI Variable Display" in have:
            DISPLAY_FONT, TEXT_FONT = "Segoe UI Variable Display", "Segoe UI Variable Text"
        return
    UI_FONT = next((f for f in ("Noto Sans", "Ubuntu", "Cantarell", "DejaVu Sans", "Liberation Sans")
                    if f in have), "TkDefaultFont")
    MONO_FONT = next((f for f in ("DejaVu Sans Mono", "Noto Sans Mono", "Ubuntu Mono", "Liberation Mono")
                      if f in have), "TkFixedFont")
    DISPLAY_FONT = TEXT_FONT = UI_FONT


def virtual_screen(win):
    """Return (x, y, w, h) covering all monitors."""
    if not IS_WIN:
        return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()  # one X screen spans them all
    try:
        u = ctypes.windll.user32
        return (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
                u.GetSystemMetrics(78), u.GetSystemMetrics(79))
    except Exception:
        return None


def primary_monitor(win):
    """Return (x, y, w, h) of the primary monitor, in screen coordinates."""
    if not IS_WIN:
        try:
            out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=3).stdout
            m = (re.search(r"^\S+ connected primary (\d+)x(\d+)\+(\d+)\+(\d+)", out, re.M)
                 or re.search(r"^\S+ connected (\d+)x(\d+)\+(\d+)\+(\d+)", out, re.M))
            if m:
                w, h, x, y = map(int, m.groups())
                return x, y, w, h
        except (OSError, subprocess.SubprocessError):
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


_inhibitor = None


def set_keep_awake(system, display):
    """Windows: thread execution state. Linux: a systemd-inhibit lock held for the session."""
    global _inhibitor
    if IS_WIN:
        try:
            flags = 0x80000000 | (0x1 if system else 0) | (0x2 if display else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass
        return
    if _inhibitor:
        try:
            os.killpg(_inhibitor.pid, 15)
        except OSError:
            pass
        _inhibitor = None
    what = ":".join(w for w, on in (("sleep", system), ("idle", display)) if on)
    exe = shutil.which("systemd-inhibit")
    if not (what and exe):
        return
    try:
        # the held command exits with us, so a crash never leaves the lock behind
        _inhibitor = subprocess.Popen(
            [exe, "--what=" + what, "--who=Computing Lock Screen", "--why=Long-running jobs",
             "--mode=block", "tail", f"--pid={os.getpid()}", "-f", "/dev/null"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
    except OSError:
        pass


def open_path(path):
    try:
        if IS_WIN:
            os.startfile(path)
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def list_snapshots():
    try:
        return [os.path.join(CAPTURE_DIR, n) for n in os.listdir(CAPTURE_DIR) if n.lower().endswith(".jpg")]
    except OSError:
        return []


def delete_snapshots(older_than_hours=None):
    """Delete snapshots (all, or those last stamped more than N hours ago). Returns the count."""
    cutoff = None if older_than_hours is None else time.time() - older_than_hours * 3600
    n = 0
    for p in list_snapshots():
        try:
            if cutoff is None or os.path.getmtime(p) < cutoff:
                os.remove(p)
                n += 1
        except OSError:
            pass
    return n


def cleanup_expired(cfg):
    hours = float(cfg.get("snapshot_retention_hours") or 0)
    return delete_snapshots(hours) if hours > 0 else 0


def cleanup_command(paths, deadline):
    """Command line for a small shell process that waits until `deadline` (Unix time) and then
    deletes `paths`. It waits on the wall clock in steps of at most a minute, so a PC that
    sleeps through the deadline still cleans up right after it wakes."""
    deadline = int(deadline + 0.999)
    if IS_WIN:
        quoted = ",".join("'" + p.replace("'", "''") + "'" for p in paths)
        script = (f"$d={deadline}\n"
                  "while(($r=$d-[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) -gt 0)"
                  "{Start-Sleep -Seconds ([Math]::Min($r,60))}\n"
                  f"foreach($p in @({quoted})){{Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue}}")
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           r"System32\WindowsPowerShell\v1.0\powershell.exe")
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return [exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded]
    script = ('d=$1; shift; while r=$((d - $(date +%s))); [ "$r" -gt 0 ]; do '
              '[ "$r" -gt 60 ] && r=60; sleep "$r"; done; rm -f -- "$@"')
    return ["/bin/sh", "-c", script, "lockscreen-cleanup", str(deadline)] + list(paths)


def schedule_cleanup(cfg, snaps):
    """Delete this session's snapshots once they expire, even if the app is closed by then.
    (If the PC restarts first, the next app launch cleans up by file age.)

    This used to re-launch the app itself with --cleanup-at. A PyInstaller onefile exe
    started that way shares the parent's temporary _MEI folder, so closing the app showed
    "Failed to remove temporary directory" and leaked the folder; a plain shell process
    avoids the exe altogether."""
    hours = float(cfg.get("snapshot_retention_hours") or 0)
    snaps = [p for p in snaps if os.path.exists(p)]
    if not snaps or hours <= 0:
        return None
    if IS_WIN:
        detach = dict(creationflags=0x08000000 | 0x00000200)  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    else:
        detach = dict(start_new_session=True)
    try:
        return subprocess.Popen(cleanup_command(snaps, time.time() + hours * 3600),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True, cwd=CAPTURE_DIR,
                                env=_clean_env(), **detach)
    except Exception:
        return None


def _clean_env():
    """Environment without PyInstaller's bootloader variables, so no child mistakes itself
    for part of this onefile app."""
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("_PYI_") or k.startswith("_MEI") or k == "LD_LIBRARY_PATH")}
    if os.environ.get("LD_LIBRARY_PATH_ORIG"):  # set by the Linux bootloader
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
    return env


def fmt_duration(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


# ---------------------------------------------------------------- monitors

class CameraMonitor(threading.Thread):
    """Grab a frame every `interval` seconds and compare it with the previous one (motion / faces)."""

    def __init__(self, cfg, events):
        super().__init__(daemon=True)
        import cv2
        self.cv2 = cv2
        self.cfg, self.events = cfg, events
        self.stop_flag = threading.Event()
        self.prev = None
        self.baseline_left = 2
        self.saved = []  # snapshot paths written this session
        self.face_cascade = None
        if cfg["camera_face"]:
            try:
                path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
                self.face_cascade = cv2.CascadeClassifier(path)
                if self.face_cascade.empty():
                    self.face_cascade = None
            except Exception:
                self.face_cascade = None
            if self.face_cascade is None:
                events.put(("info", T("face_na")))

    def run(self):
        cv2 = self.cv2
        cap = cv2.VideoCapture(int(self.cfg["camera_index"]), cv2.CAP_DSHOW if IS_WIN else cv2.CAP_ANY)
        if not cap.isOpened():
            self.events.put(("error", T("cam_fail")))
            return
        self.events.put(("info", T("cam_started")))
        try:
            t0 = time.time()
            while time.time() - t0 < 2.0:  # warm up so auto-exposure settles
                cap.read()
            while not self.stop_flag.is_set():
                for _ in range(4):  # drop stale buffered frames
                    cap.grab()
                ok, frame = cap.read()
                if ok:
                    self.analyze(frame)
                self.stop_flag.wait(max(0.5, float(self.cfg["camera_interval"])))
        finally:
            cap.release()

    def analyze(self, frame):
        cv2 = self.cv2
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.GaussianBlur(cv2.resize(gray, (320, 240)), (21, 21), 0)
        reasons = []

        if self.baseline_left > 0:  # first frames only build the baseline, no alerts
            self.baseline_left -= 1
            self.prev = small
            return

        if self.prev is not None:
            diff = cv2.absdiff(self.prev, small)
            _, th = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
            changed = cv2.countNonZero(th) / th.size * 100
            if changed >= float(self.cfg["camera_sensitivity"]):
                reasons.append(T("changed", changed))
        self.prev = small

        if self.face_cascade is not None:
            faces = self.face_cascade.detectMultiScale(
                cv2.resize(gray, (640, 480)), 1.1, 5, minSize=(60, 60))
            if len(faces):
                reasons.append(T("faces", len(faces)))

        if reasons:
            self.events.put(("camera", T("camera") + ", ".join(reasons)))
            if self.cfg["save_snapshots"]:
                self.save(frame, "camera")

    def save(self, frame, tag):
        try:
            os.makedirs(CAPTURE_DIR, exist_ok=True)
            path = os.path.join(CAPTURE_DIR, f"{dt.datetime.now():%Y%m%d_%H%M%S}_{tag}.jpg")
            if self.cv2.imwrite(path, frame):
                self.saved.append(path)
        except Exception:
            pass

    def stop(self):
        self.stop_flag.set()


class InputReporter:
    """Counts keyboard / mouse activity and reports it at most once per 3 seconds."""

    def __init__(self, cfg, events):
        self.cfg, self.events = cfg, events
        self.last_kb = self.last_mouse = 0.0
        self.kb_count = self.mouse_count = 0

    def _on_key(self, blocked=False):
        if not self.cfg["keyboard_enabled"]:
            return
        self.kb_count += 1
        now = time.time()
        if now - self.last_kb > 3:  # throttle: at most one report per 3 seconds
            self.last_kb = now
            self.events.put(("keyboard", T("key") + (T("key_blocked") if blocked else "")))

    def _mouse_event(self, key):
        self.mouse_count += 1
        now = time.time()
        if now - self.last_mouse > 3:
            self.last_mouse = now
            self.events.put(("mouse", T("mouse") + T(key)))


if IS_WIN:
    import ctypes.wintypes as wt

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
    _user32.SetWindowsHookExW.restype = wt.HHOOK
    _user32.CallNextHookEx.argtypes = (wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    _user32.CallNextHookEx.restype = LRESULT
    _user32.UnhookWindowsHookEx.argtypes = (wt.HHOOK,)
    _user32.PostThreadMessageW.argtypes = (wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
    _user32.GetAncestor.argtypes = (wt.HWND, wt.UINT)
    _user32.GetAncestor.restype = wt.HWND
    _user32.GetWindowLongPtrW.argtypes = (wt.HWND, ctypes.c_int)
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = (wt.HWND, ctypes.c_int, ctypes.c_ssize_t)
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetLayeredWindowAttributes.argtypes = (wt.HWND, wt.DWORD, ctypes.c_ubyte, wt.DWORD)
    _user32.SetWindowDisplayAffinity.argtypes = (wt.HWND, wt.DWORD)
    _user32.SetWindowPos.argtypes = (wt.HWND, wt.HWND) + (ctypes.c_int,) * 4 + (wt.UINT,)
    _user32.GetForegroundWindow.restype = wt.HWND
    _user32.SetForegroundWindow.argtypes = (wt.HWND,)
    _user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.ToUnicodeEx.argtypes = (wt.UINT, wt.UINT, ctypes.c_char_p, wt.LPWSTR, ctypes.c_int, wt.UINT, wt.HKL)
    _user32.GetKeyboardLayout.argtypes = (wt.DWORD,)
    _user32.GetKeyboardLayout.restype = wt.HKL

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]
    ctypes.windll.kernel32.GetModuleHandleW.restype = wt.HMODULE
    ctypes.windll.kernel32.CreateMutexW.restype = wt.HANDLE


class InputMonitor(InputReporter, threading.Thread):
    """Windows: native low-level keyboard / mouse hooks; can block system shortcuts."""

    WH_KEYBOARD_LL, WH_MOUSE_LL, WM_QUIT = 13, 14, 0x0012
    WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
    WM_MOUSEMOVE, WM_MOUSEWHEEL = 0x0200, 0x020A
    CLICKS = (0x0201, 0x0204, 0x0207)  # left / right / middle button down
    VK_LWIN, VK_RWIN, VK_TAB, VK_ESC, VK_F4 = 0x5B, 0x5C, 0x09, 0x1B, 0x73
    LLKHF_ALTDOWN = 0x20

    def __init__(self, cfg, events):
        InputReporter.__init__(self, cfg, events)
        threading.Thread.__init__(self, daemon=True)
        self.tid = None
        # keep references so the callbacks are not garbage-collected
        self._kb_proc = HOOKPROC(self._kb_hook)
        self._ms_proc = HOOKPROC(self._ms_hook)

    def run(self):
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        hmod = ctypes.windll.kernel32.GetModuleHandleW(None)
        hooks = []
        if self.cfg["keyboard_enabled"] or self.cfg["block_shortcuts"]:
            hooks.append(_user32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._kb_proc, hmod, 0))
        if self.cfg["mouse_enabled"]:
            hooks.append(_user32.SetWindowsHookExW(self.WH_MOUSE_LL, self._ms_proc, hmod, 0))
        msg = wt.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for h in hooks:
            if h:
                _user32.UnhookWindowsHookEx(h)

    def stop(self):
        if self.tid:
            _user32.PostThreadMessageW(self.tid, self.WM_QUIT, 0, 0)

    # --- keyboard
    def _kb_hook(self, code, wparam, lparam):
        if code == 0:
            data = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk, alt = data.vkCode, bool(data.flags & self.LLKHF_ALTDOWN)
            down = wparam in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN)
            blocked = self.cfg["block_shortcuts"] and (
                vk in (self.VK_LWIN, self.VK_RWIN)
                or (alt and vk in (self.VK_TAB, self.VK_ESC, self.VK_F4)))
            if down:
                self._on_key(blocked)
            if blocked:
                return 1  # swallow the key
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    # --- mouse
    def _ms_hook(self, code, wparam, lparam):
        if code == 0:
            if wparam == self.WM_MOUSEMOVE:
                self._mouse_event("moved")
            elif wparam in self.CLICKS:
                self._mouse_event("clicked")
            elif wparam == self.WM_MOUSEWHEEL:
                self._mouse_event("scrolled")
        return _user32.CallNextHookEx(None, code, wparam, lparam)


class RemoteInputMonitor(InputMonitor):
    """Remote mode: swallow this PC's own keyboard and mouse, let injected input through.

    Remote-control software (Sunshine, RustDesk, ...) types and clicks with SendInput, and Windows
    marks that input as injected. Local keys are read here to fill in the password box, because the
    lock window never takes the focus away from the app the remote user is working in."""

    LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
    VK_BACK, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU, VK_CAPITAL, VK_F12 = 0x08, 0x0D, 0x10, 0x11, 0x12, 0x14, 0x7B
    SHIFTS = (0x10, 0xA0, 0xA1)
    REHOOK_MS, WM_TIMER = 5000, 0x0113
    BUTTON_UPS = {0x0202: 0x01, 0x0205: 0x02, 0x0208: 0x04}  # WM_xBUTTONUP -> VK of that button

    def __init__(self, cfg, events):
        super().__init__(cfg, events)
        self.report_mouse = cfg["mouse_enabled"]
        self.rehooked = 0
        self.shift = False
        self.caps = bool(_user32.GetKeyState(self.VK_CAPITAL) & 1)
        # keys and buttons already down when the lock starts: their release must still reach Windows,
        # or it would think they are held for the whole session
        self.held = {vk for vk in range(1, 255) if _user32.GetAsyncKeyState(vk) & 0x8000}

    def _install(self):
        hmod = ctypes.windll.kernel32.GetModuleHandleW(None)
        return [_user32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._kb_proc, hmod, 0),
                _user32.SetWindowsHookExW(self.WH_MOUSE_LL, self._ms_proc, hmod, 0)]

    def run(self):
        # Windows silently drops a low-level hook that once answered too slowly. That would unblock this PC and
        # also stop the password from being typed, so the hooks are replaced every few seconds.
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        hooks = self._install()
        _user32.SetTimer(None, 0, self.REHOOK_MS, None)
        msg = wt.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == self.WM_TIMER:
                old, hooks = hooks, self._install()
                self.rehooked += 1
                for h in old:
                    if h:
                        _user32.UnhookWindowsHookEx(h)
        for h in hooks:
            if h:
                _user32.UnhookWindowsHookEx(h)

    def _char(self, vk, scan):
        state = bytearray(256)
        state[self.VK_SHIFT] = 0x80 if self.shift else 0
        state[self.VK_CAPITAL] = 1 if self.caps else 0
        buf = ctypes.create_unicode_buffer(8)
        n = _user32.ToUnicodeEx(vk, scan, bytes(state), buf, 8, 4, _user32.GetKeyboardLayout(0))  # 4: no side effects
        return buf.value if n == 1 and buf.value.isprintable() else ""

    def _kb_hook(self, code, wparam, lparam):
        if code != 0:
            return _user32.CallNextHookEx(None, code, wparam, lparam)
        data = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk, down = data.vkCode, wparam in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN)
        if data.flags & self.LLKHF_INJECTED:
            if (down and vk == self.VK_F12 and _user32.GetAsyncKeyState(self.VK_CONTROL) & 0x8000
                    and _user32.GetAsyncKeyState(self.VK_MENU) & 0x8000):
                self.events.put(("remote_unlock", ""))
                return 1
            return _user32.CallNextHookEx(None, code, wparam, lparam)
        if vk in self.SHIFTS:
            self.shift = down
        if not down:
            if vk in self.held:
                self.held.discard(vk)
                return _user32.CallNextHookEx(None, code, wparam, lparam)
            return 1
        if vk == self.VK_CAPITAL:
            self.caps = not self.caps
        elif vk == self.VK_BACK:
            self.events.put(("pwd", "back"))
        elif vk == self.VK_ESC:
            self.events.put(("pwd", "clear"))
        elif vk == self.VK_RETURN:
            self.events.put(("pwd", "enter"))
        else:
            ch = self._char(vk, data.scanCode)
            if ch:
                self.events.put(("pwd", "+" + ch))
        self._on_key()
        return 1

    def _ms_hook(self, code, wparam, lparam):
        if code != 0 or ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents.flags & self.LLMHF_INJECTED:
            return _user32.CallNextHookEx(None, code, wparam, lparam)
        button = self.BUTTON_UPS.get(wparam)
        if button in self.held:
            self.held.discard(button)
            return _user32.CallNextHookEx(None, code, wparam, lparam)
        if self.report_mouse:
            if wparam == self.WM_MOUSEMOVE:
                self._mouse_event("moved")
            elif wparam in self.CLICKS:
                self._mouse_event("clicked")
            elif wparam == self.WM_MOUSEWHEEL:
                self._mouse_event("scrolled")
        return 1


class RemoteBadge:
    """The only sign of the lock on the remote side: a small label with an Unlock button.

    It is an ordinary window kept right below the lock window, so this PC's own screen never shows it.
    Drag the label to move it out of the way."""

    def __init__(self, root, lock_hwnd, on_unlock):
        self.lock_hwnd = lock_hwnd
        self.win = w = tk.Toplevel(root)
        w.overrideredirect(True)
        w.configure(bg=FIELD_LINE)
        s = max(0.8, w.winfo_screenheight() / 1600)
        px = lambda n: int(round(n * s))  # noqa: E731
        box = tk.Frame(w, bg=BG)
        box.pack(padx=1, pady=1)
        label = tk.Label(box, text="\U0001F512  " + T("badge"), bg=BG, fg=FG, font=(TEXT_FONT, -px(24)),
                         padx=px(16), pady=px(7), cursor="fleur")
        label.pack(side="left")
        self.button = tk.Label(box, text=T("badge_unlock"), bg=TRACK, fg=FG, font=(TEXT_FONT, -px(24), "bold"),
                               padx=px(18), pady=px(7), cursor="hand2")
        self.button.pack(side="left", fill="y")
        self.button.bind("<Enter>", lambda e: self.button.configure(bg=FIELD_LINE))
        self.button.bind("<Leave>", lambda e: self.button.configure(bg=TRACK))
        self.button.bind("<ButtonRelease-1>", lambda e: on_unlock())
        label.bind("<Button-1>", self._grab)
        label.bind("<B1-Motion>", self._drag)
        w.update_idletasks()
        w.geometry(f"+{(w.winfo_screenwidth() - w.winfo_reqwidth()) // 2}+0")
        w.update()
        self.hwnd = _user32.GetAncestor(w.winfo_id(), 2)  # GA_ROOT
        style = _user32.GetWindowLongPtrW(self.hwnd, -20)
        _user32.SetWindowLongPtrW(self.hwnd, -20, style | 0x08000000 | 0x80)  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        self.keep_below_lock()

    def _grab(self, e):
        self.offset = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def _drag(self, e):
        self.win.geometry(f"+{e.x_root - self.offset[0]}+{e.y_root - self.offset[1]}")

    def keep_below_lock(self):
        _user32.SetWindowPos(self.hwnd, self.lock_hwnd, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # NOSIZE | NOMOVE | NOACTIVATE


def make_local_only(hwnd):
    """Show a window on this PC's screen only: screen capture skips it and clicks pass through it."""
    GWL_EXSTYLE, LWA_ALPHA, EXCLUDEFROMCAPTURE = -20, 0x2, 0x11
    style = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    # WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | 0x80000 | 0x20 | 0x08000000 | 0x80)
    _user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
    return bool(_user32.SetWindowDisplayAffinity(hwnd, EXCLUDEFROMCAPTURE))


class TkInputMonitor(InputReporter):
    """Linux: the lock window covers every monitor, so its own Tk events are the activity.
    With block_shortcuts it also holds a global keyboard + pointer grab (as xscreensaver and
    i3lock do), so the window manager never sees Super, Alt+Tab, Alt+F4, ... Wayland
    compositors do not honour X grabs, and Ctrl+Alt+F<n> is handled by the kernel."""

    SUPER_KEYS = {"Super_L", "Super_R", "Meta_L", "Meta_R", "Hyper_L", "Hyper_R"}
    ALT_KEYS = {"Tab", "ISO_Left_Tab", "Escape", "F4"}
    ALT_MASK = 0x8  # Mod1

    def __init__(self, cfg, events, win):
        super().__init__(cfg, events)
        self.win = win
        self.stopped = False

    def start(self):
        w = self.win  # bindings on a toplevel also fire for all of its child widgets
        w.bind("<KeyPress>", self._key, add="+")
        w.bind("<Motion>", lambda e: self._mouse("moved"), add="+")
        w.bind("<ButtonPress>", self._button, add="+")
        w.bind("<MouseWheel>", lambda e: self._mouse("scrolled"), add="+")  # Tk 8.7+ wheel
        if self.cfg["block_shortcuts"]:
            self._grab()

    def _grab(self):
        if self.stopped:
            return
        try:
            self.win.grab_set_global()
        except tk.TclError:  # not viewable yet, or another client holds a grab: retry
            self.win.after(250, self._grab)

    def stop(self):
        self.stopped = True
        try:
            self.win.grab_release()
        except tk.TclError:
            pass

    def _key(self, e):
        blocked = (self.cfg["block_shortcuts"] and not IS_WAYLAND
                   and (e.keysym in self.SUPER_KEYS
                        or (e.state & self.ALT_MASK and e.keysym in self.ALT_KEYS)))
        self._on_key(blocked)

    def _button(self, e):
        self._mouse("scrolled" if e.num in (4, 5, 6, 7) else "clicked")  # X11 wheel = buttons 4-7

    def _mouse(self, key):
        if self.cfg["mouse_enabled"]:
            self._mouse_event(key)


# ---------------------------------------------------------------- settings window

# same family as the lock screen: navy header, white cards on a light page
PAGE, CARD, LINE, INK, MUTED, NAVY, NAVY_HOVER, NAVY_DIM, TOGGLE_ON, TOGGLE_OFF, DANGER = (
    "#f3f5f8", "#ffffff", "#e2e6eb", "#14202e", "#5f6b7a", "#0e2a47", "#1a3d63", "#a9bdd3",
    "#2563a8", "#c3cad3", "#b42318")


class Toggle(tk.Canvas):
    """A small on/off switch bound to a BooleanVar."""

    def __init__(self, parent, var, s, enabled=True):
        self.w, self.h = int(38 * s), int(22 * s)
        super().__init__(parent, width=self.w, height=self.h, bg=parent["bg"], highlightthickness=0,
                         cursor="hand2" if enabled else "")
        self.var, self.enabled = var, enabled
        self.bind("<Button-1>", self.flip)
        self._trace = var.trace_add("write", lambda *a: self.draw())
        self.bind("<Destroy>", lambda e: self._untrace())
        self.draw()

    def _untrace(self):
        try:
            self.var.trace_remove("write", self._trace)
        except tk.TclError:
            pass

    def flip(self, e=None):
        if self.enabled:
            self.var.set(not self.var.get())

    def draw(self):
        self.delete("all")
        on, w, h = bool(self.var.get()), self.w, self.h
        fill = (TOGGLE_ON if on else TOGGLE_OFF) if self.enabled else LINE
        self.create_oval(0, 0, h, h, fill=fill, width=0)
        self.create_oval(w - h, 0, w, h, fill=fill, width=0)
        self.create_rectangle(h / 2, 0, w - h / 2, h, fill=fill, width=0)
        p = max(2, h // 8)
        x = w - h + p if on else p
        self.create_oval(x, p, x + h - 2 * p, h - p, fill="#ffffff", width=0)


class SettingsWindow:
    def __init__(self, root, cfg, on_start):
        self.root, self.cfg, self.on_start = root, cfg, on_start
        self.change_pwd = not cfg["pwd_hash"]
        self.show_text = False
        self.show_more = False
        root.resizable(False, False)
        root.configure(bg=PAGE)
        try:
            ttk.Style().theme_use("vista" if IS_WIN else "clam")
        except tk.TclError:
            pass
        self.s = root.winfo_fpixels("1i") / 96  # Tk pixels per 96-dpi pixel
        self.build()
        root.update_idletasks()
        root.geometry(f"+{(root.winfo_screenwidth() - root.winfo_reqwidth()) // 2}"
                      f"+{max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 2 - self.px(40))}")

    # --- small building blocks
    def font(self, size, weight="normal"):
        return (TEXT_FONT, size, weight)

    def label(self, parent, text, size=10, fg=INK, weight="normal", **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=fg, font=self.font(size, weight),
                        anchor="w", justify="left", **kw)

    def link(self, parent, text, command, fg=TOGGLE_ON):
        lbl = self.label(parent, text, fg=fg, cursor="hand2")
        lbl.bind("<Button-1>", lambda e: command())
        return lbl

    def card(self, title=None):
        outer = tk.Frame(self.body, bg=LINE)
        outer.pack(fill="x", pady=(0, self.px(12)))
        inner = tk.Frame(outer, bg=CARD, padx=self.px(18), pady=self.px(14))
        inner.pack(fill="both", padx=1, pady=1)
        if title:
            self.label(inner, title, 11, weight="bold").pack(fill="x", pady=(0, self.px(8)))
        return inner

    def px(self, n):
        return int(n * self.s)

    def entry(self, parent, var, show=None, width=40):
        e = tk.Entry(parent, textvariable=var, show=show or "", width=width, font=self.font(11),
                     bg=CARD, fg=INK, insertbackground=INK, relief="flat", highlightthickness=1,
                     highlightbackground="#c9d0d8", highlightcolor=TOGGLE_ON)
        return e

    def field(self, parent, text, var, hint="", show=None):
        self.label(parent, text, 10, MUTED).pack(fill="x", pady=(self.px(6), self.px(3)))
        e = self.entry(parent, var, show)
        e.pack(fill="x", ipady=self.px(5))
        if hint:
            self.label(parent, hint, 9, MUTED).pack(fill="x", pady=(self.px(3), 0))
        return e

    def switch(self, parent, text, var, enabled=True, hint=""):
        row = tk.Frame(parent, bg=parent["bg"])
        row.pack(fill="x", pady=self.px(5))
        t = Toggle(row, var, self.s, enabled)
        t.pack(side="left", anchor="n", pady=(self.px(1), 0))
        col = tk.Frame(row, bg=row["bg"])
        col.pack(side="left", fill="x", expand=True, padx=(self.px(12), 0))
        lbl = self.label(col, text, 10, INK if enabled else MUTED)
        lbl.pack(fill="x")
        if enabled:
            lbl.configure(cursor="hand2")
            lbl.bind("<Button-1>", t.flip)
        if hint:
            self.label(col, hint, 9, DANGER if not enabled else MUTED,
                       wraplength=self.px(400)).pack(fill="x")
        return row

    def number(self, parent, text, hint, var, lo, hi, step):
        row = tk.Frame(parent, bg=parent["bg"])
        row.pack(fill="x", pady=self.px(5))
        col = tk.Frame(row, bg=row["bg"])
        col.pack(side="left", fill="x", expand=True)
        self.label(col, text, 10).pack(fill="x")
        self.label(col, hint, 9, MUTED, wraplength=self.px(330)).pack(fill="x")
        tk.Spinbox(row, from_=lo, to=hi, increment=step, textvariable=var, width=7, font=self.font(11),
                   relief="flat", bg=CARD, fg=INK, buttonbackground=PAGE, highlightthickness=1,
                   highlightbackground="#c9d0d8", highlightcolor=TOGGLE_ON,
                   justify="right").pack(side="right", anchor="n", ipady=self.px(3))

    def expander(self, parent, text, opened, on_toggle):
        lbl = self.link(parent, ("▾  " if opened else "▸  ") + text, on_toggle, fg=INK)
        lbl.configure(font=self.font(10, "bold"))
        lbl.pack(fill="x", pady=(self.px(4), 0))
        return lbl

    # --- the window
    def build(self):
        global _lang
        cfg, root = self.cfg, self.root
        _lang = cfg["language"] if cfg["language"] in STRINGS else "en"
        root.title(T("settings_title"))
        for child in root.winfo_children():
            child.destroy()

        self._make_vars()

        # header: name, one-line purpose, language
        head = tk.Frame(root, bg=NAVY, padx=self.px(22), pady=self.px(16))
        head.pack(fill="x")
        langs = tk.Frame(head, bg=NAVY)
        langs.pack(side="right", anchor="n")
        for code, name in LANG_NAMES.items():
            on = code == _lang
            l = tk.Label(langs, text=name, bg=NAVY, fg="#ffffff" if on else NAVY_DIM,
                         font=self.font(10, "bold" if on else "normal"), cursor="" if on else "hand2",
                         padx=self.px(6))
            l.pack(side="left")
            if not on:
                l.bind("<Button-1>", lambda e, c=code: self.switch_language(c))
        tk.Label(head, text="Computing Lock Screen", bg=NAVY, fg="#ffffff",
                 font=(DISPLAY_FONT, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(head, text=T("app_sub"), bg=NAVY, fg=NAVY_DIM, font=self.font(10),
                 anchor="w").pack(fill="x", pady=(self.px(2), 0))

        # footer
        foot = tk.Frame(root, bg=CARD, padx=self.px(20), pady=self.px(14))
        foot.pack(fill="x", side="bottom")
        tk.Frame(root, bg=LINE, height=1).pack(fill="x", side="bottom")
        lock = tk.Label(foot, text=T("lock"), bg=NAVY, fg="#ffffff", font=self.font(11, "bold"),
                        padx=self.px(22), pady=self.px(8), cursor="hand2")
        lock.pack(side="right")
        lock.bind("<Button-1>", lambda e: self.start())
        lock.bind("<Enter>", lambda e: lock.configure(bg=NAVY_HOVER))
        lock.bind("<Leave>", lambda e: lock.configure(bg=NAVY))
        quit_ = tk.Label(foot, text=T("quit"), bg=CARD, fg=MUTED, font=self.font(11),
                         padx=self.px(14), pady=self.px(8), cursor="hand2")
        quit_.pack(side="right", padx=(0, self.px(6)))
        quit_.bind("<Button-1>", lambda e: root.destroy())
        self.label(foot, T("enter_hint"), 9, MUTED).pack(side="left")
        root.bind("<Return>", lambda e: self.start())

        # the cards scroll when they do not fit the screen; header and footer stay put
        area = tk.Frame(root, bg=PAGE)
        area.pack(fill="both", expand=True)
        self.scroll = tk.Canvas(area, bg=PAGE, highlightthickness=0)
        self.scroll.pack(side="left", fill="both", expand=True)
        self.bar = ttk.Scrollbar(area, orient="vertical", command=self.scroll.yview)
        self.scroll.configure(yscrollcommand=self.bar.set)
        self.body = tk.Frame(self.scroll, bg=PAGE, padx=self.px(20), pady=self.px(16))
        self.scroll.create_window(0, 0, window=self.body, anchor="nw")
        root.bind_all("<MouseWheel>", lambda e: self._wheel(-1 if e.delta > 0 else 1))
        root.bind_all("<Button-4>", lambda e: self._wheel(-1))
        root.bind_all("<Button-5>", lambda e: self._wheel(1))
        tk.Frame(self.body, bg=PAGE, width=self.px(500), height=0).pack()  # fixes the width

        # 1. what passers-by read
        c = self.card(T("sec_text"))
        self.field(c, T("note"), self.v_note, T("note_hint"))
        self.expander(c, T("edit_text"), self.show_text, self._toggle_text)
        if self.show_text:
            self.field(c, T("title"), self.v_title)
            self.field(c, T("subtitle_lbl"), self.v_sub)

        # 2. password
        c = self.card(T("sec_pwd"))
        if self.change_pwd:
            first = self.field(c, T("pwd"), self.v_pwd, show=PWD_CHAR)
            self.field(c, T("pwd2"), self.v_pwd2, show=PWD_CHAR)
            if cfg["pwd_hash"]:
                self.link(c, T("pwd_keep"), self._keep_pwd).pack(fill="x", pady=(self.px(8), 0))
            first.focus_set()
        else:
            row = tk.Frame(c, bg=CARD)
            row.pack(fill="x")
            self.label(row, "✓  " + T("pwd_saved"), 10, INK).pack(side="left")
            self.link(row, T("pwd_change"), self._change_pwd).pack(side="right")

        # 3. detection
        c = self.card(T("sec_detect"))
        self.switch(c, T("kb"), self.v_kb)
        self.switch(c, T("ms"), self.v_ms)
        missing = ""
        if not HAS_CV2:
            missing = T(("cam_missing_exe" if IS_WIN else "cam_missing_bin")
                        if getattr(sys, "frozen", False) else "cam_missing")
        self.switch(c, T("cam_enable"), self.v_cam, HAS_CV2, missing)
        self.cam_box = tk.Frame(c, bg=CARD)
        self.cam_box.pack(fill="x")
        self._camera_options()
        if IS_WAYLAND:
            self.label(c, T("wayland"), 9, DANGER, wraplength=self.px(440)).pack(fill="x", pady=(self.px(6), 0))

        if IS_WIN:
            c = self.card(T("sec_remote"))
            self.switch(c, T("remote"), self.v_remote, hint=T("remote_hint"))

        # 4. everything else, folded away
        self.expander(self.body, T("more"), self.show_more, self._toggle_more)
        if self.show_more:
            c = self.card()
            self.switch(c, T("block" if IS_WIN else "block_linux"), self.v_block)
            self.switch(c, T("awake"), self.v_awake)
            self.switch(c, T("display"), self.v_disp)
            self.switch(c, T("beep"), self.v_beep)

        self._fit()
        self.scroll.yview_moveto(0)

    def _fit(self):
        """Size the scroll area to the cards, capped so the window fits on the screen."""
        root = self.root
        root.update_idletasks()
        w, h = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        chrome = root.winfo_reqheight() - self.scroll.winfo_reqheight()
        screen_h = root.winfo_screenheight()
        room = int(screen_h * 0.8) - chrome  # leaves space for the title bar and taskbar
        self.scroll.configure(width=w, height=min(h, room), scrollregion=(0, 0, w, h))
        if h > room:
            self.bar.pack(side="right", fill="y")
        else:
            self.bar.pack_forget()
            self.scroll.yview_moveto(0)
        # keep the whole window on screen when it grows
        root.update_idletasks()
        bottom = int(screen_h * 0.9)
        if root.winfo_y() + root.winfo_height() > bottom:
            root.geometry(f"+{root.winfo_x()}+{max(0, bottom - root.winfo_height())}")

    def _wheel(self, step):
        if self.bar.winfo_ismapped():
            self.scroll.yview_scroll(step * 3, "units")

    def _make_vars(self):
        """Fresh Tk variables from cfg (a rebuild keeps edits because collect() ran first)."""
        cfg = self.cfg
        old = getattr(self, "v_pwd", None)
        self.v_pwd = tk.StringVar(value=old.get() if old else "")
        self.v_pwd2 = tk.StringVar(value=self.v_pwd2.get() if old else "")
        self.v_title = tk.StringVar(value=cfg["title"])
        self.v_sub = tk.StringVar(value=cfg["subtitle"])
        self.v_note = tk.StringVar(value=cfg["note"])
        self.v_cam = tk.BooleanVar(value=cfg["camera_enabled"] and HAS_CV2)
        self.v_cam_idx = tk.IntVar(value=cfg["camera_index"])
        self.v_cam_int = tk.DoubleVar(value=cfg["camera_interval"])
        self.v_cam_sens = tk.DoubleVar(value=cfg["camera_sensitivity"])
        self.v_face = tk.BooleanVar(value=cfg["camera_face"])
        self.v_snap = tk.BooleanVar(value=cfg["save_snapshots"])
        keep = float(cfg["snapshot_retention_hours"] or 0)
        self.v_keep = tk.DoubleVar(value=int(keep) if keep.is_integer() else keep)
        self.v_kb = tk.BooleanVar(value=cfg["keyboard_enabled"])
        self.v_ms = tk.BooleanVar(value=cfg["mouse_enabled"])
        self.v_block = tk.BooleanVar(value=cfg["block_shortcuts"])
        self.v_remote = tk.BooleanVar(value=cfg["remote_mode"])
        self.v_awake = tk.BooleanVar(value=cfg["keep_awake"])
        self.v_disp = tk.BooleanVar(value=cfg["keep_display_on"])
        self.v_beep = tk.BooleanVar(value=cfg["beep_on_alert"])
        self.v_cam.trace_add("write", lambda *a: self._camera_options())

    def _camera_options(self):
        """Camera settings appear only while camera detection is on."""
        box = self.cam_box
        for child in box.winfo_children():
            child.destroy()
        if not self.v_cam.get():
            box.configure(height=1)
            if hasattr(self, "scroll"):
                self._fit()
            return
        inner = tk.Frame(box, bg=CARD, padx=self.px(14))
        inner.pack(fill="x", pady=(self.px(2), 0))
        tk.Frame(inner, bg=LINE, width=self.px(2)).place(x=-self.px(14), y=0, relheight=1)
        self.number(inner, T("cam_index"), T("cam_index_hint"), self.v_cam_idx, 0, 5, 1)
        self.number(inner, T("cam_int"), T("cam_int_hint"), self.v_cam_int, 0.5, 600, 0.5)
        self.number(inner, T("cam_sens"), T("cam_sens_hint"), self.v_cam_sens, 0.5, 50, 0.5)
        self.switch(inner, T("cam_face"), self.v_face)
        self.switch(inner, T("cam_snap"), self.v_snap)
        self.number(inner, T("keep_hours"), T("keep_hint"), self.v_keep, 0, 720, 1)
        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x", pady=(self.px(4), self.px(2)))
        self.snap_count = self.label(row, "", 9, MUTED)
        self.snap_count.pack(side="left")
        self.link(row, T("delete_all"), self.delete_all, fg=DANGER).pack(side="right")
        self.link(row, T("open_snaps"), self.open_snapshots).pack(side="right", padx=(0, self.px(14)))
        self.refresh_snap_count()
        if hasattr(self, "scroll"):
            self._fit()

    def _rebuild(self):
        if self.collect():
            self.build()

    def _toggle_text(self):
        self.show_text = not self.show_text
        self._rebuild()

    def _toggle_more(self):
        self.show_more = not self.show_more
        self._rebuild()

    def _change_pwd(self):
        self.change_pwd = True
        self._rebuild()

    def _keep_pwd(self):
        self.change_pwd = False
        self.v_pwd.set("")
        self.v_pwd2.set("")
        self._rebuild()

    def refresh_snap_count(self):
        self.snap_count.config(text=T("snap_count", len(list_snapshots())))

    def open_snapshots(self):
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        open_path(CAPTURE_DIR)

    def delete_all(self):
        n = len(list_snapshots())
        if n and messagebox.askyesno(T("delete_all"), T("delete_confirm", n)):
            delete_snapshots()
        self.refresh_snap_count()

    def collect(self):
        """Copy form values into cfg; returns False if they are invalid."""
        try:
            interval = float(self.v_cam_int.get())
            sens = float(self.v_cam_sens.get())
            idx = int(self.v_cam_idx.get())
            keep = max(0.0, float(self.v_keep.get()))
            keep = int(keep) if keep.is_integer() else keep
        except (tk.TclError, ValueError):
            messagebox.showwarning(T("settings"), T("cam_nan"))
            return False
        self.cfg.update(
            title=self.v_title.get().strip() or T("title_default"),
            subtitle=self.v_sub.get().strip(),
            note=self.v_note.get().strip(),
            camera_enabled=self.v_cam.get(), camera_index=idx,
            camera_interval=max(0.5, interval), camera_sensitivity=max(0.1, sens),
            camera_face=self.v_face.get(), save_snapshots=self.v_snap.get(),
            snapshot_retention_hours=keep,
            keyboard_enabled=self.v_kb.get(), mouse_enabled=self.v_ms.get(),
            block_shortcuts=self.v_block.get(), remote_mode=self.v_remote.get(), keep_awake=self.v_awake.get(),
            keep_display_on=self.v_disp.get(), beep_on_alert=self.v_beep.get(),
        )
        return True

    def switch_language(self, new):
        if new == self.cfg["language"] or not self.collect():
            return
        # swap the title and subtitle too if they are still the other language's defaults
        for key, default in (("title", "title_default"), ("subtitle", "subtitle")):
            if self.cfg[key] == STRINGS[self.cfg["language"]][default]:
                self.cfg[key] = STRINGS[new][default]
        self.cfg["language"] = new
        save_config(self.cfg)
        self.build()

    def start(self):
        p1, p2, cfg = self.v_pwd.get(), self.v_pwd2.get(), self.cfg
        if p1 or p2 or not cfg["pwd_hash"]:
            if len(p1) < 4:
                messagebox.showwarning(T("pwd"), T("pwd_short")); return
            if p1 != p2:
                messagebox.showwarning(T("pwd"), T("pwd_mismatch")); return
        if not self.collect():
            return
        if p1:
            cfg["pwd_salt"] = secrets.token_hex(16)
            cfg["pwd_hash"] = hash_password(p1, cfg["pwd_salt"])
        save_config(cfg)
        self.root.unbind("<Return>")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.unbind_all(seq)
        self.on_start()


# ---------------------------------------------------------------- lock screen

# a calm, system-style notice: navy screen, plain wording, nothing that reacts playfully to poking
BG, FG, DIM, TRACK, FIELD, FIELD_LINE, ALERT = (
    "#0e2a47", "#ffffff", "#a9bdd3", "#24476d", "#123354", "#3a5b80", "#ffb4a8")


def fmt_elapsed(sec):
    m = int(sec) // 60
    if m < 1:
        return T("lt_min")
    return T("h_min", m // 60, m % 60) if m >= 60 else T("min", m)


def fmt_day(d):
    return T("day_fmt", T("weekdays").split()[d.weekday()], d.day, T("months").split()[d.month - 1])


class LockScreen:
    def __init__(self, root, cfg, on_unlock):
        self.root, self.cfg, self.on_unlock = root, cfg, on_unlock
        self.events = queue.Queue()
        self.log = []
        self.counts = {"keyboard": 0, "mouse": 0, "camera": 0, "password": 0}
        self.start_time = time.time()
        self.fail_count = 0
        self.bar_pos = 0.0
        self.alert_until = 0.0
        self.msg_until = 0.0
        self.last_idle_reset = 0.0
        self.closed = False
        self.remote = IS_WIN and cfg["remote_mode"]
        front = None
        if self.remote:
            # from the remote side the lock is invisible, so it is easy to start it twice
            self.mutex = ctypes.windll.kernel32.CreateMutexW(None, False, REMOTE_MUTEX)
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                raise OSError(T("remote_twice"))
            front = _user32.GetForegroundWindow()

        self.win = tk.Toplevel(root)
        w = self.win
        w.configure(bg=BG, cursor="none")
        w.overrideredirect(True)
        self.vs = vs = virtual_screen(w)
        if vs:
            x, y, sw, sh = vs
            w.geometry(f"{sw}x{sh}+{x}+{y}")
        else:
            w.attributes("-fullscreen", True)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", lambda: None)
        w.bind("<Alt-F4>", lambda e: "break")
        w.bind("<Motion>", lambda e: w.configure(cursor="arrow"))

        self._build_ui()
        if self.remote:
            w.update()
            self.hwnd = _user32.GetAncestor(w.winfo_id(), 2)  # GA_ROOT
            if not make_local_only(self.hwnd):
                w.destroy()
                raise OSError(T("remote_fail"))
            self.badge = RemoteBadge(root, self.hwnd, self._remote_unlock)
            if front:
                _user32.SetForegroundWindow(front)
        self._add_log("info", T("started"))
        if self.remote:
            self._add_log("info", T("remote_on"))

        if cfg["keep_awake"] or cfg["keep_display_on"]:
            set_keep_awake(cfg["keep_awake"], cfg["keep_display_on"])

        if IS_WIN:
            self.inputs = (RemoteInputMonitor if self.remote else InputMonitor)(cfg, self.events)
        else:
            self.inputs = TkInputMonitor(cfg, self.events, w)
        self.inputs.start()
        self.camera = None
        if cfg["camera_enabled"] and HAS_CV2:
            self.camera = CameraMonitor(cfg, self.events)
            self.camera.start()

        self._tick()
        self._animate()
        self._poll_events()
        self._keep_on_top()

    # --- UI
    def _build_ui(self):
        w = self.win
        # lay out on the primary monitor; ox, oy = its origin relative to this window
        px, py, pw, ph = primary_monitor(w)
        vs = self.vs
        ox, oy = (px - vs[0], py - vs[1]) if vs else (0, 0)
        s = max(0.6, ph / 1000)  # designed at 1000 px tall

        def sz(n):
            return int(round(n * s))

        def font(family, size):
            return (family, -sz(size))

        sw = vs[2] if vs else w.winfo_screenwidth()
        sh = vs[3] if vs else w.winfo_screenheight()
        c = self.canvas = tk.Canvas(w, width=sw, height=sh, bg=BG, highlightthickness=0)
        c.place(x=0, y=0)

        x = ox + max(sz(64), int(pw * 0.125))
        text_w = min(pw - (x - ox) - sz(64), sz(1000))

        def below(item, gap):
            return c.bbox(item)[3] + sz(gap)

        # padlock: shackle over a body with a keyhole
        lw = max(2, sz(4))
        c.create_arc(x + sz(10), 0, x + sz(50), sz(40), start=0, extent=180,
                     style="arc", outline=FG, width=lw, tags="content")
        for sx in (x + sz(10), x + sz(50)):
            c.create_line(sx, sz(20), sx, sz(34), fill=FG, width=lw, tags="content")
        lock = c.create_rectangle(x, sz(34), x + sz(60), sz(76), outline=FG, width=lw, tags="content")
        c.create_oval(x + sz(25), sz(50), x + sz(35), sz(60), fill=FG, width=0, tags="content")

        title = c.create_text(x - sz(3), below(lock, 52), text=self.cfg["title"], fill=FG, anchor="nw",
                              width=pw - (x - ox) - sz(64), font=font(DISPLAY_FONT, 58), tags="content")
        last = title
        if self.cfg["subtitle"]:
            last = c.create_text(x, below(title, 30), text=self.cfg["subtitle"], fill=DIM, anchor="nw",
                                 width=text_w, font=font(TEXT_FONT, 24), tags="content")

        # indeterminate progress: the job runs, there is nothing here to click
        bar_y, bar_h = below(last, 56), max(2, sz(4))
        self.bar_x, self.bar_w, self.seg_w = x, min(sz(760), text_w), sz(180)
        c.create_rectangle(x, bar_y, x + self.bar_w, bar_y + bar_h, fill=TRACK, width=0, tags="content")
        self.seg = c.create_rectangle(x, bar_y, x, bar_y + bar_h, fill=FG, width=0, tags="content")

        self.status = c.create_text(x, bar_y + sz(36), text=self._status_text(), fill=FG, anchor="nw",
                                    width=text_w, font=font(TEXT_FONT, 22), tags="content")

        self.mon_text = self._monitor_text()
        mon_y, mon_x = below(self.status, 70), x
        if self.cfg["camera_enabled"] and HAS_CV2:  # small video-camera glyph
            gy, gw = mon_y + sz(5), max(1, sz(2))
            c.create_rectangle(x, gy, x + sz(17), gy + sz(13), outline=DIM, width=gw, tags="content")
            c.create_polygon(x + sz(19), gy + sz(6), x + sz(24), gy + sz(2), x + sz(24), gy + sz(11),
                             outline=DIM, fill="", width=gw, tags="content")
            mon_x = x + sz(36)
        self.mon = c.create_text(mon_x, mon_y, text=self.mon_text, fill=DIM, anchor="nw",
                                 width=text_w - (mon_x - x), font=font(TEXT_FONT, 20), tags="content")

        # center the block vertically, a little above the middle
        _, top, _, bottom = c.bbox("content")
        c.move("content", 0, oy + int(ph * 0.46) - (top + bottom) // 2)

        # bottom row: owner sign-in on the left, date and time on the right
        base = oy + ph - sz(64)
        label = c.create_text(ox + sz(60), base, text=T("owner_remote" if self.remote else "owner"), fill=DIM, anchor="w",
                              font=font(TEXT_FONT, 16))
        self.pwd_var = tk.StringVar()
        self.entry = tk.Entry(w, textvariable=self.pwd_var, show=PWD_CHAR, width=18,
                              font=font(TEXT_FONT, 17), bg=FIELD, fg=FG, insertbackground=FG,
                              relief="flat", highlightthickness=1, highlightbackground=FIELD_LINE,
                              highlightcolor=DIM)
        self.entry.bind("<Return>", lambda e: self.try_unlock())
        entry_x = c.bbox(label)[2] + sz(20)
        c.create_window(entry_x, base, window=self.entry, anchor="w")
        self.msg = c.create_text(entry_x + self.entry.winfo_reqwidth() + sz(16), base, text="",
                                 fill=ALERT, anchor="w", font=font(TEXT_FONT, 16))
        self.clock = c.create_text(ox + pw - sz(60), base + sz(20), text="", fill=FG, anchor="se",
                                   font=font(DISPLAY_FONT, 40))
        self.date = c.create_text(ox + pw - sz(60), base - sz(36), text="", fill=DIM, anchor="se",
                                  font=font(TEXT_FONT, 18))

        if not self.remote:
            self.entry.focus_force()

    def _status_text(self):
        parts = [T("running_for", fmt_elapsed(time.time() - self.start_time))]
        if self.cfg["note"]:
            parts.append(self.cfg["note"])
        return "   ·   ".join(parts)

    def _monitor_text(self):
        if self.cfg["camera_enabled"] and HAS_CV2:
            return T("mon_cam")
        if self.cfg["keyboard_enabled"] or self.cfg["mouse_enabled"]:
            return T("mon_input")
        return ""

    # --- timers
    def _tick(self):
        if self.closed:
            return
        c, now = self.canvas, time.time()
        c.itemconfig(self.status, text=self._status_text())
        d = dt.datetime.now()
        c.itemconfig(self.clock, text=f"{d:%H:%M}")
        c.itemconfig(self.date, text=fmt_day(d))
        if now > self.alert_until:
            c.itemconfig(self.mon, text=self.mon_text, fill=DIM)
        if now > self.msg_until:
            c.itemconfig(self.msg, text="")
        if not IS_WIN and self.cfg["keep_display_on"] and now - self.last_idle_reset > 30:
            self.last_idle_reset = now
            try:
                self.win.tk.call("tk", "inactive", "reset")  # XResetScreenSaver: keeps X11 blanking away
            except tk.TclError:
                pass
        self.win.after(1000, self._tick)

    def _animate(self):
        if self.closed:
            return
        # a segment glides along the track, about 3 s per pass
        span = self.bar_w + self.seg_w
        self.bar_pos = (self.bar_pos + span / 90) % span
        left = self.bar_x + self.bar_pos - self.seg_w
        x0, x1 = max(self.bar_x, left), min(self.bar_x + self.bar_w, left + self.seg_w)
        _, y0, _, y1 = self.canvas.coords(self.seg)
        self.canvas.coords(self.seg, x0, y0, max(x0, x1), y1)
        self.win.after(33, self._animate)

    def _keep_on_top(self):
        if self.closed:
            return
        if self.remote:  # stay on top without taking the focus from the remote user
            _user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # NOSIZE | NOMOVE | NOACTIVATE
            self.badge.keep_below_lock()
            self.win.after(1000, self._keep_on_top)
            return
        try:
            self.win.attributes("-topmost", True)
            self.win.lift()
            if self.win.focus_get() is None:
                self.win.focus_force()
                self.entry.focus_set()
        except tk.TclError:
            pass
        self.win.after(1000, self._keep_on_top)

    def _poll_events(self):
        if self.closed:
            return
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == "pwd":
                    self._type(text)
                    if self.closed:
                        return
                    continue
                if kind == "remote_unlock":
                    self._remote_unlock()
                    return
                self._add_log(kind, text)
                if kind in self.counts:
                    self.counts[kind] += 1
                    self._alert()
        except queue.Empty:
            pass
        self.win.after(40 if self.remote else 300, self._poll_events)

    def _remote_unlock(self):
        self._add_log("info", T("remote_unlock"))
        self.unlock()

    def _type(self, key):
        """A local key in remote mode, where the password box never has the focus."""
        pwd = self.pwd_var.get()
        if key == "enter":
            if pwd:
                self.try_unlock()
        elif key == "back":
            self.pwd_var.set(pwd[:-1])
        elif key == "clear":
            self.pwd_var.set("")
        else:
            self.pwd_var.set(pwd + key[1:])

    def _alert(self):
        # state plainly that it was recorded; no live detail that turns poking into a game
        self.canvas.itemconfig(self.mon, text=T("recorded", f"{dt.datetime.now():%H:%M:%S}"), fill=ALERT)
        self.alert_until = time.time() + 6
        if self.cfg["beep_on_alert"]:
            try:
                if IS_WIN:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                else:
                    self.win.bell()
            except Exception:
                pass

    def _add_log(self, kind, text):
        self.log.append(f"[{dt.datetime.now():%H:%M:%S}] {text}")

    # --- unlock
    def try_unlock(self):
        # no lockout after wrong attempts: someone else must never be able to lock the owner out
        pwd = self.pwd_var.get()
        self.pwd_var.set("")
        if hash_password(pwd, self.cfg["pwd_salt"]) == self.cfg["pwd_hash"]:
            self.unlock()
            return
        self.fail_count += 1
        self.counts["password"] += 1
        self._add_log("password", T("wrong_n", self.fail_count))
        self._alert()
        self.canvas.itemconfig(self.msg, text=T("wrong"))
        self.msg_until = time.time() + 6

    def unlock(self):
        self.closed = True
        self._add_log("info", T("unlocked"))
        self.inputs.stop()
        if self.remote:
            self.badge.win.destroy()
            ctypes.windll.kernel32.CloseHandle(wt.HANDLE(self.mutex))
        snaps = []
        if self.camera:
            self.camera.stop()
            self.camera.join(timeout=3)  # let a frame being saved land before we stamp the list
            snaps = list(self.camera.saved)
            # retention counts from the end of the session, so stamp photos with the unlock time
            now = time.time()
            for p in snaps:
                try:
                    os.utime(p, (now, now))
                except OSError:
                    pass
            schedule_cleanup(self.cfg, snaps)
        set_keep_awake(False, False)
        log_path = self._write_log()
        summary = dict(self.counts, duration=fmt_duration(time.time() - self.start_time),
                       log=self.log, log_path=log_path, snapshots=len(snaps),
                       retention=self.cfg["snapshot_retention_hours"])
        self.win.destroy()
        self.on_unlock(summary)

    def _write_log(self):
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            path = os.path.join(LOG_DIR, f"session_{dt.datetime.fromtimestamp(self.start_time):%Y%m%d_%H%M%S}.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.log))
            return path
        except OSError:
            return ""


# ---------------------------------------------------------------- session summary

def show_summary(root, s):
    win = tk.Toplevel(root)
    win.title(T("sum_title"))
    win.attributes("-topmost", True)
    f = ttk.Frame(win, padding=16)
    f.pack(fill="both", expand=True)
    ttk.Label(f, text=T("sum_dur", s["duration"]), font=(UI_FONT, 13, "bold")).pack(anchor="w")
    ttk.Label(f, text=T("sum_counts", s["keyboard"], s["mouse"], s["camera"], s["password"])).pack(
        anchor="w", pady=(4, 10))
    txt = tk.Text(f, width=70, height=16, font=(MONO_FONT, 10))
    txt.insert("1.0", "\n".join(s["log"]))
    txt.config(state="disabled")
    txt.pack(fill="both", expand=True)
    if s["snapshots"]:
        ttk.Label(f, text=T("sum_snaps", s["snapshots"]) + "  " +
                  (T("sum_expire", s["retention"]) if s["retention"] else T("sum_keep")),
                  foreground="#c33").pack(anchor="w", pady=(8, 0))
    b = ttk.Frame(f)
    b.pack(fill="x", pady=(10, 0))
    if os.path.isdir(CAPTURE_DIR):
        ttk.Button(b, text=T("open_snaps"), command=lambda: open_path(CAPTURE_DIR)).pack(side="left")
    if s["log_path"]:
        ttk.Button(b, text=T("open_log"), command=lambda: open_path(s["log_path"])).pack(side="left", padx=8)
    ttk.Button(b, text=T("close"), command=root.destroy).pack(side="right")
    win.protocol("WM_DELETE_WINDOW", root.destroy)


# ---------------------------------------------------------------- entry point

def main():
    set_dpi_aware()
    cfg = load_config()
    cleanup_expired(cfg)  # catch anything whose background cleaner was killed by a restart
    root = tk.Tk()
    pick_fonts(root)
    res_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    try:
        if IS_WIN:
            root.iconbitmap(default=os.path.join(res_dir, "icon.ico"))
        else:
            root.iconphoto(True, tk.PhotoImage(file=os.path.join(res_dir, "icon.png")))
    except tk.TclError:
        pass

    def on_start():
        for child in root.winfo_children():
            child.destroy()
        root.withdraw()
        try:
            LockScreen(root, cfg, lambda summary: show_summary(root, summary))
        except OSError as e:
            messagebox.showerror(T("settings"), str(e))
            root.destroy()

    SettingsWindow(root, cfg, on_start)
    root.mainloop()


if __name__ == "__main__":
    main()
