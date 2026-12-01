# -*- coding: utf-8 -*-
"""
Discord 墨水屏接收器 - 中间服务 (Quote/0 UC8251D 版本)

数据流:
  Discord 消息 -> 渲染成 152x296 1bpp 帧图(中文) -> HTTP /frame -> ESP32 刷屏

HTTP 接口:
  GET /frame?since=<seq>  -> 有新消息则返回 5624 字节帧 + X-Seq 头; 否则 204
  GET /latest?since=<seq> -> JSON, 查最新消息(调试用)
  GET /preview            -> PNG 预览当前帧(浏览器看)
  GET /health             -> 健康检查

启动:
  python bot.py
"""
import asyncio
import io
import json
import time
from collections import deque

import discord
from aiohttp import web

import config
import render_frame

# ---------- 全局状态 ----------
message_queue = deque(maxlen=config.QUEUE_SIZE)
seq = 0
current_frame = None      # 当前要显示的帧(bytes, 5624)
current_preview = None    # 当前帧的 PNG(bytes), 供 /preview
current_text = ""         # 当前消息的文本描述, 供调试


def build_frame(item: dict):
    """把一条消息渲染成墨水屏帧 + PNG 预览。

    通知栏布局:
      顶部黑条 = #频道名     (消息来自哪个频道)
      作者行   = 服务器 · 发送者
      正文     = 消息内容
    """
    global current_frame, current_preview
    channel = item.get("channel") or item["guild"]
    origin = f"{item['guild']} · {item['author']}"
    buf, img = render_frame.render(channel, origin, item["content"])
    current_frame = buf
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    current_preview = bio.getvalue()
    print(f"[渲染] 帧已生成 {len(buf)} 字节 -> #{channel} / {origin}")


# ---------- Discord Bot ----------
intents = discord.Intents.default()
intents.message_content = True   # 需在开发者后台开启 Message Content Intent
client = discord.Client(intents=intents)


@client.event
async def on_ready():
    print(f"[Discord] 已登录为 {client.user}")
    scope = f"指定 {len(config.CHANNEL_IDS)} 个频道" if config.CHANNEL_IDS else "所在全部服务器的所有频道(通知栏模式)"
    print(f"[Discord] 监听范围: {scope}")
    print(f"[Discord] 共加入 {len(client.guilds)} 个服务器:")
    for g in client.guilds:
        print(f"    - {g.name} ({len(g.text_channels)} 个文字频道)")


@client.event
async def on_message(message: discord.Message):
    global seq, current_text

    if config.IGNORE_BOTS and message.author.bot:
        return
    if config.CHANNEL_IDS and message.channel.id not in config.CHANNEL_IDS:
        return
    if config.KEYWORDS and not any(k in message.content for k in config.KEYWORDS):
        return

    seq += 1
    guild = (message.guild.name if message.guild else "私信")[:14]
    author = message.author.display_name[:10]
    content = " ".join(message.content.split())
    if not content:
        # 纯图片/附件消息：给个占位提示，别让屏幕空着
        if message.attachments:
            content = f"[{message.attachments[0].content_type or '附件'}]" if message.attachments[0].content_type and message.attachments[0].content_type.startswith("image") else "[附件]"
        else:
            content = "(无文本内容)"
    content = content[: config.MAX_CONTENT_LEN]

    item = {
        "seq": seq,
        "guild": guild,
        "channel": message.channel.name,
        "author": author,
        "content": content,
        "ts": int(time.time()),
    }
    message_queue.append(item)
    current_text = f"{guild} / {author}: {content}"
    print(f"[消息 #{seq}] {current_text[:80]}")
    build_frame(item)


# ---------- HTTP 服务 ----------
async def handle_frame(request: web.Request) -> web.Response:
    """GET /frame?since=<seq> -> 有新帧返回 5624 字节二进制 + X-Seq 头。"""
    try:
        since = int(request.query.get("since", "0"))
    except ValueError:
        since = 0

    if current_frame is None or seq <= since:
        return web.Response(status=204)  # 无新消息

    return web.Response(
        body=current_frame,
        status=200,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Seq": str(seq),
            "Cache-Control": "no-store",
        },
    )


async def handle_latest(request: web.Request) -> web.Response:
    try:
        since = int(request.query.get("since", "0"))
    except ValueError:
        since = 0
    candidate = None
    for item in message_queue:
        if item["seq"] > since:
            candidate = item
    payload = {"seq": seq, "has_new": candidate is not None}
    if candidate:
        payload["message"] = candidate
    return web.json_response(payload, dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def handle_messages(request: web.Request) -> web.Response:
    return web.json_response(
        {"seq": seq, "messages": list(message_queue)},
        dumps=lambda o: json.dumps(o, ensure_ascii=False),
    )


async def handle_preview(request: web.Request) -> web.Response:
    if current_preview is None:
        return web.Response(text="no frame yet", status=404)
    return web.Response(body=current_preview, content_type="image/png")


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({
        "ok": True, "seq": seq, "queued": len(message_queue),
        "has_frame": current_frame is not None, "text": current_text[:100],
    })


async def start_http():
    app = web.Application()
    app.router.add_get("/frame", handle_frame)
    app.router.add_get("/latest", handle_latest)
    app.router.add_get("/messages", handle_messages)
    app.router.add_get("/preview", handle_preview)
    app.router.add_get("/health", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, config.HTTP_HOST, config.HTTP_PORT)
    await site.start()
    print(f"[HTTP] 服务已启动: http://{config.HTTP_HOST}:{config.HTTP_PORT}")
    print(f"[HTTP] ESP32 轮询: http://<本机IP>:{config.HTTP_PORT}/frame?since=0")
    print(f"[HTTP] 帧预览: http://<本机IP>:{config.HTTP_PORT}/preview")


async def main():
    global seq, current_text
    # 无 Token 也能启动 HTTP(演示/调试模式): 渲染一条示例帧
    if not config.DISCORD_TOKEN or config.DISCORD_TOKEN.startswith("YOUR_"):
        print("[提示] 未配置 DISCORD_TOKEN，进入演示模式(只启动 HTTP，预置一条示例消息)")
        demo = {
            "seq": 1, "guild": "公告通知", "channel": "general",
            "author": "张三", "content": "服务器维护已完成，现已恢复正常运行。如有问题请联系管理员。",
            "ts": int(time.time()),
        }
        message_queue.append(demo)
        seq = 1
        current_text = f"{demo['guild']} / {demo['author']}: {demo['content']}"
        build_frame(demo)
        await start_http()
        print("[演示] 按 Ctrl+C 退出")
        try:
            await asyncio.Event().wait()
        except KeyboardInterrupt:
            pass
        return
    await start_http()
    await client.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
