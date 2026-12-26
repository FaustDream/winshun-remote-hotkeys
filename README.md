# 远程控制时暂停快捷键（faustdream.remotehotkeys）

电脑被远程控制时，自动暂停 Win顺 及其已安装插件的快捷键；控制结束后自动恢复。Windows 系统自带快捷键（复制 `Ctrl+C`、粘贴 `Ctrl+V`、剪切 `Ctrl+X`、`Alt+Tab` 等）不受影响，远程控制本身照常可用。

## 用途与关键字示例

- 输入 `远控` 或 `rctrl` 后按空格，查看当前检测状态、已发现的插件清单，并可按 Enter 手动暂停或恢复。
- 打开 Win顺 设置 › 插件，在「远程控制时暂停快捷键」卡片上可以看到运行状态与「立即暂停 / 立即恢复」按钮。
- 插件启用后常驻后台（eager 启动），无需打开搜索框即可生效。

## 检测方式

- Windows 远程桌面 / 远程协助：`GetSystemMetrics(SM_REMOTESESSION)`，整个远程会话期间保持暂停。
- 第三方桌面远控：ToDesk、向日葵 / Sunlogin、AweSun、AnyDesk、TeamViewer、RustDesk、AnyViewer、Parsec、Sunshine、Moonlight、UU 远程、Splashtop、ScreenConnect、Zoho Assist、Supremo、DWService、AeroAdmin、Getscreen、Ammyy、Radmin、Remote Utilities、LogMeIn、GoToMyPC、Jump Desktop、Chrome Remote Desktop、VNC、NoMachine、`mstsc` / QuickAssist / `msra` 等进程名匹配；仅在已知远控进程存在时按需安装极简键盘钩子，识别带 `LLKHF_INJECTED` 标志的注入键盘输入。已知远控进程存在且最近 10 秒内有注入输入时暂停，之后自动恢复。
- 性能设计：不安装鼠标低层钩子，鼠标移动完全不受影响；Windows 远程桌面会话直接由 `SM_REMOTESESSION` 判定，不需要任何钩子；进程快照每 2 秒一次，暂停期间每 2 秒校验一次配置，状态切换有 3 秒防抖，避免反复暂停/恢复。
- 不注册、不拦截任何系统热键；只写入 Win顺 自己的配置文件，由 Win顺 在 400 毫秒内热重载并注销/重注册快捷键。

## 暂停/恢复范围

- Win顺 自身全部全局快捷键：双击 Ctrl/Alt/Shift、打开搜索窗口、搜索面板、设置、文件夹菜单、收藏圆盘、Win+V 剪贴板历史、另设剪贴板快捷键、双击剪贴板键、粘贴为纯文本、数字键快速粘贴、预览/打开/终端快捷键、Win+S、Win+Shift+S、收藏的程序专属快捷键。
- 已安装插件的快捷键：`[Plugin.<id>] Hotkey.<command>` 命令快捷键，以及 `plugin.json` 中声明为 `hotkey` 类型的设置项。插件清单来自 `%LOCALAPPDATA%\WinShun\plugins` 与 `C:\Program Files\WinShun\plugins`。
- 不修改 Windows 系统快捷键、注册表或组策略。

## 依赖、权限与数据位置

- 依赖：Python 3（仅标准库 + 随包附带的 `winshun.py`），无需联网、无需管理员权限。
- `files:write`：暂停时把当前快捷键值备份后清空 `%APPDATA%\WinShun\WinShun.ini` 中的上述条目，恢复时原样写回。
- `files:read`：读取 `WinShun.ini` 与本机已安装插件的 `plugin.json`，用于发现插件及其快捷键设置项。
- 运行数据：备份写入 `WS_DATA_DIR\shortcut-backup.json`；插件退出、Win顺 关闭或异常重启后再次启动时会自动检查并恢复未还原的备份，避免快捷键卡在暂停状态。

## 失败处理与限制

- 如果 Win顺 在暂停期间回写了自己的配置，插件每秒校验并重新清空目标快捷键项，保证暂停持续生效。
- 如果某款远控使用驱动级虚拟 HID 且输入不带 `INJECTED` 标志，则只靠进程名无法区分「正在被控制」与「远控软件仅常驻」，此时可能不触发自动暂停；可用 `远控` 命令手动暂停/恢复。Windows 远程桌面通过 `SM_REMOTESESSION` 稳定覆盖。
- 收藏夹项目与剪贴板历史单条记录里的快捷键不在此插件管理范围内。
- 日志和协议错误写入 `%LOCALAPPDATA%\WinShun\plugins.log`；stdout 仅输出 UTF-8 协议 JSON。

## 许可证

MIT，见 [LICENSE](LICENSE)。源码：<https://github.com/FaustDream/winshun-remote-hotkeys>
