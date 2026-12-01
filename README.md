# MultiHeads — Windows 通知 → 墨水屏（MindReset Quote/0）

## Overview

**MultiHeads** mirrors Windows toast notifications onto a MindReset Quote/0 e-ink display (ESP32-C3, UC8251D, 152×296). A small Python service watches the Windows notification database, renders each toast as a 1-bpp frame with Chinese text support, and serves it over HTTP; the ESP32 polls and refreshes the screen every few seconds.

No bot, no cloud, no API keys — any app that raises a standard Windows toast (Discord, QQ, WeChat, mail, system alerts) shows up on the display. With Windows Do Not Disturb enabled, notifications stay silent on the PC while still appearing on the e-ink screen.

`server/` listener + renderer · `discord_epd/` firmware · `control_panel.pyw` desktop panel · `epd_test/` display bring-up sketches.

把 **MindReset Quote/0 摘录**（ESP32-C3 + 2.66" 黑白墨水屏 152×296，UC8251D）改造成硬件通知栏：**电脑右下角弹出的任何 Windows 通知**（微信、QQ、邮件、系统提示……），都会同步显示到墨水屏，新的覆盖旧的。

## 当前启用的方案：Windows 通知监听

```
任意应用的 Windows Toast 通知
    ↓ 写入系统通知数据库 wpndatabase.db
winnotify.py（PC 常驻，每 2 秒轮询）
    ├─ 解析出 标题 / 正文 / 来源应用
    ├─ PIL + 中文字体渲染成 152×296 单色帧（5624 字节）
    └─ HTTP /frame?since=<seq> 返回二进制帧
    ↓ 局域网 WiFi
ESP32-C3 轮询 → UC8251D SPI 刷屏
```

**优点**：不用建 Discord Bot、不用 Token、不用把 Bot 邀请进服务器、不用代理。任何会弹 Windows 通知的程序都能显示。

**局限**：只能拿到通知弹窗里的文字（各应用的通知内容由应用自己决定，比如微信默认只显示"发来一条消息"，需要在微信设置里开"显示消息详情"才能看到正文）。

## 显示效果

```
┌────────────────────────────┐
│ # WorkBuddy            DISC │  ← 来源应用（黑底白字）
│ Discord 消息提醒            │  ← 通知标题
│ ────────────────────────── │
│ Alice: 服务器已经修好了，    │  ← 通知正文（中文，自动换行）
│ 大家可以上线了              │
│                            │
│ Quote/0  |  Discord        │
└────────────────────────────┘
```

## 目录结构

```
discord-epd/
├── control_panel.pyw     # ★ MultiHeads 控制面板 GUI（对应中文名"控制面板.pyw"同内容）
├── 启动控制面板.vbs       # ★ 无黑框启动器（桌面副本名为 MultiHeads.vbs）
├── server/
│   ├── winnotify.py     # ★ 当前使用：Windows 通知监听服务
│   ├── bot.py           # 备选：Discord Bot 服务（未启用）
│   ├── config.py        # 共享配置（HTTP 端口、内容长度）
│   ├── render_frame.py  # PIL 渲染 152×296 1bpp 帧（中文）
│   └── current_preview.png  # /preview 输出的当前帧
├── discord_epd/
│   ├── config.h         # WiFi、服务器 IP、DEMO_MODE
│   ├── uc8251d.h        # UC8251D SPI 驱动（已验证）
│   ├── lut.h            # 376 字节刷新波形表
│   └── discord_epd.ino  # 固件：WiFi + 拉帧 + 刷屏（两种服务通用）
├── backup/              # 原厂固件备份
└── arduino-cli.exe      # 编译工具
```

## 使用（当前方案）

### 1. 启动服务（推荐用 MultiHeads 控制面板）

开机后**双击桌面的「MultiHeads.vbs」**（或项目里的 `启动控制面板.vbs`），会打开一个无黑框的 **MultiHeads** 控制面板窗口：

- **▶ 启动服务 / ■ 停止服务**：一键启停 `winnotify.py`，不用敲命令行
- **状态灯**：绿色=运行中，红色=已停止；显示 PID、当前帧序号、局域网地址
- **当前显示**：实时显示屏幕正在显示的通知内容
- **最近通知 / 服务日志**：实时滚动，方便排查
- **🖼 查看预览**：打开墨水屏当前帧的 PNG
- **🔔 测试弹窗**：发一条测试通知验证链路

> 控制面板只是个管理器，服务本身独立于面板运行；关掉面板窗口不会停止服务。
>
> 面板为流畅版：状态轮询走后台线程（2 秒一次），不会卡界面；所有子进程调用隐藏窗口，不会闪黑框；带单实例锁，重复双击只会提示"已在运行"。

命令行方式（备用）：

```bash
cd server
python winnotify.py
```

看到 `[监听] 启动` 和 `[HTTP] 服务已启动` 即成功。首次启动会渲染"通知栏已就绪"待机帧，并**跳过历史通知**；之后每有新通知就立即显示。

调试接口：
- `http://<本机IP>:8765/health` — 状态、当前显示内容
- `http://<本机IP>:8765/preview` — 当前帧 PNG 预览
- `http://<本机IP>:8765/recent` — 最近 30 条通知

### 2. 固件（已烧录，供日后修改）

服务接口与 Discord 版完全一致，固件不用改。如需重编：

```bash
# 必须带 CDCOnBoot=cdc，否则 USB 直连看不到串口日志
arduino-cli.exe compile --fqbn "esp32:esp32:esp32c3:CDCOnBoot=cdc" --build-path build_final discord_epd
# 用 esptool 刷（arduino-cli upload 因自定义 build-path 找不到产物）
python -m esptool --port COM9 --chip esp32c3 write_flash 0x0 build_final/discord_epd.ino.merged.bin
```

编译前务必停掉 8765 端口的服务（Python 与编译器并发会导致编译器假死）。复用 `build_final` 目录可提速。

### 3. 让通知显示正文

有些应用默认通知不含正文（如微信"发来一条消息"）。在对应应用设置里开启"显示消息详情/通知内容"即可。

## 备选方案：Discord Bot（未启用）

如果你想专门收 Discord 消息（能看到完整正文，不受 Windows 通知设置影响），可以切回 `bot.py`：

1. 在 https://discord.com/developers/applications 建 Bot，开 **Message Content Intent**，拿 Token，邀请进服务器。
2. 编辑 `server/config.py` 的 `DISCORD_TOKEN`，`CHANNEL_IDS = []` 表示监听 Bot 所在所有服务器的所有频道。
3. 停掉 `winnotify.py`，改跑 `python bot.py`。

固件完全不用动。

## 配置说明

- WiFi：必须是 **2.4GHz**（ESP32-C3 不支持 5GHz）。复制 `discord_epd/config.example.h` 为 `config.h`，填入你的 SSID / 密码
- 服务端：`SERVER_HOST` 填运行 `winnotify.py` 的电脑局域网 IP（端口 8765）
- 屏幕引脚：SCK=10 MOSI=7 CS=6 DC=5 RST=4 BUSY=3 VIN=20
- `config.h`、`backup/`（固件备份）、`build*/`（编译缓存）均已被 `.gitignore` 忽略，不会上传
- 第三方参考项目 `quote0-bad-apple` 请自行克隆，本仓库不包含其副本

## 常见问题

- **屏幕不更新**：确认服务在运行、电脑和 ESP32 在同一 WiFi、防火墙放行 8765。串口会打印 `[帧] 收到 #N`。
- **收不到某应用的通知**：该应用可能不用标准 Windows 通知（如某些程序自绘弹窗）；或通知被"专注助手"静默。
- **通知被跳过**：`winnotify.py` 会过滤 badge 角标和系统内部通知；可在源码 `IGNORE_APPS` / `WHITELIST_APPS` 调整。
- **中文乱码**：渲染用微软雅黑，系统需有中文字体（Windows 11 自带）。
- **编译卡死**：停掉 8765 服务再编译；别删 build_final 缓存。

## 依赖

- Python：`aiohttp`、`Pillow`（已装）；`winotify`（仅测试发通知用）
- Arduino：ESP32 核心 3.3.11，固件用内置 WiFi/SPI，无第三方 Arduino 库
