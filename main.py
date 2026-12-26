# -*- coding: utf-8 -*-
"""Win顺插件：电脑被远程控制时暂停 Win顺 及其插件的快捷键，结束后恢复。

只改 Win顺 自己的配置，不注册/拦截系统热键，也不碰 Ctrl+C / Ctrl+V / Ctrl+X 等系统快捷键。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import threading
import time

import winshun

APPDATA = os.environ.get("APPDATA", "")
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")
WINDIR = os.environ.get("WINDIR", r"C:\Windows")
INI_PATH = os.path.join(APPDATA, "WinShun", "WinShun.ini")
PLUGIN_ROOTS = [
    os.path.join(LOCALAPPDATA, "WinShun", "plugins"),
    os.path.join(WINDIR, "..", "Program Files", "WinShun", "plugins"),
    r"C:\Program Files\WinShun\plugins",
]

# Win顺 自身的全局快捷键（键名取自 src/app/Settings.cpp 与 src/app/AiSettings.cpp）。
# 每项：(section, key, 暂停时写入的值)
STATIC_TARGETS = [
    ("Launcher", "DoubleCtrl", "false"),       # 双击 Ctrl / Alt / Shift
    ("Launcher", "Hotkey", ""),                # 打开搜索窗口
    ("Launcher", "PanelHotkey", ""),           # 打开搜索面板
    ("Launcher", "SettingsHotkey", ""),        # 打开设置
    ("Launcher", "FolderMenuHotkey", ""),      # 文件夹菜单
    ("Favorites", "DropPieHotkey", ""),        # 收藏圆盘
    ("Clipboard", "WinV", "false"),            # Win+V 剪贴板历史
    ("Clipboard", "Hotkey", ""),               # 剪贴板另设快捷键
    ("Clipboard", "DoubleTap", ""),            # 双击剪贴板键
    ("Clipboard", "PastePlainHotkey", ""),     # 粘贴为纯文本
    ("Clipboard", "NumberKeys", ""),           # 数字键快速粘贴
    ("Results", "PreviewHotkey", ""),          # 预览快捷键
    ("Results", "OpenHotkey", ""),             # 打开快捷键
    ("Results", "TerminalHotkey", ""),         # 终端快捷键
    ("Taskbar", "WinS", "false"),              # Win+S
    ("Taskbar", "WinShiftS", "false"),         # Win+Shift+S
]

# 已知远程控制软件进程名片段（不含系统自带 Ctrl+C/V/X 等任何系统快捷键）。
REMOTE_PROCESS_MARKERS = (
    "todesk", "sunlogin", "awesun", "anydesk", "teamviewer", "rustdesk",
    "anyviewer", "parsec", "sunshine", "moonlight", "uuremote", "splashtop",
    "screenconnect", "zohoassist", "supremo", "dwservice", "aeroadmin",
    "getscreen", "ammyy", "radmin", "remoteutilities", "logmein", "gotomypc",
    "jumpdesktop", "chromeremotedesktop", "vnc", "nomachine", "mstsc",
    "quickassist", "msra",
)
SELF_PROCESS_MARKERS = ("winshun", "pecofence", "python", "dsh")

SM_REMOTESESSION = 0x1000
WH_KEYBOARD_LL = 13
HC_ACTION = 0
LLKHF_INJECTED = 0x10
TH32CS_SNAPPROCESS = 0x2
QS_ALLINPUT = 0x04FF
INJECTED_HOLD_SEC = 10.0   # 无注入输入多久后恢复
MIN_HOLD_SEC = 3.0         # 状态切换最小保持时间，防止反复暂停/恢复
SCAN_INTERVAL_SEC = 2.0    # 进程快照间隔
GUARD_INTERVAL_SEC = 2.0   # 暂停期间校验 INI 间隔
TARGETS_CACHE_SEC = 30.0   # 插件清单与快捷键目标缓存时长

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
        ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.UnhookWindowsHookEx.restype = wt.BOOL
kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.MsgWaitForMultipleObjects.argtypes = [wt.DWORD, ctypes.c_void_p, wt.BOOL, wt.DWORD, wt.DWORD]
user32.MsgWaitForMultipleObjects.restype = wt.DWORD
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wt.BOOL
kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wt.BOOL
kernel32.CloseHandle.argtypes = [wt.HANDLE]


def display_text(value, locale="zh"):
    if isinstance(value, dict):
        return value.get("zh_TW" if locale.startswith("zh_tw") else
                         ("zh" if locale.startswith("zh") else "en")) or value.get("zh") or value.get("en") or ""
    return str(value or "")


def log(text):
    winshun.debug("[remotehotkeys] " + str(text))


# ---- 远程控制检测 -------------------------------------------------------------

_sync_lock = threading.Lock()
_last_injected = 0.0
_stop = threading.Event()
_procs_cache = []
_callbacks = []  # 防止回调被 GC
_plugin = None
_active = False
_manual = False
_sources = []
_target_count = 0
_plugin_count = 0
_last_guard = 0.0
_last_status = 0.0
_last_switch = 0.0
_targets_cache = None
_targets_ts = 0.0
_plugins_cache = []


def _kbd_proc(n_code, w_param, l_param):
    global _last_injected
    # 回调运行在系统输入线程上，保持极短：不取锁、不调用其他函数、不做 I/O。
    # 只装键盘钩子，不装鼠标钩子，鼠标移动不受任何影响。
    if n_code == HC_ACTION:
        try:
            info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if info.flags & LLKHF_INJECTED:
                _last_injected = time.monotonic()
        except Exception:
            pass
    return user32.CallNextHookEx(None, n_code, w_param, l_param)


def remote_processes():
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == wt.HANDLE(-1).value or not snap:
        return []
    found = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            name = entry.szExeFile.lower()
            if any(m in name for m in REMOTE_PROCESS_MARKERS) and not any(m in name for m in SELF_PROCESS_MARKERS):
                found.append(entry.szExeFile)
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return found


def detect():
    sources = []
    session = bool(user32.GetSystemMetrics(SM_REMOTESESSION))
    if session:
        sources.append("Windows 远程桌面 / 远程协助")
        return True, sources
    procs = _procs_cache
    if procs:
        sources.append("远控进程：" + ", ".join(procs[:4]))
        injected = (time.monotonic() - _last_injected) < INJECTED_HOLD_SEC
        if procs and injected:
            sources.append("检测到注入键盘输入")
    active = session or (bool(procs) and injected)
    return active, sources


# ---- WinShun.ini 读写与备份 ---------------------------------------------------

def backup_path():
    return os.path.join(_plugin.data_dir or os.path.join(LOCALAPPDATA, "WinShun", "plugins", "faustdream.remotehotkeys.data"),
                        "shortcut-backup.json")


def read_ini():
    with open(INI_PATH, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_ini(content):
    # 单次写入，确保 QFileSystemWatcher 收到 fileChanged，Win顺 400ms 内热重载快捷键。
    with open(INI_PATH, "w", encoding="utf-8", newline="") as f:
        f.write(content)


def parse_ini(content):
    """section -> {key: value} 与行列表。"""
    sections = {}
    section = None
    lines = content.splitlines(keepends=True)
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
            sections.setdefault(section, {})
        elif section is not None and "=" in s and not s.startswith(";"):
            key, val = s.split("=", 1)
            sections[section][key.strip()] = val.strip()
    return sections, lines


def patch_ini(content, changes):
    """changes: {(section, key): value}。返回 (新内容, 实际改动数)。"""
    sections, lines = parse_ini(content)
    existing = {(sec, key) for sec, keys in sections.items() for key in keys}
    out = []
    section = None
    changed = 0
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
            out.append(line)
            continue
        if section is not None and "=" in s and not s.startswith(";"):
            key = s.split("=", 1)[0].strip()
            k = (section, key)
            if k in changes and sections[section].get(key) != changes[k]:
                eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                out.append("%s=%s%s" % (key, changes[k], eol))
                changed += 1
                continue
        out.append(line)
    # 缺失的键插到所在段末尾
    missing = [k for k in changes if k not in existing]
    if missing:
        by_section = {}
        for sec, key in missing:
            by_section.setdefault(sec, []).append(key)
        for sec, keys in by_section.items():
            marker = "[%s]" % sec
            idx = next((i for i, ln in enumerate(out) if ln.strip() == marker), None)
            eol = "\r\n" if out and out[-1].endswith("\r\n") else "\n"
            additions = ["%s=%s%s" % (key, changes[(sec, key)], eol) for key in keys]
            if idx is not None:
                end = idx + 1
                while end < len(out) and not (out[end].strip().startswith("[") and out[end].strip().endswith("]")):
                    end += 1
                out[end:end] = additions
            else:
                out.extend([marker + eol] + additions)
            changed += len(additions)
    return "".join(out), changed


def discover_plugins():
    """扫描本机已安装的 Win顺 插件（含内置插件），返回清单与 hotkey 类型设置项。"""
    seen = set()
    found = []
    hotkey_settings = {}
    for root in PLUGIN_ROOTS:
        if not root or not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            pj = os.path.join(root, name, "plugin.json")
            if not os.path.isfile(pj):
                continue
            try:
                with open(pj, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                continue
            pid = str(data.get("id") or name)
            if pid in seen:
                continue
            seen.add(pid)
            keys = [str(s.get("key")) for s in (data.get("settings") or []) if s.get("type") == "hotkey" and s.get("key")]
            hotkey_settings[pid] = set(keys)
            found.append({
                "id": pid,
                "name": display_text(data.get("name"), _plugin.locale if _plugin else "zh") or pid,
                "commands": len(data.get("commands") or []),
                "hotkeySettings": len(keys),
            })
    return found, hotkey_settings


def collect_targets(refresh=False):
    """返回当前需要暂停的全部快捷键项 [(section, key, blank_value)] 与插件清单。
    结果缓存 TARGETS_CACHE_SEC，避免暂停期间每秒反复扫描插件目录。"""
    global _targets_cache, _targets_ts, _plugins_cache, _target_count, _plugin_count
    now = time.monotonic()
    if not refresh and _targets_cache is not None and now - _targets_ts < TARGETS_CACHE_SEC:
        return _targets_cache, _plugins_cache
    sections, _ = parse_ini(read_ini())
    plugins, hotkey_settings = discover_plugins()
    targets = list(STATIC_TARGETS)
    for sec, keys in sections.items():
        if sec == "ResultPrograms":
            for key in keys:
                if re.match(r"^\d+\\Hotkey$", key):
                    targets.append((sec, key, ""))
        elif sec.startswith("Plugin."):
            pid = sec[len("Plugin."):]
            for key in keys:
                if key.startswith("Hotkey."):
                    targets.append((sec, key, ""))
                elif key.startswith("Setting.") and key[len("Setting."):] in hotkey_settings.get(pid, ()):
                    targets.append((sec, key, ""))
    _targets_cache = targets
    _plugins_cache = plugins
    _targets_ts = now
    _target_count = len(targets)
    _plugin_count = len(plugins)
    return targets, plugins


def suspend(guard_only=False):
    """暂停 Win顺 与插件快捷键。guard_only 时只补清被回写的键，不动备份。"""
    try:
        targets, plugins = collect_targets(refresh=not guard_only)
        content = read_ini()
        sections, _ = parse_ini(content)
        bp = backup_path()
        if not guard_only and not os.path.isfile(bp):
            saved = {}
            for sec, key, _ in targets:
                if key in sections.get(sec, {}):
                    saved.setdefault(sec, {})[key] = sections[sec][key]
            os.makedirs(os.path.dirname(bp), exist_ok=True)
            with open(bp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "entries": saved}, f, ensure_ascii=False, indent=2)
        changes = {(sec, key): blank for sec, key, blank in targets}
        new_content, changed = patch_ini(content, changes)
        if changed:
            write_ini(new_content)
            if not guard_only:
                log("paused: %d shortcut entries cleared, %d plugins discovered" % (len(targets), len(plugins)))
        return changed
    except Exception as e:
        log("suspend failed: %r" % (e,))
        return 0


def resume():
    """从备份恢复快捷键。"""
    global _target_count
    bp = backup_path()
    if not os.path.isfile(bp):
        return False
    try:
        with open(bp, "r", encoding="utf-8") as f:
            data = json.load(f)
        entries = data.get("entries") or {}
        changes = {(sec, key): val for sec, keys in entries.items() for key, val in keys.items()}
        if changes:
            content, changed = patch_ini(read_ini(), changes)
            if changed:
                write_ini(content)
        os.remove(bp)
        _target_count = 0
        log("resumed: %d shortcut entries restored" % len(changes))
        return True
    except Exception as e:
        log("resume failed: %r" % (e,))
        return False


def send_status(text, tone="idle", actions=None):
    if not _plugin:
        return
    try:
        _plugin.status(text, tone=tone, actions=actions)
    except Exception as e:
        log("status failed: %r" % (e,))


def sync_state(force=False):
    global _active, _sources, _last_guard, _last_status, _last_switch
    with _sync_lock:
        auto = True if _plugin is None else bool(_plugin.settings.get("autoPause", True))
        active, sources = detect()
        if _manual:
            active = True
            sources = ["手动暂停"] + sources
        elif not auto:
            active = False
            sources = []
        now = time.monotonic()
        if active != _active:
            if not force and now - _last_switch < MIN_HOLD_SEC:
                return _active, _sources
            _last_switch = now
            _active = active
            _sources = sources
            if active:
                suspend(guard_only=False)
                send_status("远程控制中，已暂停 Win顺 与插件快捷键（%d 项）" % _target_count, "warn",
                            [{"id": "resume", "title": "立即恢复"}])
            else:
                resume()
                send_status("快捷键已恢复（%d 个插件已扫描）" % _plugin_count, "ok",
                            [{"id": "pause", "title": "立即暂停"}])
            _last_status = now
            _last_guard = now
        elif force:
            _last_switch = now
            _active = active
            _sources = sources
            if active:
                suspend(guard_only=False)
                send_status("远程控制中，已暂停 Win顺 与插件快捷键（%d 项）" % _target_count, "warn",
                            [{"id": "resume", "title": "立即恢复"}])
            else:
                resume()
                send_status("快捷键已恢复（%d 个插件已扫描）" % _plugin_count, "ok",
                            [{"id": "pause", "title": "立即暂停"}])
            _last_status = now
            _last_guard = now
        elif active and now - _last_guard >= GUARD_INTERVAL_SEC:
            _last_guard = now
            _sources = sources
            if suspend(guard_only=True) and now - _last_status >= GUARD_INTERVAL_SEC:
                send_status("远程控制中，已暂停快捷键（%d 项）" % _target_count, "warn")
                _last_status = now
        return active, sources


def watcher_loop():
    global _procs_cache, _callbacks
    mod = kernel32.GetModuleHandleW(None)
    cb_kbd = HOOKPROC(_kbd_proc)
    _callbacks = [cb_kbd]
    kbd_hook = 0
    try:
        while not _stop.is_set():
            # 等待消息或 2 秒超时：无忙等，平时不装任何钩子、不枚举进程。
            user32.MsgWaitForMultipleObjects(0, None, 0, int(SCAN_INTERVAL_SEC * 1000), QS_ALLINPUT)
            msg = wt.MSG()
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            if _stop.is_set():
                break
            session = bool(user32.GetSystemMetrics(SM_REMOTESESSION))
            auto = True if _plugin is None else bool(_plugin.settings.get("autoPause", True))
            if session:
                _procs_cache = []
            else:
                _procs_cache = remote_processes()
            # 仅当已知远控进程存在且自动暂停开启时才装键盘钩子，离开后立即卸载。
            need_hook = bool(_procs_cache) and auto
            if need_hook and not kbd_hook:
                kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, cb_kbd, mod, 0)
                log("keyboard hook %s" % ("installed" if kbd_hook else "unavailable"))
            elif not need_hook and kbd_hook:
                user32.UnhookWindowsHookEx(kbd_hook)
                kbd_hook = 0
                log("keyboard hook removed")
            sync_state()
    finally:
        if kbd_hook:
            user32.UnhookWindowsHookEx(kbd_hook)
        _callbacks = []
        if _active and (_manual or not detect()[0]):
            resume()


# ---- Win顺 协议回调 -----------------------------------------------------------

def on_initialized(plugin):
    global _plugin, _active, _manual, _procs_cache
    _plugin = plugin
    if not user32.GetSystemMetrics(SM_REMOTESESSION):
        _procs_cache = remote_processes()
    # 上次进程非正常退出时若仍留有备份，且当前并不在远程控制中，先恢复用户的快捷键。
    # 若仍在远程控制中则保留备份，马上由 watcher 继续保持暂停，避免短暂放行。
    if os.path.isfile(backup_path()) and not detect()[0]:
        log("found leftover backup on startup, restoring shortcuts")
        resume()
    _active = False
    _manual = False
    t = threading.Thread(target=watcher_loop, name="remote-hotkeys-watcher", daemon=True)
    t.start()


def on_shutdown(plugin):
    _stop.set()
    if _active and (_manual or not detect()[0]):
        resume()


def on_settings(settings, plugin):
    try:
        sync_state(force=True)
    except Exception as e:
        log("settings update failed: %r" % (e,))


def state_rows():
    active, sources = sync_state()
    loc = _plugin.locale if _plugin else "zh"
    zh = loc.startswith("zh")
    targets, plugins = collect_targets()
    status_text = ("已暂停快捷键" if active else "快捷键正常") if zh else ("Shortcuts paused" if active else "Shortcuts active")
    reason = "、".join(sources) if sources else ("未检测到远程控制" if zh else "No remote control detected")
    detail = ("%s；%d 个快捷键项，%d 个已安装插件" % (reason, len(targets), len(plugins))) if zh else \
             ("%s; %d shortcut entries, %d installed plugins" % (reason, len(targets), len(plugins)))
    rows = [
        winshun.item("state", status_text, detail, copy=detail),
        winshun.item("toggle",
                     ("恢复快捷键" if active else "立即暂停快捷键") if zh else
                     ("Resume shortcuts" if active else "Pause shortcuts now"),
                     ("手动切换，Enter 执行" if zh else "Manual toggle, press Enter"),
                     copy="toggle"),
    ]
    names = "、".join(p["name"] for p in plugins[:12]) or ("无" if zh else "none")
    summary = ("已发现 %d 个带插件的程序：%s" % (len(plugins), names)) if zh else \
              ("%d plugin-enabled programs: %s" % (len(plugins), names))
    rows.append(winshun.item("plugins",
                             ("已发现 %d 个插件" % len(plugins)) if zh else ("%d plugins detected" % len(plugins)),
                             summary, copy=summary))
    return rows


def on_query(q, plugin):
    log("query command=%s text=%r active=%s" % (q.command, q.text, _active))
    return state_rows()


def on_action(a, plugin):
    global _manual, _active
    log("action=%s item=%s" % (a.action, (a.item or {}).get("id", "")))
    item_id = (a.item or {}).get("id", "")
    act = a.action or ""
    if act in ("toggle", "pause", "resume") or item_id in ("toggle", "state"):
        if act == "pause":
            _manual = True
        elif act == "resume":
            _manual = False
        else:
            _manual = not _active
        sync_state(force=True)
        loc = plugin.locale if plugin else "zh"
        msg = ("已暂停 Win顺 与插件快捷键" if _active else "已恢复快捷键") if loc.startswith("zh") else \
              ("WinShun and plugin shortcuts paused" if _active else "Shortcuts restored")
        return [winshun.notify(msg), winshun.keep(), winshun.refresh()]
    return [winshun.keep()]


if __name__ == "__main__":
    winshun.serve(on_query, on_action=on_action, on_settings=on_settings,
                  on_initialized=on_initialized, on_shutdown=on_shutdown,
                  name="remotehotkeys")
