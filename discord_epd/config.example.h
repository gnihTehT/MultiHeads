/*
 * MultiHeads - ESP32-C3 固件配置模板 (Quote/0 UC8251D)
 * 用法：复制本文件为 config.h，填入你的 WiFi 与服务端 IP。
 * config.h 已被 .gitignore 忽略，不会上传到 GitHub。
 */
#pragma once

// ===== WiFi (必须 2.4GHz！ESP32-C3 不支持 5GHz) =====
#define WIFI_SSID        "YOUR_WIFI_SSID"
#define WIFI_PASSWORD    "YOUR_WIFI_PASSWORD"

// ===== 中间服务地址（运行 bot.py 的电脑局域网 IP）=====
#define SERVER_HOST      "192.168.x.x"
#define SERVER_PORT      8765

// ===== 轮询间隔（毫秒）=====
#define POLL_INTERVAL_MS 6000

// ===== 调试串口 =====
#define SERIAL_BAUD      115200

// ===== 演示模式 =====
// 1 = 上电显示内置的中文示例卡片（不依赖 WiFi，看效果用）
// 0 = 正常工作模式（连 WiFi + 轮询 Discord 帧）
#define DEMO_MODE        0

// 保留：正常模式的兜底帧如果服务器暂时连不上，会显示这个提示
#define FALLBACK_GUILD   "Quote/0"
#define FALLBACK_AUTHOR  "等待消息"
#define FALLBACK_CONTENT "连接中间服务中..."
