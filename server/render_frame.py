"""
Render a Discord message into a 152x296 1bpp frame for the Quote/0 UC8251D panel.

The panel is physically mounted in a landscape device (130x40mm), so the
296-wide layout is drawn first, then rotated 90deg CCW to produce the final
152x296 frame (matching quote0-bad-apple's default rotate=Ccw).

Frame format: 5616 bytes, row-major, MSB-first, 1 = white, 0 = black.
"""
from PIL import Image, ImageDraw, ImageFont
import sys

W, H = 152, 296          # final panel framebuffer (portrait buffer)
LW, LH = 296, 152        # logical landscape layout

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyhbd.ttc",   # 微软雅黑 bold
    "C:/Windows/Fonts/simhei.ttf",   # 黑体
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
]

def font(size, bold=False):
    paths = FONT_CANDIDATES if bold else FONT_CANDIDATES[1:] + FONT_CANDIDATES[:1]
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()

def wrap(text, f, draw, maxw):
    """Greedy wrap that measures real pixel width (CJK friendly)."""
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        t = cur + ch
        if draw.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur); cur = ch
    if cur:
        lines.append(cur)
    return lines

def render(guild, author, content, out_png=None):
    img = Image.new("1", (LW, LH), 1)   # 1 = white
    d = ImageDraw.Draw(img)

    f_guild = font(20, bold=True)
    f_author = font(15)
    f_body = font(16)
    f_badge = font(12)
    f_time = font(12)

    # header band
    d.rectangle([0, 0, LW - 1, 26], fill=0)
    d.text((8, 3), "# " + guild, font=f_guild, fill=1)
    d.text((LW - 44, 7), "DISC", font=f_badge, fill=1)

    # author line
    d.text((8, 32), author, font=f_author, fill=0)
    d.line([8, 52, LW - 8, 52], fill=0, width=1)

    # body (wrapped) - leave room at bottom for footer
    lines = wrap(content, f_body, d, LW - 16)
    y = 60
    for ln in lines[:5]:            # max 5 lines fit
        d.text((8, y), ln, font=f_body, fill=0)
        y += 19
        if y > LH - 20:
            break

    # footer
    d.text((8, LH - 15), "Quote/0  |  Discord", font=f_time, fill=0)

    if out_png:
        img.save(out_png)
        img.rotate(90, expand=True).save(out_png.replace(".png", "_rot.png"))

    # Rotate 90 CCW to match panel orientation, then flatten to bytes
    rot = img.rotate(90, expand=True)   # 152x296
    assert rot.size == (W, H), rot.size
    px = rot.load()
    # Start all-white (1 = white), then clear bits where the image is black.
    # NOTE: bytearray(N) zero-fills; a pure "clear bit" pass would leave it
    # entirely black. Must initialize to 0xFF.
    buf = bytearray([0xFF] * ((W * H) // 8))
    for y in range(H):
        for x in range(W):
            if px[x, y] == 0:           # black -> bit 0
                buf[y * (W // 8) + (x // 8)] &= ~(1 << (7 - (x % 8)))
    return bytes(buf), rot

def to_c_array(buf, name="demo_frame"):
    lines = [f"static const uint8_t {name}[{len(buf)}] = {{"]
    for i in range(0, len(buf), 16):
        lines.append("  " + ", ".join(f"0x{b:02X}" for b in buf[i:i+16]) + ",")
    lines.append("};")
    return "\n".join(lines)

if __name__ == "__main__":
    guild = sys.argv[1] if len(sys.argv) > 1 else "公告通知"
    author = sys.argv[2] if len(sys.argv) > 2 else "张三"
    content = sys.argv[3] if len(sys.argv) > 3 else "服务器维护完成，现已恢复正常运行。如有问题请联系管理员。"
    buf, img = render(guild, author, content, "demo_preview.png")
    open("demo_frame.h", "w", encoding="utf-8").write(to_c_array(buf) + "\n")
    print(f"frame bytes: {len(buf)}")
    print("preview: demo_preview.png / demo_preview_rot.png")
    print("header: demo_frame.h")
