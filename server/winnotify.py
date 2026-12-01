# -*- coding: utf-8 -*-
"""
Windows 通知 -> 墨水屏 中间服务 (Quote/0 UC8251D)

直接轮询 Windows 通知数据库 (wpndatabase.db)，新通知到达时解析出
标题+正文+来源应用，渲染成 152x296 单色帧，供 ESP32 通过 HTTP 拉取。

这相当于把电脑右下角的 Toast 通知同步到墨水屏——所有应用的通知
(微信/QQ/邮件/系统提示...) 只要会弹 Windows 通知，都能显示。

HTTP 接口 (与 Discord 版完全一致，固件无需改动):
  GET /frame?since=<seq>  -> 有新帧返回 5624 字节 + X-Seq 头; 否则 204
  GET /preview            -> PNG 预览当前帧
  GET /health             -> 健康状态
  GET /recent             -> 最近 N 条通知 (调试)

启动:
  python winnotify.py
"""
import asyncio
import datetime
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time

from aiohttp import web

import config
import render_frame

# ---------- Windows 通知数据库 ----------
WPN_DIR = os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Notifications")
WPN_DB = os.path.join(WPN_DIR, "wpndatabase.db")

# ---------- 全局状态 ----------
seq = 0
last_seen_id = None          # 上次处理到的最大 Notification.Id
current_frame = None         # 当前帧 (bytes, 5624)
current_preview = None       # PNG bytes
current_text = ""            # 当前显示的文本 (调试)
recent = []                  # 最近通知列表 (调试)

# ---------- 过滤配置 ----------
# 这些系统/内部应用通知一般不值得显示在墨水屏上
IGNORE_APPS = {
    "Microsoft.Windows.InputSwitchToastHandler",
    "Microsoft.Windows.ParentalControls",
    "Windows.Defender",
    "Windows.System.AppInitiatedDownload",
    "Windows.System.Audio",
    "Windows.System.Continuum",
    "Windows.System.MiracastReceiver",
    "Windows.System.NearShareExperienceReceive",
    "Windows.System.ShareExperience",
}
# 只显示这些应用 (留空 = 全部)。例: {"WorkBuddy.WorkBuddy", "com.tencent.qq"}
WHITELIST_APPS = set()

POLL_INTERVAL = 2.0           # 轮询间隔(秒)
MAX_RECENT = 30


def _filetime_to_str(ft):
    try:
        dt = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ft // 10)
        # FILETIME 是 UTC，转本地时间
        return (dt + (datetime.datetime.now() - datetime.datetime.utcnow())).strftime("%H:%M")
    except Exception:
        return ""


def _read_db_snapshot():
    """一致性复制 db + wal + shm 到临时目录再读，避免锁冲突。"""
    tmp = os.path.join(tempfile.gettempdir(), "wpn_snapshot.db")
    for suffix in ("", "-wal", "-shm"):
        src = WPN_DB + suffix
        if os.path.exists(src):
            try:
                shutil.copyfile(src, tmp + suffix)
            except Exception:
                pass  # 文件正被写入，下一轮再试
    return tmp


def _decode_payload(payload):
    """通知 Payload 是 XML，编码可能是 UTF-8 或 UTF-16LE。"""
    if not payload:
        return ""
    for enc in ("utf-8", "utf-16-le", "utf-16"):
        try:
            s = payload.decode(enc)
            if "<" in s and ">" in s:
                # 去掉 UTF-16 BOM 残留
                return s.lstrip("\ufeff")
        except Exception:
            continue
    return payload.decode("utf-8", errors="ignore")


def _clean_text_node(t):
    """去掉 CDATA 包裹和内部标签，返回纯文本。"""
    s = t.strip()
    m = re.match(r"<!\[CDATA\[(.*?)\]\]>", s, re.S)
    if m:
        s = m.group(1)  # CDATA 内是纯文本，不要当标签处理
    else:
        s = re.sub(r"<[^>]+>", "", s)
    return s.strip()


def _extract_text(xml, app):
    """从 toast XML 中提取标题和正文，返回 (title, body)。"""
    # 所有 <text ...>...</text> 节点
    texts = re.findall(r"<text[^>]*>(.*?)</text>", xml, re.S | re.I)
    texts = [_clean_text_node(t) for t in texts]
    texts = [t for t in texts if t]
    if not texts:
        # 某些通知用 <title>/<desc> 或其他结构，兜底抓所有文本
        texts = [_clean_text_node(t)
                 for t in re.findall(r"<(?:title|desc|message)[^>]*>(.*?)</(?:title|desc|message)>", xml, re.S | re.I)]
    if not texts:
        return "", ""

    title = texts[0]
    body = " ".join(texts[1:]) if len(texts) > 1 else ""
    # badge 类型只有数字，跳过无明显文本的无意义通知
    if title.isdigit() and not body:
        return "", ""
    return title[:40], body[: config.MAX_CONTENT_LEN]


def _app_display_name(primary_id):
    """把 NotificationHandler.PrimaryId 转成简短的来源名。"""
    if not primary_id:
        return "通知"
    # 常见应用做友好映射
    friendly = {
        "WorkBuddy.WorkBuddy": "WorkBuddy",
        "com.tencent.qq": "QQ",
        "com.tencent.wechat": "微信",
        "Microsoft.Office.OUTLOOK.EXE.15": "Outlook",
    }
    if primary_id in friendly:
        return friendly[primary_id]
    # 取最后一段，去掉包名前缀
    name = primary_id.split("!")[-1].split(".")[-1]
    return name[:16] or primary_id[:16]


def poll_notifications():
    """轮询一次数据库，返回需要显示的新通知列表。"""
    global last_seen_id
    tmp = _read_db_snapshot()
    try:
        con = sqlite3.connect(tmp)
        # 首次运行：记录当前最大 Id，不回放历史通知
        row = con.execute("SELECT MAX(Id) FROM Notification").fetchone()
        max_id = row[0] if row and row[0] else 0
        if last_seen_id is None:
            last_seen_id = max_id
            con.close()
            return []

        q = """
            SELECT n.Id, h.PrimaryId, n.Type, n.PayloadType, n.ArrivalTime, n.Payload
            FROM Notification n
            LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
            WHERE n.Id > ?
            ORDER BY n.Id ASC
        """
        rows = con.execute(q, (last_seen_id,)).fetchall()
        con.close()
    except Exception as e:
        print(f"[DB] 读取失败: {e}")
        return []

    results = []
    for nid, primary, ntype, ptype, arrival, payload in rows:
        last_seen_id = nid
        if ntype and ntype.lower() == "badge":
            continue  # badge 只是角标数字，跳过
        if WHITELIST_APPS and primary not in WHITELIST_APPS:
            continue
        if primary in IGNORE_APPS:
            continue

        xml = _decode_payload(payload)
        title, body = _extract_text(xml, primary)
        if not title and not body:
            continue

        app = _app_display_name(primary)
        results.append({
            "id": nid,
            "app": app,
            "title": title,
            "body": body,
            "time": _filetime_to_str(arrival) if arrival else "",
        })
    return results


def build_frame(item):
    """渲染一条通知到墨水屏帧。"""
    global current_frame, current_preview, current_text, seq
    seq += 1
    app = item["app"]
    title = item["title"] or "通知"
    body = item["body"] or ""

    # 布局: #来源应用 / 标题 / 正文
    buf, img = render_frame.render(app, title, body)

    current_frame = buf
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    current_preview = bio.getvalue()
    current_text = f"{app}: {title} {body}"

    recent.insert(0, {"seq": seq, **item})
    del recent[MAX_RECENT:]

    print(f"[通知 #{seq}] {item.get('time', '')} [{app}] {title} | {body[:40]}")
    print(f"[渲染] 帧 {len(buf)} 字节")


async def poll_loop():
    """后台轮询任务。"""
    print(f"[监听] 启动，轮询间隔 {POLL_INTERVAL}s")
    print(f"[监听] 数据库: {WPN_DB}")
    print(f"[监听] 首次启动跳过历史通知；之后每有新通知即刻显示")
    while True:
        try:
            items = poll_notifications()
            for item in items:
                build_frame(item)
        except Exception as e:
            print(f"[监听] 异常: {e}")
        await asyncio.sleep(POLL_INTERVAL)


# ---------- HTTP 服务 (与 Discord 版一致) ----------
async def handle_frame(request):
    try:
        since = int(request.query.get("since", "0"))
    except ValueError:
        since = 0
    if current_frame is None or seq <= since:
        return web.Response(status=204)
    return web.Response(
        body=current_frame,
        status=200,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Seq": str(seq),
            "Cache-Control": "no-store",
        },
    )


async def handle_preview(request):
    if current_preview is None:
        return web.Response(text="no frame yet", status=404)
    return web.Response(body=current_preview, content_type="image/png")


async def handle_health(request):
    return web.json_response({
        "ok": True, "seq": seq, "has_frame": current_frame is not None,
        "text": current_text[:120], "last_seen_id": last_seen_id,
        "db": WPN_DB,
    })


async def handle_recent(request):
    return web.json_response(
        {"seq": seq, "recent": recent},
        dumps=lambda o: json.dumps(o, ensure_ascii=False),
    )


async def start_http():
    app = web.Application()
    app.router.add_get("/frame", handle_frame)
    app.router.add_get("/preview", handle_preview)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/recent", handle_recent)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, config.HTTP_HOST, config.HTTP_PORT)
    await site.start()
    print(f"[HTTP] 服务已启动: http://{config.HTTP_HOST}:{config.HTTP_PORT}")
    print(f"[HTTP] ESP32 轮询: http://<本机IP>:{config.HTTP_PORT}/frame?since=0")


async def main():
    if not os.path.exists(WPN_DB):
        print(f"[错误] 找不到通知数据库: {WPN_DB}")
        return
    await start_http()
    # 启动即渲染一个待机帧，让屏幕不是空的
    build_frame({"app": "Quote/0", "title": "通知栏已就绪", "body": "等待 Windows 通知..."})
    await poll_loop()


if __name__ == "__main__":
    asyncio.run(main())
