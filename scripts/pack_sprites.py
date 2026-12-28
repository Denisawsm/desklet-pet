"""Offline sprite-sheet generator/packer for desklet-pet (no GTK/GDK/GLib imports).

Modes:
  --placeholder (default when no strips exist in assets/sprites/):
      Procedurally renders the hand-crafted 32x32 pixel-art black fox sheet
      (`assets/sheets/fox.png`, 192x160 RGBA) and `assets/sheets/manifest.json`.
  strip-packing:
      When horizontal PNG strips exist in assets/sprites/<state>.png, packs
      them into atlas rows instead (preserving durations/loop/next metadata).
"""

from __future__ import annotations

import argparse
import json
import struct
import zlib
from pathlib import Path

BASE_W, BASE_H = 32, 32
DEFAULT_SCALE = 3

# Palette engineered for a crisp black fox that reads clearly on dark Hyprland themes
PALETTE: dict[str, tuple[int, int, int, int]] = {
    ".": (0, 0, 0, 0),            # transparent
    "K": (12, 14, 22, 255),       # deep obsidian outline
    "D": (26, 30, 44, 255),       # shadow charcoal fur
    "B": (44, 50, 70, 255),       # primary black-fox charcoal fur
    "H": (74, 84, 114, 255),      # slate fur highlight / volume
    "R": (122, 138, 172, 255),    # cool rim light (prevents vanishing on dark themes)
    "S": (176, 184, 208, 255),    # soft silver-grey transition
    "W": (236, 240, 248, 255),    # crisp cream-white fluff (tail tip, chest, cheeks, paw socks)
    "I": (178, 110, 136, 255),    # dusty-rose inner ear
    "i": (118, 68, 92, 255),      # shaded inner ear
    "E": (250, 192, 66, 255),     # warm amber-gold fox eye
    "e": (204, 130, 32, 255),     # lower amber eye shade
    "G": (255, 250, 224, 255),    # bright cream eye glint / sparkle
    "N": (14, 14, 22, 255),       # tiny dark fox nose
    "T": (234, 114, 142, 255),    # rosy happy blush / heart fill
    "t": (178, 70, 102, 255),     # heart shade
    "P": (255, 210, 222, 255),    # heart highlight
    "Z": (186, 214, 255, 255),    # sleepy Z bright
    "z": (118, 144, 204, 255),    # sleepy z dim
    "M": (146, 158, 186, 255),    # laptop aluminum lid
    "m": (72, 80, 106, 255),      # laptop chassis / hinge
    "C": (112, 240, 232, 255),    # glowing cyan screen / emblem / bounce light
    "c": (56, 148, 160, 255),     # softer cyan glow
    "A": (224, 138, 86, 255),     # cozy terracotta mug
    "a": (162, 86, 50, 255),      # mug shade
    "u": (248, 226, 192, 255),    # warm tea rim
    "s": (222, 232, 248, 185),    # translucent steam wisp
    "X": (6, 8, 14, 92),          # subtle grounded contact shadow
    "x": (6, 8, 14, 48),          # softer outer shadow taper
}

STATE_META = [
    ("idle",    [320, 260, 100, 110, 280, 260], True,  "idle"),
    ("sleep",   [480, 480, 480, 480],           True,  "sleep"),
    ("happy",   [110, 130, 180, 130, 110, 220], False, "idle"),
    ("working", [240, 240, 240, 240],           True,  "working"),
    ("resting", [420, 420, 420, 420],           True,  "resting"),
]


def _make_grid(rows: list[str]) -> list[list[str]]:
    assert len(rows) == BASE_H, f"Expected {BASE_H} rows, got {len(rows)}"
    out = []
    for y, r in enumerate(rows):
        assert len(r) == BASE_W, f"Row {y}: len={len(r)} != {BASE_W}"
        out.append(list(r))
    return out


def _blank() -> list[list[str]]:
    return [["." for _ in range(BASE_W)] for _ in range(BASE_H)]


def _copy_g(g: list[list[str]]) -> list[list[str]]:
    return [r[:] for r in g]


def _overlay(dst: list[list[str]], src: list[list[str]], dx: int = 0, dy: int = 0) -> list[list[str]]:
    out = _copy_g(dst)
    for y in range(BASE_H):
        for x in range(BASE_W):
            ch = src[y][x]
            if ch != ".":
                nx, ny = x + dx, y + dy
                if 0 <= nx < BASE_W and 0 <= ny < BASE_H:
                    out[ny][nx] = ch
    return out


def _set_px(g: list[list[str]], pts: list[tuple[int, int, str]]) -> list[list[str]]:
    out = _copy_g(g)
    for x, y, ch in pts:
        if 0 <= x < BASE_W and 0 <= y < BASE_H:
            out[y][x] = ch
    return out


def _sparse(row_dict: dict[int, tuple[int, str]]) -> list[list[str]]:
    g = _blank()
    for y, (x0, s) in row_dict.items():
        for i, ch in enumerate(s):
            if ch != ".":
                g[y][x0 + i] = ch
    return g


def _add_shadow(g: list[list[str]], x0: int = 4, x1: int = 25) -> list[list[str]]:
    out = _copy_g(g)
    out[29][x0] = "x"
    out[29][x1] = "x"
    for x in range(x0 + 1, x1):
        out[29][x] = "X"
    return out


def _build_parts():
    head = _make_grid([
        "................................",  # 00
        "................................",  # 01
        "................................",  # 02
        "...K..............K.............",  # 03
        "...KK............KK.............",  # 04
        "..KRRK..........KRRK............",  # 05
        "..KBiRK........KRiBK............",  # 06
        "..KBiiRK......KRiiBK............",  # 07
        "..KBIIRKKKKKKKKRIIBK............",  # 08
        "..KBIIRKRRRRRRKRIIBK............",  # 09
        "..KBHIIRBBHHBBRIIHBK............",  # 10
        "..KBBHRRBBHHBBRRHBBK............",  # 11
        "..KBBHBBBBHHBBBBHBBK............",  # 12
        ".KRBHHKKKBBBBKKKHHBRK...........",  # 13
        ".KBBBBGEEBBBBGEEBBBBK...........",  # 14
        "KRHBBBEEeBBBBEEeBBBHRK..........",  # 15
        "KWHHHBHSWWNNWWSHBHHHWK..........",  # 16
        "KSSWWBBSSWSSWSSBBWWSSK..........",  # 17
        ".KKSSWWBBSSSSBBWWSSKK...........",  # 18
        "...KKKSSWWWWWWSSKKK.............",  # 19
        "................................",  # 20
        "................................",  # 21
        "................................",  # 22
        "................................",  # 23
        "................................",  # 24
        "................................",  # 25
        "................................",  # 26
        "................................",  # 27
        "................................",  # 28
        "................................",  # 29
        "................................",  # 30
        "................................",  # 31
    ])
    for y in range(3, 20):
        for x in range(11):
            if y in (14, 15) and x in (6, 7, 8):
                continue
            head[y][21 - x] = head[y][x]

    body = _make_grid([
        "................................",  # 00
        "................................",  # 01
        "................................",  # 02
        "................................",  # 03
        "................................",  # 04
        "................................",  # 05
        "................................",  # 06
        "................................",  # 07
        "................................",  # 08
        "................................",  # 09
        "................................",  # 10
        "................................",  # 11
        "................................",  # 12
        "................................",  # 13
        "................................",  # 14
        "................................",  # 15
        "................................",  # 16
        "................................",  # 17
        "................................",  # 18
        "................................",  # 19
        ".....KDBSWWWWSBDK...............",  # 20
        "....KDBHSWWWWSHBDK..............",  # 21
        "....KDBBHSSSSHBBDK..............",  # 22
        "...KDBBBBHSSHBBBBDK.............",  # 23
        "...KDBBBBBBBBBBBBDK.............",  # 24
        "...KDBBDBBDDBBDBBDK.............",  # 25
        "...KDBKBBHKKHBBKBDK.............",  # 26
        "...KDBKSWWKKWWSKBDK.............",  # 27
        "....KKKKKKKKKKKKKK..............",  # 28
        "................................",  # 29
        "................................",  # 30
        "................................",  # 31
    ])
    for y in range(20, 29):
        for x in range(11):
            body[y][21 - x] = body[y][x]

    tail_mid = _sparse({
        11: (25, "KK"),
        12: (24, "KRWK"),
        13: (23, "KRWWWK"),
        14: (22, "KWWWWWK"),
        15: (22, "KSWWWWWK"),
        16: (22, "KSSWWSSK"),
        17: (22, "KRHSSBBK"),
        18: (21, "KBBHHHBBK"),
        19: (21, "KRBBBHHBK"),
        20: (20, "KBBBBHHBBK"),
        21: (20, "KRBBHHBBK"),
        22: (19, "KBBBBHHBBK"),
        23: (18, "KDBBBBBBBDDK"),
        24: (18, "DBBBBBBBBDDK"),
        25: (18, "DBBBBBBBDDK"),
        26: (18, "DBBBBBBDDK"),
        27: (18, "DDDDDDDDK"),
        28: (18, "KKKKKKKK"),
    })
    tail_right = _sparse({
        12: (26, "KK"),
        13: (25, "KRWK"),
        14: (24, "KRWWWK"),
        15: (23, "KWWWWWK"),
        16: (23, "KSWWWWWK"),
        17: (22, "KSSWWSSK"),
        18: (22, "KRHSSBBK"),
        19: (21, "KBBHHHBBK"),
        20: (21, "KRBBBHHBK"),
        21: (20, "KBBBBHHBBK"),
        22: (19, "KRBBHHBBBK"),
        23: (18, "KDBBBBBBBDDK"),
        24: (18, "DBBBBBBBBDDK"),
        25: (18, "DBBBBBBBDDK"),
        26: (18, "DBBBBBBDDK"),
        27: (18, "DDDDDDDDK"),
        28: (18, "KKKKKKKK"),
    })
    tail_left = _sparse({
        10: (24, "KK"),
        11: (23, "KRWK"),
        12: (22, "KRWWWK"),
        13: (21, "KWWWWWK"),
        14: (21, "KSWWWWWK"),
        15: (21, "KSSWWSSK"),
        16: (21, "KRHSSBBK"),
        17: (20, "KBBHHHBBK"),
        18: (20, "KRBBBHHBK"),
        19: (19, "KBBBBHHBBK"),
        20: (19, "KRBBHHBBK"),
        21: (19, "KBBBBHHBBK"),
        22: (19, "KBBBBHHBBK"),
        23: (18, "KDBBBBBBBDDK"),
        24: (18, "DBBBBBBBBDDK"),
        25: (18, "DBBBBBBBDDK"),
        26: (18, "DBBBBBBDDK"),
        27: (18, "DDDDDDDDK"),
        28: (18, "KKKKKKKK"),
    })
    return head, body, tail_mid, tail_right, tail_left


def _draw_z(g, x: int, y: int, ch: str = "Z", big: bool = True):
    if big:
        pts = [
            (x, y, ch), (x + 1, y, ch), (x + 2, y, ch), (x + 3, y, ch),
            (x + 2, y + 1, ch),
            (x + 1, y + 2, ch),
            (x, y + 3, ch), (x + 1, y + 3, ch), (x + 2, y + 3, ch), (x + 3, y + 3, ch),
        ]
    else:
        pts = [
            (x, y, ch), (x + 1, y, ch), (x + 2, y, ch),
            (x + 1, y + 1, ch),
            (x, y + 2, ch), (x + 1, y + 2, ch), (x + 2, y + 2, ch),
        ]
    return _set_px(g, pts)


def _draw_heart(g, cx: int, cy: int, big: bool = True):
    if big:
        pts = [
            (cx - 1, cy - 1, "T"), (cx + 1, cy - 1, "T"),
            (cx - 2, cy, "T"), (cx - 1, cy, "P"), (cx, cy, "T"), (cx + 1, cy, "T"), (cx + 2, cy, "t"),
            (cx - 1, cy + 1, "T"), (cx, cy + 1, "T"), (cx + 1, cy + 1, "t"),
            (cx, cy + 2, "t"),
        ]
    else:
        pts = [
            (cx - 1, cy, "T"), (cx + 1, cy, "T"),
            (cx - 1, cy + 1, "P"), (cx, cy + 1, "T"), (cx + 1, cy + 1, "t"),
            (cx, cy + 2, "t"),
        ]
    return _set_px(g, pts)


def build_states() -> dict[str, list[list[list[str]]]]:
    head, body, tail_mid, tail_right, tail_left = _build_parts()

    def sit(h, b, t, hdy=0, bdy=0, tdy=0):
        g = _blank()
        g = _overlay(g, t, 0, tdy)
        g = _overlay(g, b, 0, bdy)
        g = _overlay(g, h, 0, hdy)
        return _add_shadow(g, 4, 25)

    # Eyes & expression variants
    eyes_half = _set_px(head, [
        (6, 13, "B"), (7, 13, "B"), (8, 13, "B"), (13, 13, "B"), (14, 13, "B"), (15, 13, "B"),
        (6, 14, "K"), (7, 14, "K"), (8, 14, "K"), (13, 14, "K"), (14, 14, "K"), (15, 14, "K"),
        (6, 15, "E"), (7, 15, "e"), (8, 15, "e"), (13, 15, "E"), (14, 15, "e"), (15, 15, "e"),
    ])
    eyes_shut = _set_px(head, [
        (6, 13, "B"), (7, 13, "B"), (8, 13, "B"), (13, 13, "B"), (14, 13, "B"), (15, 13, "B"),
        (6, 14, "B"), (7, 14, "B"), (8, 14, "B"), (13, 14, "B"), (14, 14, "B"), (15, 14, "B"),
        (6, 15, "K"), (7, 15, "K"), (8, 15, "K"), (13, 15, "K"), (14, 15, "K"), (15, 15, "K"),
    ])
    # Warm golden-amber upturned ^ ^ eyes so the happy expression pops cleanly on dark themes!
    head_happy = _set_px(head, [
        (6, 13, "B"), (7, 13, "E"), (8, 13, "B"), (13, 13, "B"), (14, 13, "E"), (15, 13, "B"),
        (6, 14, "E"), (7, 14, "B"), (8, 14, "e"), (13, 14, "E"), (14, 14, "B"), (15, 14, "e"),
        (6, 15, "B"), (7, 15, "B"), (8, 15, "B"), (13, 15, "B"), (14, 15, "B"), (15, 15, "B"),
        (4, 16, "T"), (5, 16, "T"), (16, 16, "T"), (17, 16, "T"),
    ])
    ear_twitch = _set_px(head, [
        (18, 3, "."), (17, 4, "."), (18, 4, "K"), (19, 4, "K"),
        (19, 5, "R"), (20, 5, "K"),
    ])
    head_work = _set_px(head, [
        (6, 14, "E"), (7, 14, "E"), (8, 14, "C"),
        (13, 14, "E"), (14, 14, "E"), (15, 14, "C"),
        (6, 15, "E"), (7, 15, "e"), (8, 15, "e"),
        (13, 15, "E"), (14, 15, "e"), (15, 15, "e"),
        (9, 18, "c"), (12, 18, "c"),
    ])
    head_rest = _set_px(head, [
        (6, 13, "B"), (7, 13, "B"), (8, 13, "B"), (13, 13, "B"), (14, 13, "B"), (15, 13, "B"),
        (6, 14, "K"), (7, 14, "K"), (8, 14, "K"), (13, 14, "K"), (14, 14, "K"), (15, 14, "K"),
        (6, 15, "E"), (7, 15, "E"), (8, 15, "e"), (13, 15, "E"), (14, 15, "E"), (15, 15, "e"),
        (4, 16, "T"), (17, 16, "T"),
    ])

    # 1. IDLE (6f)
    idle = [
        sit(head, body, tail_mid, 0, 0, 0),
        sit(ear_twitch, body, tail_right, 0, 0, 0),
        sit(eyes_half, body, tail_right, 1, 0, 0),
        sit(eyes_shut, body, tail_mid, 1, 0, 0),
        sit(head, body, tail_left, 0, 0, 0),
        _set_px(sit(head, body, tail_mid, 0, 0, 0),
                [(6, 14, "G"), (7, 14, "G"), (13, 14, "G"), (14, 14, "G")]),
    ]

    # 2. SLEEP (4f): curled-up sleeping fox loaf + tail wrap + drifting Zzz
    sleep_base = _make_grid([
        "................................",  # 00
        "................................",  # 01
        "................................",  # 02
        "................................",  # 03
        "................................",  # 04
        "................................",  # 05
        "................................",  # 06
        "................................",  # 07
        "................................",  # 08
        "................................",  # 09
        "................................",  # 10
        "................................",  # 11
        "................................",  # 12
        "................................",  # 13
        ".......KK............KKKK.......",  # 14
        "......KRRK.........KKRRRRKK.....",  # 15
        ".....KBIIRKK.....KKRRBBBBHRK....",  # 16
        "....KBHIIIRRKKKKKRRBBBBBBHBRK...",  # 17
        "...KBBHHRRBBHHHHHBBBBBBBBBHBK...",  # 18
        "...KBBHBBBBBBBBBBBBBBBBBBBHBDK..",  # 19
        "..KBBBBBBBBBBBBBBBBBDDDBBBHBDDK.",  # 20
        "..KBBBBBBBBBBBBBBBBBBBBBBBHHBDK.",  # 21
        "..KBBBBBBBBBBBBBBBBBBBBBBBHHBDK.",  # 22
        "..KSWWBBBNNBBBWWSSWWSBBBBBHHBDK.",  # 23
        "..KSSWWBSSSSBWWSSWWWWSBBBBBDDDK.",  # 24
        "...KKSSWWWWWWWWSSWWWSBBBBBBDDK..",  # 25
        "....KSSWWWWWWWWWWWSHBBBBBBBDDK..",  # 26
        ".....KKKSSSSSWWSSSSDDDDDDDDK....",  # 27
        ".......KKKKKKKKKKKKKKKKKKKK.....",  # 28
        "......xXXXXXXXXXXXXXXXXXXXXx....",  # 29
        "................................",  # 30
        "................................",  # 31
    ])
    sleep_base = _set_px(sleep_base, [
        (5, 21, "K"), (6, 22, "K"), (7, 22, "K"), (8, 21, "K"),
        (11, 21, "K"), (12, 22, "K"), (13, 22, "K"), (14, 21, "K"),
        (18, 21, "D"), (18, 22, "D"),
        (18, 23, "W"), (19, 23, "W"), (20, 23, "S"),
        (17, 24, "W"), (18, 24, "W"), (19, 24, "W"), (20, 24, "W"), (21, 24, "S"),
        (17, 25, "W"), (18, 25, "W"), (19, 25, "W"), (20, 25, "S"),
        (16, 26, "W"), (17, 26, "W"), (18, 26, "S"), (19, 26, "H"),
    ])

    def sleep_breathe(rise: int):
        if rise == 0:
            return _copy_g(sleep_base)
        g = _copy_g(sleep_base)
        for y in range(14, 21):
            for x in range(15, 31):
                if sleep_base[y][x] != ".":
                    g[y - 1][x] = sleep_base[y][x]
                    if y == 20:
                        g[y][x] = "B" if sleep_base[y][x] not in (".", "K") else sleep_base[y][x]
        return g

    sleep = [
        _draw_z(sleep_base, 13, 8, "z", big=False),
        _draw_z(_draw_z(sleep_breathe(1), 14, 6, "z", big=False), 19, 4, "Z", big=True),
        _draw_z(sleep_breathe(1), 20, 3, "Z", big=True),
        _draw_z(sleep_base, 15, 7, "z", big=False),
    ]

    # 3. HAPPY (6f, non-looping -> idle)
    happy = [
        sit(head_happy, body, tail_left, 1, 0, 0),
        _draw_heart(sit(head_happy, body, tail_right, -2, -2, -2), 21, 5, big=False),
        _set_px(_draw_heart(sit(head_happy, body, tail_left, -3, -3, -3), 21, 3, big=True),
                [(1, 7, "G"), (27, 6, "G")]),
        _draw_heart(sit(head_happy, body, tail_right, -1, -1, -1), 22, 2, big=True),
        _set_px(sit(head_happy, body, tail_left, 1, 0, 0),
                [(1, 8, "G"), (24, 7, "G")]),
        sit(head_happy, body, tail_mid, 0, 0, 0),
    ]

    # 4. WORKING (4f): glowing mini laptop + cyan bounce + paw taps
    def add_laptop(g, frame: int):
        out = _copy_g(g)
        lid = {
            21: (5, "KKKKKKKKKKKK"),
            22: (5, "KMMMMMMMMMMK"),
            23: (5, "KMMCMMMCMMMK"),
            24: (5, "KMMMMMMMMMMK"),
            25: (5, "KmmmmmmmmmmK"),
            26: (4, "KmmmmmmmmmmmmK"),
            27: (4, "KKKKKKKKKKKKKK"),
        }
        for y, (x0, s) in lid.items():
            for i, ch in enumerate(s):
                out[y][x0 + i] = ch
        if frame % 2 == 0:
            return _set_px(out, [
                (10, 23, "C"), (11, 23, "C"), (8, 23, "M"), (12, 23, "M"),
                (9, 19, "c"), (10, 19, "c"), (11, 19, "c"), (12, 19, "c"),
                (8, 20, "C"), (13, 20, "C"),
                (7, 25, "W"), (14, 25, "S"),
            ])
        return _set_px(out, [
            (10, 23, "c"), (11, 23, "c"), (8, 23, "M"), (12, 23, "M"),
            (9, 20, "C"), (10, 20, "C"), (11, 20, "C"), (12, 20, "C"),
            (7, 25, "S"), (14, 25, "W"),
        ])

    working = [
        add_laptop(sit(head_work, body, tail_mid, 0, 0, 0), 0),
        add_laptop(sit(head_work, body, tail_right, 1, 0, 0), 1),
        add_laptop(sit(head_work, body, tail_mid, 0, 0, 0), 2),
        add_laptop(sit(head_work, body, tail_left, 0, 0, 0), 3),
    ]

    # 5. RESTING (4f): cozy steaming tea mug beside front paw
    def add_mug(g, phase: int):
        out = _copy_g(g)
        mug = {
            23: (0, "KKKK"),
            24: (0, "KuuK"),
            25: (0, "KAAK"),
            26: (0, "KAaK"),
            27: (0, "KaaK"),
            28: (0, "KKKK"),
            29: (0, "xXXX"),
        }
        for y, (x0, s) in mug.items():
            for i, ch in enumerate(s):
                out[y][x0 + i] = ch
        steam = [
            [(1, 21, "s"), (2, 20, "s")],
            [(2, 21, "s"), (1, 20, "s"), (0, 19, "s")],
            [(1, 22, "s"), (2, 21, "s"), (1, 20, "s")],
            [(0, 21, "s"), (1, 20, "s")],
        ]
        return _set_px(out, steam[phase % 4])

    resting = [
        add_mug(sit(head_rest, body, tail_mid, 1, 0, 0), 0),
        add_mug(sit(head_rest, body, tail_right, 1, 0, 0), 1),
        add_mug(sit(head_rest, body, tail_mid, 1, 0, 0), 2),
        add_mug(sit(head_rest, body, tail_left, 1, 0, 0), 3),
    ]

    return {
        "idle": idle,
        "sleep": sleep,
        "happy": happy,
        "working": working,
        "resting": resting,
    }


def _write_png_rgba(path: Path, width: int, height: int, rgba: bytes) -> None:
    """Pure-stdlib RGBA PNG writer (no Pillow required)."""
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        start = y * stride
        raw.extend(rgba[start : start + stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def write_placeholder_sheet(out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    states = build_states()
    max_frames = max(len(frames) for frames in states.values())
    width = BASE_W * max_frames
    height = BASE_H * len(STATE_META)

    rgba = bytearray(width * height * 4)
    manifest_states = {}

    for row_idx, (name, durations, loop, nxt) in enumerate(STATE_META):
        frames = states[name]
        manifest_states[name] = {
            "sheet": "fox.png",
            "row": row_idx,
            "frames": len(frames),
            "durations": durations,
            "loop": loop,
            "next": nxt,
        }
        for col_idx, grid in enumerate(frames):
            ox = col_idx * BASE_W
            oy = row_idx * BASE_H
            for y in range(BASE_H):
                row_chars = grid[y]
                for x in range(BASE_W):
                    r, g, b, a = PALETTE[row_chars[x]]
                    if a == 0:
                        continue
                    idx = ((oy + y) * width + (ox + x)) * 4
                    rgba[idx] = r
                    rgba[idx + 1] = g
                    rgba[idx + 2] = b
                    rgba[idx + 3] = a

    sheet_path = out_dir / "fox.png"
    manifest_path = out_dir / "manifest.json"
    _write_png_rgba(sheet_path, width, height, bytes(rgba))

    manifest = {
        "base_size": [BASE_W, BASE_H],
        "scale": DEFAULT_SCALE,
        "states": manifest_states,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return sheet_path, manifest_path


def pack_strips(sprites_dir: Path, out_dir: Path) -> tuple[Path, Path]:
    """Optional strip-packing mode using Pillow when assets/sprites/<state>.png exist."""
    from PIL import Image

    strips = {}
    for name, _, _, _ in STATE_META:
        p = sprites_dir / f"{name}.png"
        if p.exists():
            im = Image.open(p).convert("RGBA")
            if im.height != BASE_H or im.width % BASE_W != 0:
                raise ValueError(f"{p}: expected height {BASE_H} and width multiple of {BASE_W}, got {im.size}")
            strips[name] = im

    if not strips:
        return write_placeholder_sheet(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    max_frames = max(im.width // BASE_W for im in strips.values())
    sheet = Image.new("RGBA", (BASE_W * max_frames, BASE_H * len(strips)), (0, 0, 0, 0))
    manifest_states = {}

    row_idx = 0
    for name, durations, loop, nxt in STATE_META:
        if name not in strips:
            continue
        im = strips[name]
        n = im.width // BASE_W
        sheet.paste(im, (0, row_idx * BASE_H))
        durs = durations[:n] + [durations[-1]] * max(0, n - len(durations))
        manifest_states[name] = {
            "sheet": "fox.png",
            "row": row_idx,
            "frames": n,
            "durations": durs,
            "loop": loop,
            "next": nxt,
        }
        row_idx += 1

    sheet_path = out_dir / "fox.png"
    manifest_path = out_dir / "manifest.json"
    sheet.save(sheet_path)
    manifest = {
        "base_size": [BASE_W, BASE_H],
        "scale": DEFAULT_SCALE,
        "states": manifest_states,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return sheet_path, manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pack or generate desklet-pet sprite sheet.")
    parser.add_argument("--placeholder", action="store_true", help="Force procedural pixel-art black fox generation.")
    parser.add_argument("--sprites-dir", type=Path, default=Path("assets/sprites"))
    parser.add_argument("--out-dir", type=Path, default=Path("assets/sheets"))
    args = parser.parse_args(argv)

    if args.placeholder or not args.sprites_dir.exists():
        sheet_path, manifest_path = write_placeholder_sheet(args.out_dir)
    else:
        sheet_path, manifest_path = pack_strips(args.sprites_dir, args.out_dir)

    print(f"Wrote {sheet_path} and {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
