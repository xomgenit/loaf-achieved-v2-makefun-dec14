#!/usr/bin/env python3
"""Loaf Achieved: a flour-dusted kitchen robot hoists its first sourdough.

Pure-stdlib deterministic renderer. Draws at 2x with a span rasterizer,
box-downsamples to 1024x1024, writes /output/entry.png.
"""
import math
import os
import struct
import zlib

S = 2            # supersample factor
W = 1024 * S
H = 1024 * S
px = bytearray(W * H * 3)


def C(hexs):
    return (int(hexs[1:3], 16), int(hexs[3:5], 16), int(hexs[5:7], 16))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def span(y, x0, x1, col, alpha=255):
    if y < 0 or y >= H:
        return
    x0 = max(0, int(x0))
    x1 = min(W - 1, int(x1))
    if x1 < x0:
        return
    base = (y * W + x0) * 3
    n = x1 - x0 + 1
    if alpha >= 255:
        px[base:base + n * 3] = bytes(col) * n
    else:
        ia = 255 - alpha
        r, g, b = col
        for i in range(base, base + n * 3, 3):
            px[i] = (r * alpha + px[i] * ia) // 255
            px[i + 1] = (g * alpha + px[i + 1] * ia) // 255
            px[i + 2] = (b * alpha + px[i + 2] * ia) // 255


def poly(points, col, alpha=255):
    pts = [(x * S, y * S) for x, y in points]
    ys = [p[1] for p in pts]
    y0, y1 = max(0, int(min(ys))), min(H - 1, int(max(ys)))
    n = len(pts)
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            xa, ya = pts[i]
            xb, yb = pts[(i + 1) % n]
            if (ya <= yc < yb) or (yb <= yc < ya):
                xs.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            span(y, xs[i], xs[i + 1], col, alpha)


def rot(points, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for x, y in points]


def ellipse_pts(cx, cy, rx, ry, deg=0, seg=56):
    pts = [(cx + rx * math.cos(2 * math.pi * i / seg),
            cy + ry * math.sin(2 * math.pi * i / seg)) for i in range(seg)]
    return rot(pts, cx, cy, deg) if deg else pts


def ellipse(cx, cy, rx, ry, col, alpha=255, deg=0):
    poly(ellipse_pts(cx, cy, rx, ry, deg), col, alpha)


def ellipse_grad(cx, cy, rx, ry, c_left, c_right, deg=0, bands=64):
    """Ellipse with a left-to-right colour ramp (soft form shading)."""
    for i in range(bands):
        t0, t1 = i / bands, (i + 1) / bands
        # vertical slice of the ellipse between x fractions t0..t1
        xa = cx - rx + 2 * rx * t0
        xb = cx - rx + 2 * rx * t1
        col = mix(c_left, c_right, (t0 + t1) / 2)
        pts = []
        steps = 14
        for j in range(steps + 1):          # top edge xa->xb
            x = xa + (xb - xa) * j / steps
            k = max(0.0, 1 - ((x - cx) / rx) ** 2)
            pts.append((x, cy - ry * math.sqrt(k)))
        for j in range(steps, -1, -1):      # bottom edge xb->xa
            x = xa + (xb - xa) * j / steps
            k = max(0.0, 1 - ((x - cx) / rx) ** 2)
            pts.append((x, cy + ry * math.sqrt(k)))
        poly(rot(pts, cx, cy, deg) if deg else pts, col)


def rrect_pts(cx, cy, w, h, r, deg=0):
    pts = []
    for ccx, ccy, a0 in ((cx + w / 2 - r, cy - h / 2 + r, -90),
                         (cx + w / 2 - r, cy + h / 2 - r, 0),
                         (cx - w / 2 + r, cy + h / 2 - r, 90),
                         (cx - w / 2 + r, cy - h / 2 + r, 180)):
        for j in range(9):
            a = math.radians(a0 + j * 11.25)
            pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    return rot(pts, cx, cy, deg) if deg else pts


def capsule(x1, y1, x2, y2, w, col, alpha=255):
    a = math.atan2(y2 - y1, x2 - x1) + math.pi / 2
    dx, dy = math.cos(a) * w / 2, math.sin(a) * w / 2
    poly([(x1 + dx, y1 + dy), (x2 + dx, y2 + dy),
          (x2 - dx, y2 - dy), (x1 - dx, y1 - dy)], col, alpha)
    ellipse(x1, y1, w / 2, w / 2, col, alpha)
    ellipse(x2, y2, w / 2, w / 2, col, alpha)


def stroke(points, w, col, alpha=255, closed=False):
    pts = list(points) + ([points[0]] if closed else [])
    for i in range(len(pts) - 1):
        capsule(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w, col, alpha)


def arc_pts(cx, cy, rx, ry, a0, a1, seg=28):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / seg)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / seg)))
            for i in range(seg + 1)]


def blob(cx, cy, r, col, alpha=255, wob=0.22, seed=1.0, squash=1.0, deg=0):
    pts = []
    for i in range(44):
        a = 2 * math.pi * i / 44
        k = 1 + wob * math.sin(3 * a + seed) + wob * 0.6 * math.sin(5 * a + seed * 2.7)
        pts.append((cx + r * k * math.cos(a), cy + r * squash * k * math.sin(a)))
    poly(rot(pts, cx, cy, deg) if deg else pts, col, alpha)


def outlined(points, fill, line, lw=9):
    stroke(points, lw, line, closed=True)
    poly(points, fill)


def heart(cx, cy, s, col, alpha=255):
    ellipse(cx - s * 0.42, cy - s * 0.28, s * 0.46, s * 0.46, col, alpha)
    ellipse(cx + s * 0.42, cy - s * 0.28, s * 0.46, s * 0.46, col, alpha)
    poly([(cx - s * 0.82, cy - s * 0.05), (cx + s * 0.82, cy - s * 0.05),
          (cx, cy + s * 0.95)], col, alpha)


def handprint(cx, cy, s, deg, col, alpha=200):
    pts = [(cx, cy)]
    palm = ellipse_pts(cx, cy, s * 0.55, s * 0.65)
    poly(rot(palm, cx, cy, deg), col, alpha)
    for fx, fy, ln in ((-0.62, -0.75, 0.75), (-0.22, -1.0, 0.95),
                       (0.2, -1.0, 0.9), (0.6, -0.8, 0.7), (0.85, -0.1, 0.6)):
        x2, y2 = cx + fx * s, cy + fy * s * ln - s * 0.3
        p = rot([(cx + fx * s * 0.5, cy - s * 0.3), (x2, y2)], cx, cy, deg)
        capsule(p[0][0], p[0][1], p[1][0], p[1][1], s * 0.34, col, alpha)


def sparkle(cx, cy, s, col, alpha=255):
    poly([(cx, cy - s), (cx + s * 0.22, cy - s * 0.22), (cx + s, cy),
          (cx + s * 0.22, cy + s * 0.22), (cx, cy + s),
          (cx - s * 0.22, cy + s * 0.22), (cx - s, cy),
          (cx - s * 0.22, cy - s * 0.22)], col, alpha)


# palette
INK = C("#4a2c1a")        # soft dark-brown outline
WALL_T, WALL_B = C("#f9e7c8"), C("#f0c491")
FLOOR, FLOOR_D = C("#b06a3b"), C("#8a4f27")
TEAL_L, TEAL, TEAL_D = C("#7fd1c0"), C("#2fa8a0"), C("#1c6e6e")
CREAM = C("#fff6e3")
APRON, APRON_D = C("#f7ead0"), C("#e3cda3")
SAGE = C("#9db98a")
TERRA = C("#d96f45")
LOAF_L, LOAF, LOAF_D = C("#f2b95e"), C("#d98a34"), C("#9c5518")
FLOUR = C("#fffdf6")
AMBER = C("#ffb52e")
BLUSH = C("#f49a7d")
WOOD, WOOD_D = C("#c98d54"), C("#96622f")


def background():
    for y in range(1024):
        t = y / 1023
        col = mix(WALL_T, WALL_B, t) if y < 828 else mix(FLOOR, FLOOR_D, (y - 828) / 196)
        span(y * S, 0, W - 1, col)
        span(y * S + 1, 0, W - 1, col)
    # floor plank seams
    for i, yy in enumerate((862, 906, 956)):
        poly([(0, yy), (1024, yy - 6), (1024, yy - 2), (0, yy + 4)], FLOOR_D, 120)
    for xx in (150, 420, 700, 920):
        poly([(xx, 830), (xx - 46, 1024), (xx - 38, 1024), (xx + 8, 830)], FLOOR_D, 90)
    # warm window, left, arched
    win = [(70, 430), (70, 210)] + arc_pts(185, 210, 115, 115, 180, 360) + [(300, 430)]
    outlined(win, C("#ffe9b8"), WOOD_D, 12)
    ellipse(150, 235, 88, 88, C("#fff6d8"), 170)          # sun glow
    ellipse(150, 235, 46, 46, C("#fffdf0"), 220)
    stroke([(185, 100), (185, 430)], 10, WOOD_D)
    stroke([(74, 300), (296, 300)], 10, WOOD_D)
    poly([(52, 430), (318, 430), (330, 456), (40, 456)], WOOD)   # sill
    stroke([(52, 430), (318, 430), (330, 456), (40, 456)], 7, WOOD_D, closed=True)
    # little plant on the sill
    poly([(96, 430), (140, 430), (132, 392), (104, 392)], TERRA)
    for dx, dy, r in ((-16, -26, 17), (2, -40, 20), (20, -24, 16)):
        ellipse(118 + dx, 392 + dy, r, r * 0.8, SAGE)
    # light rays spilling right-down
    poly([(90, 150), (300, 150), (760, 700), (300, 760)], C("#fff2cf"), 46)
    poly([(90, 330), (300, 330), (700, 830), (240, 830)], C("#fff2cf"), 34)
    # shelf with jars, top right (kept small, uncluttered)
    poly([(742, 168), (972, 168), (972, 186), (742, 186)], WOOD)
    stroke([(742, 168), (972, 168), (972, 186), (742, 186)], 6, WOOD_D, closed=True)
    for jx, jw, jh, jc in ((790, 54, 74, C("#f3d9ae")), (862, 44, 58, C("#e8b07e")),
                           (922, 50, 84, C("#f7ead0"))):
        outlined(rrect_pts(jx, 168 - jh / 2, jw, jh, 12), jc, WOOD_D, 6)
        poly([(jx - jw / 2 - 3, 168 - jh), (jx + jw / 2 + 3, 168 - jh),
              (jx + jw / 2 + 3, 168 - jh + 14), (jx - jw / 2 - 3, 168 - jh + 14)], TERRA)
    # bunting across the top
    pts = [(330 + i * 34, 58 + 26 * math.sin(math.pi * i / 11)) for i in range(12)]
    stroke(pts, 5, WOOD_D)
    flag_cols = [TERRA, C("#f2b95e"), TEAL, SAGE]
    for i in range(11):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        poly([(x0 + 3, y0 + 2), (x1 - 3, y1 + 2), ((x0 + x1) / 2, (y0 + y1) / 2 + 44)],
             flag_cols[i % 4])
    # soft ground shadow pool
    ellipse(470, 918, 360, 52, C("#7c421e"), 110)
    ellipse(470, 912, 300, 40, C("#6e3a1a"), 90)


def flour_bag():
    # spilled puddle + footprints trailing toward the robot
    blob(238, 930, 105, FLOUR, 235, wob=0.3, seed=2.2, squash=0.3)
    blob(150, 942, 80, FLOUR, 220, wob=0.3, seed=5.1, squash=0.3)
    for fx, fy, d in ((330, 922, -18), (392, 938, 14), (300, 952, 10)):
        ellipse(fx, fy, 26, 13, FLOUR, 190, deg=d)
        for t in (-14, 0, 14):
            ellipse(fx + 24, fy + t * 0.55, 7, 6, FLOUR, 190)
    # tipped sack, leaning left, mouth open toward the spill
    sack = rrect_pts(138, 838, 158, 196, 42, deg=-16)
    outlined(sack, C("#e8cf9f"), INK, 9)
    inner = rrect_pts(138, 838, 158, 196, 42, deg=-16)
    poly(rot([(70, 800), (206, 800), (206, 850), (70, 850)], 138, 838, -16),
         C("#d9b87c"), 160)
    mouth = rot(ellipse_pts(138, 748, 66, 26), 138, 838, -16)
    outlined(mouth, FLOUR, INK, 8)
    blob(96, 742, 34, FLOUR, 240, wob=0.35, seed=3.3, squash=0.75)
    blob(178, 730, 26, FLOUR, 230, wob=0.35, seed=7.7, squash=0.8)
    # label with a wheat sprig
    lab = rot(ellipse_pts(138, 852, 46, 52), 138, 838, -16)
    outlined(lab, CREAM, TERRA, 7)
    stem = rot([(138, 888), (138, 824)], 138, 838, -16)
    stroke(stem, 6, C("#c98a2e"))
    for i in range(4):
        yy = 838 + i * 13
        for sgn in (-1, 1):
            leaf = rot(ellipse_pts(138 + sgn * 15, yy, 16, 8, deg=sgn * -38),
                       138, 838, -16)
            poly(leaf, C("#e0aa4e"))
    blob(120, 905, 40, FLOUR, 200, wob=0.3, seed=1.4, squash=0.6)


def robot():
    # arms first (shoulders tuck under the body), straining up to the board
    for pts in ([(248, 618), (392, 478), (588, 344)],
                [(472, 612), (648, 502), (812, 398)]):
        stroke(pts, 62, INK)
        stroke(pts, 46, TEAL)
        stroke([(x - 8, y - 8) for x, y in pts], 16, TEAL_L, 200)
    ellipse(588, 344, 34, 30, TEAL_D)     # mitten hands under the board
    ellipse(812, 398, 34, 30, TEAL_D)
    # legs: one planted, one kicked up behind in effort
    stroke([(312, 828), (302, 892)], 56, INK)
    stroke([(312, 828), (302, 892)], 42, TEAL_D)
    stroke([(424, 832), (492, 862), (500, 822)], 56, INK)
    stroke([(424, 832), (492, 862), (500, 822)], 42, TEAL_D)
    outlined(ellipse_pts(292, 910, 58, 26), TERRA, INK, 8)          # planted shoe
    poly([(238, 918), (348, 918), (348, 932), (238, 932)], C("#a34a28"))
    outlined(ellipse_pts(512, 806, 54, 25, deg=-38), TERRA, INK, 8)  # kicked shoe
    stroke(rot([(462, 820), (562, 820)], 512, 806, -38), 9, C("#a34a28"))
    # body
    stroke(ellipse_pts(360, 692, 152, 168), 10, INK, closed=True)
    ellipse_grad(360, 692, 147, 163, TEAL_L, TEAL_D)
    ellipse(282, 610, 52, 88, C("#bde8dc"), 120, deg=18)             # sheen
    # neck + kerchief
    poly([(322, 540), (398, 540), (398, 592), (322, 592)], TEAL_D)
    poly([(300, 566), (420, 566), (360, 640)], TERRA)
    stroke([(300, 566), (420, 566), (360, 640)], 8, INK, closed=True)
    ellipse(360, 572, 17, 15, C("#b34f2c"))
    # apron: bib + flared skirt
    apron = ([(278, 596), (442, 596)] +
             [(442 + 34 * math.sin(math.pi * i / 8), 596 + 238 * i / 8)
              for i in range(1, 9)] +
             arc_pts(360, 834, 116, 17, 0, 180) +
             [(278 - 34 * math.sin(math.pi * i / 8), 834 - 238 * i / 8)
              for i in range(1, 8)])
    stroke(apron, 9, INK, closed=True)
    poly(apron, APRON)
    poly([(278, 596), (330, 596), (318, 860), (252, 830)], C("#fffaf0"), 150)
    stroke([(292, 600), (262, 548)], 20, SAGE)                       # straps
    stroke([(428, 600), (458, 548)], 20, SAGE)
    stroke([(262, 660), (458, 660)], 10, APRON_D)                    # waist seam
    outlined(rrect_pts(360, 762, 118, 88, 18), C("#f2e2c2"), APRON_D, 7)
    heart(360, 758, 34, TERRA)
    handprint(296, 676, 34, -18, FLOUR, 215)                         # flour evidence
    handprint(438, 716, 27, 24, FLOUR, 200)
    blob(448, 640, 30, FLOUR, 170, wob=0.3, seed=8.8, squash=0.7)
    for dx, dy, r in ((-70, 40, 6), (58, 96, 5), (-30, 150, 7), (84, 20, 5)):
        ellipse(360 + dx, 640 + dy, r, r, FLOUR, 210)
    # head
    ellipse(198, 458, 36, 44, TEAL_D)                                # ear caps
    ellipse(522, 458, 36, 44, TEAL_D)
    ellipse(198, 458, 18, 24, TERRA)
    ellipse(522, 458, 18, 24, TERRA)
    stroke(ellipse_pts(360, 445, 162, 140), 10, INK, closed=True)
    ellipse_grad(360, 445, 157, 135, TEAL_L, TEAL_D)
    ellipse(272, 368, 62, 40, C("#c9efe4"), 130, deg=-24)            # sheen
    # antenna with a flour puff balanced on top
    stroke([(360, 312), (346, 252)], 13, INK)
    stroke([(360, 312), (346, 252)], 8, TEAL_D)
    ellipse(344, 240, 27, 27, AMBER)
    ellipse(344, 240, 27, 27, AMBER, 90)
    blob(344, 216, 34, FLOUR, 245, wob=0.32, seed=6.2, squash=0.72)
    blob(318, 232, 20, FLOUR, 230, wob=0.3, seed=2.9, squash=0.8)
    # cream face plate
    stroke(ellipse_pts(360, 458, 130, 110), 8, INK, closed=True)
    ellipse_grad(360, 458, 125, 105, C("#fffaf0"), C("#f6dfba"))
    # flour splats on the face (kept off the eyes)
    blob(272, 392, 46, FLOUR, 235, wob=0.34, seed=1.9, squash=0.62, deg=-16)
    blob(466, 522, 34, FLOUR, 225, wob=0.34, seed=5.5, squash=0.7)
    handprint(462, 386, 26, 22, FLOUR, 190)
    for dx, dy, r in ((-104, 66, 6), (96, -84, 5), (-58, -96, 7), (112, 30, 5)):
        ellipse(360 + dx, 458 + dy, r, r, FLOUR, 220)
    # the glowing eye (left) + proud squinting wink (right)
    ellipse(292, 440, 52, 52, AMBER, 70)
    ellipse(292, 440, 40, 40, AMBER, 110)
    outlined(ellipse_pts(292, 440, 33, 37), C("#ffcf5e"), INK, 8)
    ellipse(292, 446, 17, 21, C("#7a3c10"))
    ellipse(281, 428, 10, 13, FLOUR)
    ellipse(302, 456, 5, 6, FLOUR, 220)
    stroke(arc_pts(292, 404, 40, 26, 205, 335), 10, INK)             # raised brow
    stroke(arc_pts(432, 452, 36, 32, 185, 355), 13, INK)             # wink crescent
    stroke(arc_pts(432, 414, 38, 24, 210, 330), 10, INK)             # brow
    # blush + determined open smile
    ellipse(252, 502, 30, 17, BLUSH, 170, deg=-10)
    ellipse(474, 502, 30, 17, BLUSH, 170, deg=10)
    mouth = arc_pts(362, 498, 44, 40, 12, 168)
    poly(mouth + [(318, 506)], C("#8a3b22"))
    stroke(mouth, 9, INK)
    ellipse(362, 528, 24, 12, C("#e87a6a"))                          # tongue
    poly([(330, 504), (394, 504), (390, 518), (334, 518)], FLOUR)    # teeth


def board_and_loaf():
    # board, tilted so the loaf threatens to slide right
    board = rrect_pts(735, 368, 486, 50, 20, deg=13)
    stroke(board, 9, INK, closed=True)
    poly(board, WOOD)
    top = rot([(516, 348), (954, 348)], 735, 368, 13)
    stroke(top, 12, C("#e0aa6e"))
    for off in (-120, 30, 160):                                      # grain
        g = rot([(560 + off, 376), (900 + off, 376)], 735, 368, 13)
        stroke(g, 5, WOOD_D, 130)
    blob(640, 342, 44, FLOUR, 200, wob=0.3, seed=3.7, squash=0.32, deg=13)
    # the lopsided loaf: fat left, sagging right
    stroke(ellipse_pts(728, 272, 218, 96, deg=13), 10, INK, closed=True)
    ellipse_grad(728, 272, 213, 91, LOAF_L, LOAF_D, deg=13)
    ellipse(640, 222, 110, 42, C("#ffd98c"), 150, deg=10)            # crust sheen
    # scoring slashes, cream where the crust split
    for sx, sy, ln in ((630, 222, 66), (728, 240, 76), (822, 264, 62)):
        pts = [(sx + (ln * i / 12 - ln / 2),
                sy + (ln * i / 12 - ln / 2) * 0.55
                + 7 * math.sin(math.pi * i / 12)) for i in range(13)]
        stroke(pts, 19, C("#ffe9bd"))
        stroke([(x, y - 8) for x, y in pts], 6, LOAF_D, 150)
    # the sag: dough drooping over the board's right edge
    droop = ellipse_pts(918, 350, 62, 92, deg=16)
    stroke(droop, 9, INK, closed=True)
    ellipse_grad(918, 350, 57, 87, LOAF, LOAF_D, deg=16)
    blob(908, 438, 24, LOAF, 255, wob=0.2, seed=9.1, squash=1.3)   # drip tip
    stroke(arc_pts(918, 350, 57, 87, 25, 155), 7, INK)
    ellipse(898, 312, 20, 42, C("#f2b95e"), 160, deg=16)
    # fingertips gripping the board's front edge
    for hx, hy in ((588, 366), (812, 420)):
        for k in (-1, 0, 1):
            capsule(hx + k * 20, hy + 16, hx + k * 20 + 6, hy - 8, 17, TEAL_D)
    # falling crumbs + flour shake-off under the sag
    for cx, cy, r in ((952, 520, 9), (928, 572, 7), (966, 612, 6),
                      (906, 640, 8), (946, 690, 6), (890, 540, 5)):
        ellipse(cx, cy, r, r * 0.8, LOAF_D)
        ellipse(cx - r * 0.3, cy - r * 0.3, r * 0.45, r * 0.35, LOAF_L)
    for cx, cy, r in ((880, 500, 16), (852, 560, 12), (900, 610, 10)):
        blob(cx, cy, r, FLOUR, 170, wob=0.35, seed=cx / 90.0, squash=0.8)
    # steam curls
    for sx, ph in ((640, 0.0), (752, 2.1)):
        pts = [(sx + 16 * math.sin(ph + i * 0.6), 176 - i * 12) for i in range(7)]
        stroke(pts, 9, FLOUR, 130)
    sparkle(560, 150, 26, C("#ffcf5e"))
    sparkle(916, 196, 20, C("#ffcf5e"))
    sparkle(838, 116, 15, C("#ffe9a8"))


def foreground():
    # flour puffs drifting around the hero
    for cx, cy, r, a in ((196, 330, 40, 200), (150, 420, 30, 170),
                         (540, 210, 30, 180), (250, 640, 26, 150),
                         (560, 640, 24, 140), (120, 610, 34, 160)):
        for ox, oy, k in ((-0.55, 0.15, 0.62), (0.0, -0.25, 0.8), (0.55, 0.18, 0.6)):
            ellipse(cx + ox * r, cy + oy * r, r * k, r * k * 0.82, FLOUR, a)
    for cx, cy, r in ((300, 250, 6), (470, 190, 5), (180, 520, 6),
                      (620, 560, 5), (90, 300, 5), (700, 660, 6)):
        ellipse(cx, cy, r, r, FLOUR, 200)
    sparkle(238, 238, 17, C("#ffcf5e"), 230)
    sparkle(520, 470, 14, C("#ffe9a8"), 220)


def write_png(path):
    out = bytearray()
    for y in range(1024):
        out.append(0)
        r0 = (2 * y) * W * 3
        r1 = (2 * y + 1) * W * 3
        for x in range(1024):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            out.append((px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3]) >> 2)
            out.append((px[i0 + 1] + px[i0 + 4] + px[i1 + 1] + px[i1 + 4]) >> 2)
            out.append((px[i0 + 2] + px[i0 + 5] + px[i1 + 2] + px[i1 + 5]) >> 2)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", 1024, 1024, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(bytes(out), 9)) +
           chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


def main():
    background()
    flour_bag()
    robot()
    board_and_loaf()
    foreground()
    write_png("/output/entry.png")


if __name__ == "__main__":
    main()
