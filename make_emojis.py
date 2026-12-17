#!/usr/bin/env python3
"""
ZENITH animated emoji pack generator.

Draws every animated emoji (GIF) the bot uses - no downloads, no copyright problems - and writes:
    emoji_pack/<name>.gif|png   one file per emoji
    emoji_pack/manifest.json    unicode emoji -> emoji name map (read by bot.py)

bot.py uploads them as *Application Emojis* of your bot on first start (animated, usable everywhere
the bot talks - servers, DMs, buttons, embeds). Nothing to do by hand.

Usage:  python3 make_emojis.py [output_dir]      (needs Pillow:  pip install pillow)
"""
import json
import math
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W = 96            # final size (px)
SS = 4            # supersampling
B = W * SS        # working size
K = B / 100.0     # 0..100 coordinate system -> pixels
FRAMES = 16
FRAME_MS = 60
WHITE = (255, 255, 255, 255)
SOFT = (255, 255, 255, 215)

# ---------------------------------------------------------------- colours
PAL = {
    "green":  ((74, 222, 128), (22, 163, 74)),
    "red":    ((252, 100, 100), (205, 32, 48)),
    "amber":  ((252, 211, 77), (234, 138, 8)),
    "blue":   ((110, 175, 252), (37, 99, 235)),
    "purple": ((185, 150, 252), (115, 45, 220)),
    "cyan":   ((70, 220, 240), (8, 145, 178)),
    "gray":   ((160, 174, 192), (75, 88, 108)),
    "orange": ((253, 160, 80), (234, 88, 12)),
    "pink":   ((248, 130, 190), (196, 28, 100)),
    "gold":   ((253, 224, 71), (202, 145, 4)),
    "teal":   ((60, 220, 190), (13, 148, 136)),
    "navy":   ((90, 108, 140), (20, 30, 55)),
    "indigo": ((140, 140, 250), (67, 56, 202)),
}


def _font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
              "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def rot(pts, ang, c=(50, 50)):
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    return [(c[0] + (x - c[0]) * ca - (y - c[1]) * sa, c[1] + (x - c[0]) * sa + (y - c[1]) * ca) for x, y in pts]


class G:
    """Tiny drawing helper working in 0..100 units."""

    def __init__(self, d, c1, c2):
        self.d, self.c1, self.c2 = d, c1, c2
        self.dark = tuple(max(0, int(v * 0.55)) for v in c2) + (255,)

    def P(self, pts):
        return [(x * K, y * K) for x, y in pts]

    def line(self, pts, w=6, fill=WHITE, round_=True):
        p = self.P(pts)
        self.d.line(p, fill=fill, width=int(w * K), joint="curve")
        if round_:
            r = w * K / 2
            for x, y in (p[0], p[-1]):
                self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def poly(self, pts, fill=WHITE):
        self.d.polygon(self.P(pts), fill=fill)

    def circle(self, cx, cy, r, fill=WHITE, outline=None, w=0):
        self.d.ellipse(((cx - r) * K, (cy - r) * K, (cx + r) * K, (cy + r) * K),
                       fill=fill, outline=outline, width=int(w * K))

    def ring(self, cx, cy, r, w=5, fill=WHITE):
        self.circle(cx, cy, r, fill=None, outline=fill, w=w)

    def rect(self, x1, y1, x2, y2, r=0, fill=WHITE, outline=None, w=0):
        self.d.rounded_rectangle((x1 * K, y1 * K, x2 * K, y2 * K), radius=r * K, fill=fill,
                                 outline=outline, width=int(w * K))

    def arc(self, x1, y1, x2, y2, a0, a1, w=5, fill=WHITE):
        self.d.arc((x1 * K, y1 * K, x2 * K, y2 * K), a0, a1, fill=fill, width=int(w * K))

    def text(self, s, size=44, cx=50, cy=52, fill=WHITE):
        f = _font(int(size * K))
        bb = self.d.textbbox((0, 0), s, font=f)
        self.d.text((cx * K - (bb[0] + bb[2]) / 2, cy * K - (bb[1] + bb[3]) / 2), s, font=f, fill=fill)


# ---------------------------------------------------------------- glyphs  (g, t)  t = 0..1 loop
def g_check(g, t):
    p = min(1.0, t / 0.4)
    a, b, c = (27, 52), (44, 68), (74, 34)
    pts = [a]
    l1 = 1.0
    if p <= 0.5:
        q = p / 0.5
        pts.append((a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q))
    else:
        q = (p - 0.5) / 0.5
        pts += [b, (b[0] + (c[0] - b[0]) * q, b[1] + (c[1] - b[1]) * q)]
    g.line(pts, 11)


def g_cross(g, t):
    g.line([(32, 32), (68, 68)], 11)
    g.line([(68, 32), (32, 68)], 11)


def g_warn(g, t):
    g.line([(50, 26), (50, 55)], 12)
    g.circle(50, 71, 6.8)


def g_hourglass(g, t):
    s = min(1.0, t / 0.7)
    g.rect(27, 20, 73, 27, 3)
    g.rect(27, 73, 73, 80, 3)
    g.poly([(32, 27), (68, 27), (52, 50), (68, 73), (32, 73), (48, 50)], fill=(255, 255, 255, 70))
    yt = 27 + 23 * s
    w = lambda y: 18 * (50 - y) / 23
    if s < 1:
        g.poly([(50 - w(yt), yt), (50 + w(yt), yt), (50, 50)])
    yb = 73 - 23 * s
    w2 = lambda y: 18 * (y - 50) / 23
    if s > 0:
        g.poly([(50 - w2(yb), yb), (50 + w2(yb), yb), (68, 73), (32, 73)])
    if 0 < s < 1:
        g.line([(50, 50), (50, yb)], 2.5)


def g_box(g, t):
    g.poly([(50, 24), (75, 37), (50, 50), (25, 37)], fill=(255, 255, 255, 255))
    g.poly([(25, 37), (50, 50), (50, 77), (25, 64)], fill=(218, 226, 240, 255))
    g.poly([(50, 50), (75, 37), (75, 64), (50, 77)], fill=(238, 242, 250, 255))
    g.line([(38, 30), (63, 43)], 4, fill=g.dark)


def g_globe(g, t):
    g.ring(50, 50, 27, 5)
    wx = 27 * abs(math.cos(math.pi * t))
    if wx > 1.5:
        g.d.ellipse(((50 - wx) * K, 23 * K, (50 + wx) * K, 77 * K), outline=WHITE, width=int(4 * K))
    g.line([(23, 50), (77, 50)], 4, round_=False)
    g.line([(30, 36), (70, 36)], 3.5, round_=False)
    g.line([(30, 64), (70, 64)], 3.5, round_=False)


def g_monitor(g, t):
    g.rect(22, 26, 78, 64, 5, fill=None, outline=WHITE, w=5)
    g.line([(50, 64), (50, 73)], 5, round_=False)
    g.line([(36, 75), (64, 75)], 5)
    g.line([(33, 36), (42, 44), (33, 52)], 5)
    if t < 0.5:
        g.rect(47, 50, 60, 54, 1)


def g_trash(g, t):
    g.poly([(34, 42), (66, 42), (62, 78), (38, 78)])
    for x in (44, 50, 56):
        g.line([(x, 48), (x, 72)], 3, fill=g.dark, round_=False)
    ang = -28 * max(0.0, math.sin(2 * math.pi * t))
    lid = rot([(28, 36), (72, 36)], ang, (28, 36))
    g.line(lid, 6)
    g.line(rot([(44, 31), (56, 31)], ang, (28, 36)), 5)


def g_layers(g, t):
    for i, y in enumerate((28, 44, 60)):
        off = 5 * math.sin(2 * math.pi * (t + i * 0.18))
        g.rect(26 + off, y, 74 + off, y + 13, 4)
        g.circle(34 + off, y + 6.5, 2, fill=g.dark)


def g_docker(g, t):
    dy = 2.5 * math.sin(2 * math.pi * t)
    for r in range(2):
        for c in range(3 + (1 if r else 0) - (1 if r == 0 else 0)):
            pass
    xs = [30, 42, 54]
    for x in xs:
        g.rect(x, 34 + dy, x + 10, 43 + dy, 1.5)
    for x in (36, 48):
        g.rect(x, 24 + dy, x + 10, 33 + dy, 1.5)
    for x in xs + [66]:
        g.rect(x - 0, 44 + dy, x + 10, 53 + dy, 1.5)
    g.poly([(22, 56 + dy), (78, 56 + dy), (68, 74 + dy), (34, 74 + dy)])
    g.line([(66, 40 + dy), (76, 32 + dy), (80, 36 + dy)], 4)


def g_lock(g, t):
    lift = 5 * max(0.0, math.sin(2 * math.pi * t)) * 0 + 0
    g.arc(36, 22 + lift, 64, 56 + lift, 180, 360, 6)
    g.line([(36, 40 + lift), (36, 50)], 6, round_=False)
    g.line([(64, 40 + lift), (64, 50)], 6, round_=False)
    g.rect(29, 47, 71, 78, 6)
    g.circle(50, 60, 4.2, fill=g.dark)
    g.line([(50, 62), (50, 70)], 4, fill=g.dark)


def g_unlock(g, t):
    g.arc(32, 14, 60, 48, 180, 360, 6)
    g.line([(32, 32), (32, 48)], 6, round_=False)
    g.rect(29, 47, 71, 78, 6)
    g.circle(50, 60, 4.2, fill=g.dark)
    g.line([(50, 62), (50, 70)], 4, fill=g.dark)


def g_plug(g, t):
    dy = 5 * math.sin(2 * math.pi * t)
    g.rect(35, 42 + dy, 65, 66 + dy, 6)
    g.rect(41, 26 + dy, 46, 43 + dy, 1)
    g.rect(54, 26 + dy, 59, 43 + dy, 1)
    g.line([(50, 66 + dy), (50, 82)], 6)


def g_key(g, t):
    g.ring(36, 38, 13, 7)
    g.line([(46, 48), (74, 76)], 7)
    g.line([(62, 64), (70, 56)], 5)
    g.line([(69, 71), (77, 63)], 5)


def g_dot(g, t):
    g.ring(50, 50, 20, 5, fill=(255, 255, 255, 230))
    r = 9 + 3 * math.sin(2 * math.pi * t)
    g.circle(50, 50, r)


def g_broom(g, t):
    ang = 14 * math.sin(2 * math.pi * t)
    g.line(rot([(70, 22), (50, 52)], ang, (62, 30)), 6)
    g.poly(rot([(34, 58), (50, 48), (62, 58), (46, 78)], ang, (62, 30)))
    for p in ((42, 62), (48, 66), (54, 62)):
        g.line(rot([p, (p[0] - 3, p[1] + 9)], ang, (62, 30)), 2.5, fill=g.dark, round_=False)


def g_noentry(g, t):
    g.ring(50, 50, 28, 7)
    g.line([(34, 50), (66, 50)], 10)


def g_disk(g, t):
    g.rect(26, 24, 74, 76, 6)
    g.rect(36, 26, 62, 42, 2, fill=g.dark)
    g.rect(35, 54, 65, 76, 2, fill=g.dark)
    if t < 0.5:
        g.circle(66, 33, 2.6, fill=WHITE)
    g.rect(41, 59, 59, 62, 1, fill=SOFT)


def g_mail(g, t):
    g.rect(24, 32, 76, 68, 6)
    o = 3 * math.sin(2 * math.pi * t)
    g.line([(27, 36 - o), (50, 55 + o), (73, 36 - o)], 5, fill=g.dark)


def g_stopwatch(g, t):
    g.ring(50, 54, 23, 5.5)
    g.rect(44, 20, 56, 27, 2)
    g.line([(50, 27), (50, 31)], 4, round_=False)
    ang = 360 * t - 90
    g.line([(50, 54), (50 + 15 * math.cos(math.radians(ang)), 54 + 15 * math.sin(math.radians(ang)))], 5)
    g.circle(50, 54, 3)


def g_shield(g, t):
    g.poly([(50, 21), (74, 30), (72, 56), (50, 79), (28, 56), (26, 30)])
    p = min(1.0, t / 0.45)
    a, b, c = (38, 50), (47, 59), (63, 41)
    if p <= 0.5:
        q = p / 0.5
        pts = [a, (a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q)]
    else:
        q = (p - 0.5) / 0.5
        pts = [a, b, (b[0] + (c[0] - b[0]) * q, b[1] + (c[1] - b[1]) * q)]
    g.line(pts, 7, fill=g.dark)


def g_link(g, t):
    s = 3 * math.sin(2 * math.pi * t)
    g.rect(20 - s, 38, 56 - s, 62, 12, fill=None, outline=WHITE, w=6)
    g.rect(44 + s, 38, 80 + s, 62, 12, fill=None, outline=WHITE, w=6)


def g_gift(g, t):
    g.rect(28, 46, 72, 77, 3)
    g.rect(24, 38, 76, 49, 3)
    g.rect(46, 38, 54, 77, 0, fill=g.dark)
    g.ring(42, 30, 8, 4.5)
    g.ring(58, 30, 8, 4.5)


def _arrow_head(g, cx, cy, ang, size=10):
    a = math.radians(ang)
    tip = (cx + size * math.cos(a), cy + size * math.sin(a))
    l = (cx + size * 0.9 * math.cos(a + 2.2), cy + size * 0.9 * math.sin(a + 2.2))
    r = (cx + size * 0.9 * math.cos(a - 2.2), cy + size * 0.9 * math.sin(a - 2.2))
    g.poly([tip, l, r])


def g_refresh(g, t):
    g.arc(24, 24, 76, 76, 200, 340, 8)
    g.arc(24, 24, 76, 76, 20, 160, 8)
    _arrow_head(g, 50 + 26 * math.cos(math.radians(340)), 50 + 26 * math.sin(math.radians(340)), 340 + 90, 11)
    _arrow_head(g, 50 + 26 * math.cos(math.radians(160)), 50 + 26 * math.sin(math.radians(160)), 160 + 90, 11)


def g_crown(g, t):
    g.poly([(24, 66), (22, 34), (38, 50), (50, 26), (62, 50), (78, 34), (76, 66)])
    g.rect(24, 67, 76, 76, 3)
    for x in (22, 50, 78):
        g.circle(x, 34 if x != 50 else 26, 4)


def g_bolt(g, t):
    g.poly([(57, 18), (30, 55), (46, 55), (40, 82), (72, 42), (55, 42)])


def g_gamepad(g, t):
    g.rect(20, 36, 80, 68, 14)
    g.line([(34, 45), (34, 59)], 4.5, fill=g.dark)
    g.line([(27, 52), (41, 52)], 4.5, fill=g.dark)
    a = t < 0.5
    g.circle(62, 47, 3.4, fill=g.dark if a else SOFT)
    g.circle(69, 54, 3.4, fill=SOFT if a else g.dark)


def g_idcard(g, t):
    g.rect(22, 30, 78, 70, 6)
    g.circle(37, 46, 6.5, fill=g.dark)
    g.rect(29, 55, 45, 62, 3, fill=g.dark)
    for y in (42, 51, 60):
        g.line([(52, y), (70, y)], 3.5, fill=g.dark)


def g_wrench(g, t):
    g.line([(30, 70), (60, 40)], 10)
    g.circle(65, 35, 13)
    g.circle(71, 29, 6, fill=g.dark)
    g.line([(66, 34), (78, 22)], 7, fill=g.dark, round_=False)


def g_user(g, t):
    g.circle(50, 36, 13)
    g.d.ellipse((26 * K, 55 * K, 74 * K, 108 * K), fill=WHITE)


def g_users(g, t):
    g.circle(36, 36, 10)
    g.d.ellipse((17 * K, 52 * K, 55 * K, 100 * K), fill=SOFT)
    g.circle(60, 34, 12)
    g.d.ellipse((38 * K, 52 * K, 84 * K, 104 * K), fill=WHITE)


def g_gear(g, t):
    for i in range(8):
        a = i * 45
        g.poly(rot([(45, 22), (55, 22), (54, 34), (46, 34)], a))
    g.circle(50, 50, 21)
    g.circle(50, 50, 8, fill=g.dark)


def g_stop(g, t):
    pts = [(50 + 28 * math.cos(math.radians(22.5 + 45 * i)), 50 + 28 * math.sin(math.radians(22.5 + 45 * i))) for i in range(8)]
    g.poly(pts)
    g.rect(34, 44, 66, 56, 3, fill=g.dark)


def g_square(g, t):
    g.rect(30, 30, 70, 70, 7)


def g_down(g, t):
    dy = 4 * math.sin(2 * math.pi * t)
    g.rect(44, 22 + dy, 56, 50 + dy, 2)
    g.poly([(30, 48 + dy), (70, 48 + dy), (50, 70 + dy)])
    g.line([(28, 78), (72, 78)], 6)


def g_up(g, t):
    dy = -4 * math.sin(2 * math.pi * t)
    g.rect(44, 40 + dy, 56, 70 + dy, 2)
    g.poly([(30, 44 + dy), (70, 44 + dy), (50, 22 + dy)])
    g.line([(28, 80), (72, 80)], 6)


def g_chart(g, t):
    for i, (x, base) in enumerate(((26, 34), (44, 50), (62, 40))):
        h = base * (0.62 + 0.38 * math.sin(2 * math.pi * (t + i * 0.25)))
        g.rect(x, 74 - h, x + 13, 74, 2)
    g.line([(20, 77), (80, 77)], 4, round_=False)


def g_ping(g, t):
    g.circle(40, 44, 17)
    g.circle(40, 44, 11, fill=g.dark)
    g.line([(52, 56), (68, 76)], 9)
    by = 30 + 14 * abs(math.sin(math.pi * t))
    g.circle(70, by - 6, 5.5)


def g_flask(g, t):
    g.poly([(42, 22), (58, 22), (58, 44), (76, 74), (24, 74), (42, 44)])
    g.rect(38, 19, 62, 26, 2)
    for i in range(3):
        k = (t + i / 3) % 1
        g.circle(40 + i * 10 + 2 * math.sin(6 * k), 70 - 26 * k, 2.6 + (1 - k) * 2.2, fill=g.dark)


def g_toolbox(g, t):
    g.rect(22, 40, 78, 76, 6)
    g.arc(38, 24, 62, 48, 180, 360, 5)
    g.line([(22, 54), (78, 54)], 3, fill=g.dark, round_=False)
    g.rect(44, 50, 56, 60, 2, fill=g.dark)


def g_rocket(g, t):
    g.poly([(50, 16), (62, 38), (62, 64), (38, 64), (38, 38)])
    g.circle(50, 40, 6.5, fill=g.dark)
    g.poly([(38, 50), (26, 68), (38, 64)])
    g.poly([(62, 50), (74, 68), (62, 64)])
    fl = 10 + 7 * math.sin(2 * math.pi * t * 2)
    g.poly([(43, 66), (57, 66), (50, 66 + fl)], fill=(255, 200, 70, 255))


def g_signal(g, t):
    k = int(t * 4) % 4
    g.circle(50, 70, 5.5)
    for i, r in enumerate((16, 29, 42)):
        if i < k:
            g.arc(50 - r, 70 - r, 50 + r, 70 + r, 228, 312, 6)


def g_trophy(g, t):
    g.poly([(33, 22), (67, 22), (64, 46), (50, 58), (36, 46)])
    g.arc(21, 25, 43, 47, 90, 270, 5)
    g.arc(57, 25, 79, 47, 270, 450, 5)
    g.rect(45, 56, 55, 68, 1)
    g.rect(34, 68, 66, 77, 3)
    g.circle(50, 38, 6, fill=g.dark)


def g_doc(g, t):
    g.rect(30, 22, 70, 78, 5)
    n = int(t * 4) + 1
    for i, y in enumerate((34, 44, 54, 64)):
        if i < n:
            g.line([(37, y), (63 if i % 2 == 0 else 55, y)], 4, fill=g.dark)


def g_calendar(g, t):
    g.rect(24, 28, 76, 76, 6)
    g.rect(24, 28, 76, 44, 6, fill=g.dark)
    g.rect(35, 21, 41, 34, 2)
    g.rect(59, 21, 65, 34, 2)
    cur = int(t * 6) % 6
    for i in range(6):
        cx, cy = 34 + (i % 3) * 16, 54 + (i // 3) * 13
        g.rect(cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5, 1.5, fill=g.dark if i == cur else (110, 120, 140, 255))


def g_penguin(g, t):
    dark = (28, 32, 48, 255)
    g.d.ellipse((30 * K, 22 * K, 70 * K, 80 * K), fill=dark)
    g.d.ellipse((38 * K, 40 * K, 62 * K, 76 * K), fill=WHITE)
    g.circle(43, 36, 4.5)
    g.circle(57, 36, 4.5)
    g.circle(44, 36, 2, fill=dark)
    g.circle(56, 36, 2, fill=dark)
    g.poly([(44, 43), (56, 43), (50, 50)], fill=(255, 170, 40, 255))
    g.d.ellipse((30 * K, 74 * K, 48 * K, 82 * K), fill=(255, 170, 40, 255))
    g.d.ellipse((52 * K, 74 * K, 70 * K, 82 * K), fill=(255, 170, 40, 255))


def g_home(g, t):
    g.poly([(20, 50), (50, 22), (80, 50)])
    g.rect(30, 48, 70, 78, 2)
    g.rect(44, 58, 56, 78, 2, fill=g.dark)


def g_cloud(g, t):
    dx = 2.5 * math.sin(2 * math.pi * t)
    g.circle(36 + dx, 56, 13)
    g.circle(52 + dx, 46, 17)
    g.circle(67 + dx, 58, 12)
    g.rect(30 + dx, 56, 72 + dx, 70, 7)


def g_keyboard(g, t):
    g.rect(20, 34, 80, 68, 6)
    cur = int(t * 10) % 10
    i = 0
    for r, y in enumerate((42, 52, 60)):
        n = 5 if r < 2 else 1
        for c in range(n):
            x = 29 + c * 11 if r < 2 else 38
            w = 7 if r < 2 else 24
            g.rect(x, y - 3, x + w, y + 3, 1.5, fill=WHITE if i == cur else g.dark)
            i += 1


def g_play(g, t):
    g.poly([(36, 26), (74, 50), (36, 74)])


def g_pause(g, t):
    g.rect(32, 28, 44, 72, 3)
    g.rect(56, 28, 68, 72, 3)


def g_zzz(g, t):
    for i, (x, y, s) in enumerate(((26, 58, 12), (42, 42, 16), (60, 24, 20))):
        k = (t * 3 - i * 0.6) % 3 / 3
        a = int(255 * min(1, 0.25 + k))
        g.line([(x, y), (x + s, y), (x, y + s), (x + s, y + s)], 4.5, fill=(255, 255, 255, a))


def g_inf(g, t):
    pts = []
    for i in range(61):
        a = 2 * math.pi * i / 60
        dn = 1 + math.sin(a) ** 2
        pts.append((50 + 29 * math.cos(a) / dn, 50 + 29 * math.sin(a) * math.cos(a) / dn))
    g.line(pts, 7)
    a = 2 * math.pi * t
    dn = 1 + math.sin(a) ** 2
    g.circle(50 + 29 * math.cos(a) / dn, 50 + 29 * math.sin(a) * math.cos(a) / dn, 5, fill=g.dark)


def g_chip(g, t):
    g.rect(31, 31, 69, 69, 5)
    g.rect(41, 41, 59, 59, 2, fill=g.dark)
    for i, v in enumerate((38, 50, 62)):
        on = int(t * 6 + i) % 3 != 0
        a = WHITE if on else SOFT
        g.line([(v, 22), (v, 31)], 4, fill=a, round_=False)
        g.line([(v, 69), (v, 78)], 4, fill=a, round_=False)
        g.line([(22, v), (31, v)], 4, fill=a, round_=False)
        g.line([(69, v), (78, v)], 4, fill=a, round_=False)


def g_robot(g, t):
    g.line([(50, 34), (50, 24)], 4)
    g.circle(50, 21, 4.5)
    g.rect(26, 34, 74, 72, 10)
    h = 6 if (t % 0.5) > 0.06 else 1.5
    g.d.ellipse((34 * K, (50 - h) * K, 46 * K, (50 + h) * K), fill=g.dark)
    g.d.ellipse((54 * K, (50 - h) * K, 66 * K, (50 + h) * K), fill=g.dark)
    g.rect(38, 62, 62, 66, 2, fill=g.dark)


def g_image(g, t):
    g.rect(22, 28, 78, 72, 5, fill=None, outline=WHITE, w=5)
    g.circle(38, 42, 5.5 + 1.2 * math.sin(2 * math.pi * t))
    g.poly([(27, 68), (44, 50), (55, 61), (64, 52), (74, 68)])


def g_heartbeat(g, t):
    pts = [(18, 52), (34, 52), (41, 34), (50, 70), (58, 44), (63, 52), (82, 52)]
    n = max(2, int(len(pts) * min(1, t / 0.7 + 0.15)))
    g.line(pts[:n], 5.5)
    g.circle(*pts[n - 1], 5)


def g_chat(g, t):
    g.rect(22, 26, 78, 62, 12)
    g.poly([(32, 60), (30, 76), (48, 61)])
    for i in range(3):
        y = 44 - 4 * max(0, math.sin(2 * math.pi * (t - i * 0.12)))
        g.circle(36 + i * 14, y, 4, fill=g.dark)


def g_coin(g, t):
    w = 25 * abs(math.cos(2 * math.pi * t)) + 2
    g.d.ellipse(((50 - w) * K, 24 * K, (50 + w) * K, 76 * K), fill=WHITE)
    if w > 10:
        g.d.ellipse(((50 - w * 0.68) * K, 33 * K, (50 + w * 0.68) * K, 67 * K), outline=g.dark, width=int(3.2 * K))


def g_clock(g, t):
    g.ring(50, 52, 25, 6)
    a = 360 * t - 90
    g.line([(50, 52), (50 + 17 * math.cos(math.radians(a)), 52 + 17 * math.sin(math.radians(a)))], 5)
    a2 = (360 * t) / 12 - 90
    g.line([(50, 52), (50 + 11 * math.cos(math.radians(a2)), 52 + 11 * math.sin(math.radians(a2)))], 5)
    g.circle(50, 52, 3.2)


def g_alarm(g, t):
    g.circle(28, 28, 8)
    g.circle(72, 28, 8)
    g.circle(50, 54, 25)
    a = 360 * t - 90
    g.line([(50, 54), (50 + 16 * math.cos(math.radians(a)), 54 + 16 * math.sin(math.radians(a)))], 5, fill=g.dark)
    g.line([(50, 54), (50, 42)], 5, fill=g.dark)


def g_gem(g, t):
    g.poly([(26, 40), (38, 26), (62, 26), (74, 40), (50, 76)])
    g.line([(26, 40), (74, 40)], 3, fill=g.dark, round_=False)
    g.line([(38, 26), (44, 40), (50, 76), (56, 40), (62, 26)], 3, fill=g.dark, round_=False)
    k = (t * 1.0) % 1
    s = 4 + 5 * math.sin(math.pi * k)
    g.circle(36 + 22 * k, 34 + 10 * k, s, fill=(255, 255, 255, 255))


def g_cart(g, t):
    dx = 2.5 * math.sin(2 * math.pi * t)
    g.line([(20 + dx, 26), (30 + dx, 26), (38 + dx, 58), (68 + dx, 58), (74 + dx, 36), (33 + dx, 36)], 5)
    g.circle(42 + dx, 68, 5.5)
    g.circle(64 + dx, 68, 5.5)


def g_target(g, t):
    g.ring(50, 50, 29, 5)
    g.ring(50, 50, 18, 5)
    g.circle(50, 50, 6 + 2 * math.sin(2 * math.pi * t))


def g_tag(g, t):
    g.poly([(24, 24), (52, 24), (78, 50), (52, 76), (24, 50)])
    g.circle(38, 38, 5.5, fill=g.dark)


def g_search(g, t):
    a = 2 * math.pi * t
    ox, oy = 3 * math.cos(a), 3 * math.sin(a)
    g.ring(43 + ox, 43 + oy, 17, 7.5)
    g.line([(56 + ox, 56 + oy), (74 + ox, 74 + oy)], 9.5)


def g_party(g, t):
    g.poly([(26, 78), (40, 40), (62, 62)])
    cols = [(255, 220, 80, 255), (255, 110, 160, 255), (120, 230, 255, 255), WHITE]
    for i in range(10):
        k = (t + i / 10) % 1
        x = 44 + 26 * math.sin(i * 2.4) * k + 6
        y = 46 - 24 * math.sin(math.pi * k) + 22 * k * k
        g.rect(x - 2.2, y - 2.2, x + 2.2, y + 2.2, 1, fill=cols[i % 4])


def g_pencil(g, t):
    ang = 8 * math.sin(2 * math.pi * t) + 45
    g.poly(rot([(45, 20), (55, 20), (55, 62), (45, 62)], ang))
    g.poly(rot([(45, 63), (55, 63), (50, 76)], ang))
    g.poly(rot([(45, 20), (55, 20), (55, 28), (45, 28)], ang), fill=g.dark)


def g_arrowr(g, t):
    dx = 4 * math.sin(2 * math.pi * t)
    g.rect(24 + dx, 44, 56 + dx, 56, 3)
    g.poly([(52 + dx, 32), (78 + dx, 50), (52 + dx, 68)])


def g_siren(g, t):
    on = t < 0.5
    g.d.pieslice((32 * K, 28 * K, 68 * K, 64 * K), 180, 360, fill=WHITE if on else SOFT)
    g.rect(32, 46, 68, 66, 0, fill=WHITE if on else SOFT)
    g.rect(26, 66, 74, 76, 3)
    if on:
        for a in (-60, -30, 0, 30, 60):
            r = math.radians(a - 90)
            g.line([(50 + 30 * math.cos(r), 46 + 30 * math.sin(r)), (50 + 38 * math.cos(r), 46 + 38 * math.sin(r))], 3.2)


def g_star(g, t):
    pts = []
    for i in range(10):
        r = 29 if i % 2 == 0 else 12.5
        a = math.radians(-90 + 36 * i)
        pts.append((50 + r * math.cos(a), 52 + r * math.sin(a)))
    g.poly(pts)


def g_dice(g, t):
    g.rect(26, 26, 74, 74, 9)
    face = int(t * 6) % 6 + 1
    pos = {1: [(50, 50)], 2: [(38, 38), (62, 62)], 3: [(36, 36), (50, 50), (64, 64)],
           4: [(38, 38), (62, 38), (38, 62), (62, 62)], 5: [(36, 36), (64, 36), (50, 50), (36, 64), (64, 64)],
           6: [(38, 34), (62, 34), (38, 50), (62, 50), (38, 66), (62, 66)]}[face]
    for x, y in pos:
        g.circle(x, y, 4.6, fill=g.dark)


def g_folder(g, t):
    g.rect(22, 30, 46, 44, 4)
    g.rect(22, 38, 78, 74, 5)
    g.rect(22, 38, 78, 48, 3, fill=SOFT)


def g_plus(g, t):
    g.rect(44, 26, 56, 74, 3)
    g.rect(26, 44, 74, 56, 3)


def make_text(s, size):
    def fn(g, t):
        g.text(s, size)
    return fn


# ---------------------------------------------------------------- catalogue
#   name: (colour, glyph, animation, glow)
ICONS = {
    "check": ("green", g_check, "pulse", True),
    "cross": ("red", g_cross, "shake", True),
    "warn": ("amber", g_warn, "pulse", True),
    "hourglass": ("amber", g_hourglass, "flip", False),
    "box": ("orange", g_box, "bounce", False),
    "globe": ("blue", g_globe, "none", False),
    "monitor": ("indigo", g_monitor, "pulse", False),
    "trash": ("red", g_trash, "none", False),
    "layers": ("purple", g_layers, "none", False),
    "docker": ("blue", g_docker, "none", False),
    "lock": ("amber", g_lock, "pulse", False),
    "unlock": ("green", g_unlock, "pulse", False),
    "plug": ("teal", g_plug, "none", False),
    "key": ("gold", g_key, "wiggle", False),
    "dot_green": ("green", g_dot, "none", True),
    "dot_red": ("red", g_dot, "none", True),
    "dot_orange": ("orange", g_dot, "none", True),
    "dot_blue": ("blue", g_dot, "none", True),
    "dot_purple": ("purple", g_dot, "none", True),
    "broom": ("teal", g_broom, "none", False),
    "noentry": ("red", g_noentry, "pulse", True),
    "disk": ("cyan", g_disk, "bounce", False),
    "mail": ("blue", g_mail, "bounce", False),
    "stopwatch": ("cyan", g_stopwatch, "none", False),
    "clock": ("indigo", g_clock, "none", False),
    "alarm": ("orange", g_alarm, "shake", False),
    "shield": ("green", g_shield, "pulse", False),
    "link": ("blue", g_link, "none", False),
    "gift": ("pink", g_gift, "bounce", False),
    "refresh": ("cyan", g_refresh, "spin", False),
    "crown": ("gold", g_crown, "pulse", True),
    "bolt": ("amber", g_bolt, "pulse", True),
    "gamepad": ("purple", g_gamepad, "wiggle", False),
    "idcard": ("indigo", g_idcard, "sway", False),
    "wrench": ("gray", g_wrench, "wiggle", False),
    "user": ("blue", g_user, "pulse", False),
    "users": ("purple", g_users, "pulse", False),
    "gear": ("gray", g_gear, "spin", False),
    "stop": ("red", g_stop, "pulse", False),
    "square": ("red", g_square, "pulse", False),
    "down": ("green", g_down, "none", False),
    "up": ("green", g_up, "none", False),
    "chart": ("cyan", g_chart, "none", False),
    "ping": ("orange", g_ping, "none", False),
    "flask": ("purple", g_flask, "none", False),
    "toolbox": ("orange", g_toolbox, "bounce", False),
    "rocket": ("indigo", g_rocket, "shake", False),
    "signal": ("teal", g_signal, "none", False),
    "trophy": ("gold", g_trophy, "pulse", True),
    "doc": ("blue", g_doc, "none", False),
    "calendar": ("red", g_calendar, "none", False),
    "penguin": ("gold", g_penguin, "wiggle", False),
    "home": ("orange", g_home, "bounce", False),
    "cloud": ("cyan", g_cloud, "none", False),
    "keyboard": ("gray", g_keyboard, "none", False),
    "play": ("green", g_play, "pulse", False),
    "pause": ("amber", g_pause, "pulse", False),
    "zzz": ("indigo", g_zzz, "none", False),
    "infinity": ("purple", g_inf, "none", False),
    "chip": ("teal", g_chip, "none", False),
    "robot": ("cyan", g_robot, "bounce", False),
    "image": ("pink", g_image, "none", False),
    "heartbeat": ("red", g_heartbeat, "none", True),
    "chat": ("green", g_chat, "none", False),
    "coin": ("gold", g_coin, "none", False),
    "gem": ("cyan", g_gem, "pulse", False),
    "cart": ("green", g_cart, "none", False),
    "target": ("red", g_target, "none", False),
    "tag": ("teal", g_tag, "wiggle", False),
    "search": ("blue", g_search, "none", False),
    "party": ("pink", g_party, "none", False),
    "pencil": ("amber", g_pencil, "none", False),
    "arrowr": ("blue", g_arrowr, "none", False),
    "siren": ("red", g_siren, "none", True),
    "star": ("gold", g_star, "pulse", True),
    "dice": ("indigo", g_dice, "none", False),
    "folder": ("amber", g_folder, "bounce", False),
    "plus": ("blue", g_plus, "pulse", False),
    "py": ("blue", make_text("Py", 40), "pulse", False),
    "java": ("orange", make_text("Jv", 40), "pulse", False),
    "go": ("cyan", make_text("Go", 40), "pulse", False),
    "q": ("purple", make_text("?", 56), "wiggle", False),
}
for _n in range(1, 10):
    ICONS[f"num{_n}"] = ("indigo", make_text(str(_n), 58), "pulse", False)

# unicode emoji -> icon name
UNI = {
    "❌": "cross", "✅": "check", "✔": "check", "⚠": "warn", "⏳": "hourglass", "⌛": "hourglass", "📦": "box",
    "🌐": "globe", "🌍": "globe", "🌎": "globe", "🖥": "monitor", "💻": "monitor", "🗑": "trash", "🧱": "layers",
    "🧩": "layers", "🐳": "docker", "🔒": "lock", "🔐": "lock", "🔏": "lock", "🔓": "unlock", "🔌": "plug",
    "🔑": "key", "🟢": "dot_green", "🟩": "dot_green", "🔴": "dot_red", "🟥": "dot_red", "🟠": "dot_orange",
    "🟧": "dot_orange", "🟦": "dot_blue", "🔵": "dot_blue", "🟪": "dot_purple", "🟣": "dot_purple",
    "🧹": "broom", "⛔": "noentry", "🚫": "noentry", "💾": "disk", "💽": "disk", "💿": "disk", "🗄": "folder",
    "📁": "folder", "📂": "folder", "📨": "mail", "📩": "mail", "📭": "mail", "📬": "mail", "📧": "mail", "✉": "mail",
    "⏱": "stopwatch", "⏲": "stopwatch", "🕒": "clock", "🕐": "clock", "🕓": "clock", "⏰": "alarm", "🛡": "shield",
    "🔗": "link", "🎁": "gift", "🔄": "refresh", "🔁": "refresh", "🔀": "refresh", "♻": "refresh", "↪": "refresh",
    "🔃": "refresh", "👑": "crown", "⚡": "bolt", "🎮": "gamepad", "🆔": "idcard", "🛠": "wrench", "🔧": "wrench",
    "🔨": "wrench", "🧰": "toolbox", "👤": "user", "👥": "users", "🤝": "users", "🎭": "users", "⚙": "gear",
    "🛑": "stop", "⏹": "square", "⬆": "up", "⬇": "down", "📥": "down", "📤": "up", "📊": "chart", "📈": "chart",
    "📉": "chart", "🏓": "ping", "🧪": "flask", "🚀": "rocket", "📡": "signal", "🛜": "signal", "📶": "signal",
    "🏆": "trophy", "🥇": "trophy", "🥈": "trophy", "🥉": "trophy", "🏅": "trophy", "📜": "doc", "📋": "doc",
    "📝": "doc", "📒": "doc", "📚": "doc", "📖": "doc", "📄": "doc", "📅": "calendar", "📆": "calendar", "🐧": "penguin",
    "🏠": "home", "☁": "cloud", "⌨": "keyboard", "▶": "play", "⏸": "pause", "⏯": "play", "💤": "zzz", "♾": "infinity",
    "🤖": "robot", "🧠": "chip", "🧮": "chip", "🖼": "image", "📸": "image", "📷": "image", "🩺": "heartbeat",
    "💬": "chat", "👂": "chat", "🤔": "q", "❓": "q", "❔": "q", "🪙": "coin", "💰": "coin", "💎": "gem", "🛒": "cart",
    "🎯": "target", "🏷": "tag", "🔍": "search", "🔎": "search", "🎉": "party", "🎊": "party", "✏": "pencil",
    "👉": "arrowr", "🔚": "arrowr", "🚨": "siren", "🐍": "py", "☕": "java", "🐹": "go", "⭐": "star", "🌟": "star",
    "✨": "star", "➕": "plus", "🎲": "dice", "🎱": "dice", "🌡": "heartbeat", "🧾": "doc", "🔔": "alarm",
}


# ---------------------------------------------------------------- rendering
def _badge(c1, c2):
    grad = Image.linear_gradient("L").resize((B, B))
    top = Image.new("RGB", (B, B), c1)
    bot = Image.new("RGB", (B, B), c2)
    img = Image.composite(bot, top, grad).convert("RGBA")
    m = Image.new("L", (B, B), 0)
    r = 0.455 * B
    ImageDraw.Draw(m).ellipse((B / 2 - r, B / 2 - r, B / 2 + r, B / 2 + r), fill=255)
    img.putalpha(m)
    hl = Image.new("RGBA", (B, B), (0, 0, 0, 0))
    ImageDraw.Draw(hl).ellipse((B * 0.2, B * 0.07, B * 0.8, B * 0.5), fill=(255, 255, 255, 62))
    hl.putalpha(ImageChops.multiply(hl.getchannel("A"), m))
    img.alpha_composite(hl)
    return img, m


def _anim(layer, kind, t):
    if kind == "none":
        return layer
    if kind == "spin":
        return layer.rotate(-360 * t, resample=Image.BICUBIC, center=(B / 2, B / 2))
    if kind == "shake":
        a = 11 * math.sin(2 * math.pi * 3 * t) * (1 - t * 0.3)
        return layer.rotate(a, resample=Image.BICUBIC, center=(B / 2, B / 2))
    if kind == "wiggle":
        return layer.rotate(13 * math.sin(2 * math.pi * t), resample=Image.BICUBIC, center=(B / 2, B / 2))
    if kind == "flip":
        if t > 0.76:
            q = (t - 0.76) / 0.24
            q = q * q * (3 - 2 * q)
            return layer.rotate(180 * q, resample=Image.BICUBIC, center=(B / 2, B / 2))
        return layer
    if kind == "pulse":
        s = 1 + 0.09 * math.sin(2 * math.pi * t)
        n = int(B * s)
        r = layer.resize((n, n), Image.BICUBIC)
        out = Image.new("RGBA", (B, B), (0, 0, 0, 0))
        out.paste(r, ((B - n) // 2, (B - n) // 2))
        return out
    if kind == "bounce":
        dy = int(-abs(math.sin(math.pi * t)) * 0.085 * B)
        out = Image.new("RGBA", (B, B), (0, 0, 0, 0))
        out.paste(layer, (0, dy))
        return out
    if kind == "sway":
        dx = int(0.05 * B * math.sin(2 * math.pi * t))
        out = Image.new("RGBA", (B, B), (0, 0, 0, 0))
        out.paste(layer, (dx, 0))
        return out
    return layer


def render_gif(name, spec, n=FRAMES):
    colour, glyph, anim, glow = spec
    c1, c2 = PAL[colour]
    frames = []
    for i in range(n):
        t = i / n
        k = 0.5 + 0.5 * math.sin(2 * math.pi * t)
        lerp = (lambda c: tuple(int(v + (255 - v) * 0.22 * k) for v in c)) if glow else (lambda c: c)
        badge, mask = _badge(lerp(c1), lerp(c2))   # GIF has no soft alpha -> "glow" = breathing colour
        canvas = Image.new("RGBA", (B, B), (0, 0, 0, 0))
        canvas.alpha_composite(badge)
        layer = Image.new("RGBA", (B, B), (0, 0, 0, 0))
        glyph(G(ImageDraw.Draw(layer), c1, c2), t)
        layer = _anim(layer, anim, t)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        canvas.alpha_composite(layer)
        frames.append(canvas.resize((W, W), Image.LANCZOS))
    return frames


def save_gif(frames, path):
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=FRAME_MS, loop=0,
                   disposal=2, optimize=False)


def render_bar(kind):
    """Static progress-bar tile (png). full_g / full_y / full_r / empty."""
    s = 4
    im = Image.new("RGBA", (64 * s, 64 * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    box = (4 * s, 14 * s, 60 * s, 50 * s)
    if kind == "empty":
        d.rounded_rectangle(box, radius=9 * s, fill=(58, 62, 76, 255))
        d.rounded_rectangle((box[0], box[1], box[2], box[1] + 14 * s), radius=9 * s, fill=(66, 70, 86, 255))
        d.rounded_rectangle(box, radius=9 * s, outline=(40, 44, 56, 255), width=2 * s)
    else:
        c1, c2 = {"full_g": PAL["green"], "full_y": PAL["amber"], "full_r": PAL["red"]}[kind]
        grad = Image.linear_gradient("L").resize((64 * s, 64 * s))
        fill = Image.composite(Image.new("RGB", im.size, c2), Image.new("RGB", im.size, c1), grad).convert("RGBA")
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle(box, radius=9 * s, fill=255)
        fill.putalpha(m)
        im.alpha_composite(fill)
        hl = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(hl).rounded_rectangle((box[0] + 3 * s, box[1] + 2 * s, box[2] - 3 * s, box[1] + 12 * s),
                                             radius=5 * s, fill=(255, 255, 255, 70))
        im.alpha_composite(hl)
    return im.resize((64, 64), Image.LANCZOS)


def build(out="emoji_pack"):
    os.makedirs(out, exist_ok=True)
    files = {}
    for name, spec in ICONS.items():
        save_gif(render_gif(name, spec), os.path.join(out, f"zx_{name}.gif"))
        files[f"zx_{name}"] = f"zx_{name}.gif"
    for kind in ("full_g", "full_y", "full_r", "empty"):
        render_bar(kind).save(os.path.join(out, f"zx_bar_{kind}.png"))
        files[f"zx_bar_{kind}"] = f"zx_bar_{kind}.png"
    uni = {k: f"zx_{v}" for k, v in UNI.items()}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"files": files, "map": uni}, f, ensure_ascii=False, indent=1)
    return len(files)


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "emoji_pack")
    print(f"Generated {build(dest)} animated emojis -> {dest}")
