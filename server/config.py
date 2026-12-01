# -*- coding: utf-8 -*-
"""Discord 墨水屏接收器 - 中间服务配置 (Quote/0 UC8251D 152x296)"""

# ===== Discord Bot =====
# 在 https://discord.com/developers/applications 创建应用 -> Bot -> Reset Token
# 并把 Message Content Intent 打开 (Bot 页面 -> Privileged Gateway Intents)
DISCORD_TOKEN = "YOUR_BOT_TOKEN_HERE"

# 要监听的频道 ID 列表（留空 = 监听 Bot 所在全部服务器的所有频道）
# 通知栏模式：留空即可，任何频道来消息都会显示最新一条到墨水屏。
# 若只想监听特定频道，填入 ID：Discord 设置 -> 高级 -> 开发者模式 -> 右键频道 -> 复制频道 ID
CHANNEL_IDS = [
    # 1234567890123456789,
]

# 只监听包含这些关键词的消息（留空 = 接收全部）
KEYWORDS = []

# 忽略其他 Bot 发的消息
IGNORE_BOTS = True

# ===== HTTP 服务（供 ESP32 轮询）=====
HTTP_HOST = "0.0.0.0"   # 给局域网 ESP32 访问用 0.0.0.0
HTTP_PORT = 8765

# ===== 显示相关 =====
# 消息内容最大字符数（会按像素宽度自动换行，最多约 5 行）
MAX_CONTENT_LEN = 140

# 队列中保留的最大消息条数
QUEUE_SIZE = 20
