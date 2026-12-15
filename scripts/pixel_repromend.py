# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Animação em pixel art do ReproMend: um bug entra no módulo, o agente reproduz (RED),
conserta (GREEN, com lint/unit/contrato) e entrega o PR.

Gera docs/assets/repromend.gif (também usado no perfil do autor no GitHub). Precisa do
Pillow, que não é dependência do projeto:

    pip install pillow
    python scripts/pixel_repromend.py docs/assets/repromend.gif
"""

import sys
from pathlib import Path

from PIL import Image

W, H, SCALE = 128, 52, 5

BG = (13, 17, 23)
PANEL = (22, 27, 34)
BORDER = (48, 54, 61)
DIM = (72, 79, 88)
GREY = (139, 148, 158)
WHITE = (230, 237, 243)
BLUE = (121, 192, 255)
PURPLE = (210, 168, 255)
ORANGE = (255, 166, 87)
RED = (248, 81, 73)
DARKRED = (150, 44, 40)
GREEN = (63, 185, 80)
DARKGREEN = (24, 70, 36)
YELLOW = (227, 179, 65)
CYAN = (86, 212, 221)

FONT = {
    "R": ["11110", "10001", "11110", "10100", "10010"],
    "E": ["11111", "10000", "11110", "10000", "11111"],
    "P": ["11110", "10001", "11110", "10000", "10000"],
    "O": ["01110", "10001", "10001", "10001", "01110"],
    "M": ["10001", "11011", "10101", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001"],
    "D": ["11110", "10001", "10001", "10001", "11110"],
    "G": ["01111", "10000", "10011", "10001", "01111"],
    "!": ["00100", "00100", "00100", "00000", "00100"],
    " ": ["00000", "00000", "00000", "00000", "00000"],
}

# Linhas de código do módulo: (x, largura, cor) por linha.
CODE = [
    [(8, 6, PURPLE), (16, 14, BLUE), (32, 8, GREY)],
    [(12, 10, ORANGE), (24, 20, GREY)],
    [(12, 8, BLUE), (22, 12, GREY), (36, 10, PURPLE)],
    [(16, 18, GREY), (36, 6, ORANGE)],
    [(12, 6, PURPLE), (20, 16, BLUE)],
    [(8, 12, GREY), (22, 8, BLUE), (32, 14, GREY)],
]
LINE_Y = [13, 18, 23, 28, 33, 38]
BUG_LINE = 2

ROBOT = [
    "....A....",
    "....a....",
    ".BBBBBBB.",
    ".BVVVVVB.",
    ".BVeVeVB.",
    ".BBBBBBB.",
    "..BBBBB..",
    ".WBBcBBW.",
    "..BBBBB..",
]
ROBOT_COLORS = {"B": (201, 209, 217), "V": CYAN, "e": BG, "W": GREY, "c": GREEN, "a": GREY}


class Frame:
    def __init__(self) -> None:
        self.img = Image.new("RGB", (W, H), BG)
        self.px = self.img.load()

    def dot(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < W and 0 <= y < H:
            self.px[x, y] = color

    def rect(self, x: int, y: int, w: int, h: int, color: tuple[int, int, int]) -> None:
        for i in range(w):
            for j in range(h):
                self.dot(x + i, y + j, color)

    def frame_rect(self, x: int, y: int, w: int, h: int, color: tuple[int, int, int]) -> None:
        for i in range(w):
            self.dot(x + i, y, color)
            self.dot(x + i, y + h - 1, color)
        for j in range(h):
            self.dot(x, y + j, color)
            self.dot(x + w - 1, y + j, color)

    def text(self, x: int, y: int, s: str, color: tuple[int, int, int], size: int = 1) -> None:
        for ch in s:
            for r, row in enumerate(FONT[ch]):
                for c, bit in enumerate(row):
                    if bit == "1":
                        self.rect(x + c * size, y + r * size, size, size, color)
            x += 6 * size


def text_width(s: str, size: int = 1) -> int:
    return len(s) * 6 * size - size


def draw_scene(f: Frame, line_state: str, cursor_on: bool) -> None:
    f.text(6, 2, "REPROMEND", WHITE)
    f.rect(4, 9, 56, 37, PANEL)
    f.frame_rect(4, 9, 56, 37, BORDER)
    for i, (y, segments) in enumerate(zip(LINE_Y, CODE, strict=True)):
        for x, w, color in segments:
            if i == BUG_LINE and line_state == "red":
                color = DARKRED
            elif i == BUG_LINE and line_state == "green":
                color = GREEN
            f.rect(x, y, w, 2, color)
    if line_state == "red":
        f.frame_rect(6, LINE_Y[BUG_LINE] - 2, 52, 6, RED)
    if line_state == "green":
        f.frame_rect(6, LINE_Y[BUG_LINE] - 2, 52, 6, DARKGREEN)
    if cursor_on:
        f.rect(46, LINE_Y[4], 1, 2, WHITE)


def draw_bug(f: Frame, x: int, y: int, step: int) -> None:
    body = [".R.R.", "RRRRR", ".RRR."]
    legs = ["R.R.R", ".R.R."][step % 2]
    for r, row in enumerate([*body, legs]):
        for c, ch in enumerate(row):
            if ch == "R":
                f.dot(x + c, y + r, RED)
    f.dot(x + 1, y + 1, YELLOW)
    f.dot(x + 3, y + 1, YELLOW)


def draw_robot(f: Frame, x: int, y: int, step: int, blink: bool, legs_walk: bool) -> None:
    for r, row in enumerate(ROBOT):
        for c, ch in enumerate(row):
            if ch == ".":
                continue
            color = ROBOT_COLORS.get(ch, YELLOW)
            if ch == "A":
                color = YELLOW if blink else DIM
            f.dot(x + c, y + r, color)
    leg = (step % 2) if legs_walk else 0
    f.dot(x + 2 + leg, y + 9, GREY)
    f.dot(x + 6 - leg, y + 9, GREY)


def draw_wrench(f: Frame, x: int, y: int, up: bool) -> None:
    if up:
        points = [(x, y + 7), (x - 1, y + 6), (x - 2, y + 5), (x - 3, y + 4), (x - 4, y + 3)]
        head = (x - 5, y + 2)
    else:
        points = [(x, y + 7), (x - 1, y + 7), (x - 2, y + 7), (x - 3, y + 6), (x - 4, y + 6)]
        head = (x - 5, y + 5)
    for p in points:
        f.dot(*p, GREY)
    hx, hy = head
    for dx, dy in [(0, 0), (-1, 0), (0, -1), (-1, 1)]:
        f.dot(hx + dx, hy + dy, YELLOW)


def draw_checks(f: Frame, lit: int) -> None:
    for i in range(3):
        x = 76 + i * 15
        color = GREEN if i < lit else BORDER
        f.frame_rect(x, 42, 11, 7, color)
        if i < lit:
            for dx, dy in [(3, 45), (4, 46), (5, 45), (6, 44), (7, 43)]:
                f.dot(x + dx - 0, dy, GREEN)


def draw_status(f: Frame, label: str, color: tuple[int, int, int]) -> None:
    x = 95 - text_width(label, 2) // 2
    f.text(x, 10, label, color, size=2)


def draw_pr(f: Frame, x: int, y: int) -> None:
    # Envelope do Pull Request.
    f.rect(x, y, 11, 7, WHITE)
    for i in range(6):
        f.dot(x + i, y + i * 3 // 5, GREY)
        f.dot(x + 10 - i, y + i * 3 // 5, GREY)
    f.dot(x + 5, y + 5, GREEN)


def build() -> list[tuple[Image.Image, int]]:
    frames: list[tuple[Image.Image, int]] = []
    robot_home, robot_work = 106, 44
    bug_y = LINE_Y[BUG_LINE] - 1

    def add(duration: int = 110, **kw: object) -> None:
        f = Frame()
        t = len(frames)
        draw_scene(f, kw.get("line", "normal"), cursor_on=(t // 3) % 2 == 0)
        draw_checks(f, int(kw.get("checks", 0)))
        if "status" in kw:
            status, color = kw["status"]
            draw_status(f, status, color)
        if "bug_x" in kw:
            draw_bug(f, kw["bug_x"], bug_y, t)
        if kw.get("alert"):
            f.text(int(kw["bug_x"]) + 1, bug_y - 7, "!", YELLOW)
        if kw.get("sparks"):
            bx = int(kw["bug_x"])
            for dx, dy in (
                [(-2, -2), (6, -1), (2, -3), (7, 3)] if t % 2 else [(-1, 3), (5, -3), (3, 5)]
            ):
                f.dot(bx + dx, bug_y + dy, YELLOW)
        rx = int(kw.get("robot_x", robot_home))
        ry = int(kw.get("robot_y", 26))
        draw_robot(f, rx, ry, t, blink=t % 4 < 2, legs_walk=bool(kw.get("walking")))
        if "wrench" in kw:
            draw_wrench(f, rx, ry, up=bool(kw["wrench"]))
        if "pr" in kw:
            draw_pr(f, *kw["pr"])
        frames.append((f.img, duration))

    for _ in range(4):
        add()
    for bx in range(-5, 34, 3):  # o bug entra pela esquerda até a linha
        add(bug_x=max(bx, -5), walking=False)
    for i in range(4):  # a linha fica vermelha: erro em produção
        add(bug_x=34, line="red", alert=i % 2 == 0)
    for rx in range(robot_home, robot_work - 1, -6):  # o agente vai até o módulo
        add(bug_x=34, line="red", robot_x=rx, walking=True)
    for i in range(6):  # RED: o teste reproduz o erro
        add(
            bug_x=34, line="red", robot_x=robot_work, status=("RED", RED if i % 2 == 0 else DARKRED)
        )
    for i in range(6):  # conserto
        add(
            bug_x=34,
            line="red",
            robot_x=robot_work,
            wrench=i % 2 == 0,
            sparks=True,
            status=("RED", RED),
        )
    add(line="green", robot_x=robot_work, status=("GREEN", GREEN))
    for lit in (1, 2, 3):  # lint, unit, contrato
        add(line="green", robot_x=robot_work, status=("GREEN", GREEN), checks=lit, duration=220)
    for i, (px, py) in enumerate([(56, 30), (66, 29), (78, 30), (90, 29), (102, 30), (116, 29)]):
        add(
            line="green",
            robot_x=robot_work,
            robot_y=26 - (i % 2),
            checks=3,
            status=("PR", WHITE),
            pr=(px, py),
        )
    for _ in range(5):
        add(line="green", robot_x=robot_work, checks=3, status=("PR", WHITE), duration=160)
    for rx in range(robot_work, robot_home + 1, 8):  # volta para o posto
        add(robot_x=rx, walking=True)
    add(duration=600)
    return frames


def main() -> None:
    out = Path(sys.argv[1])
    frames = build()
    big = [img.resize((W * SCALE, H * SCALE), Image.NEAREST) for img, _ in frames]
    big[0].save(
        out,
        save_all=True,
        append_images=big[1:],
        duration=[d for _, d in frames],
        loop=0,
        optimize=True,
        disposal=1,
    )
    print(out, len(frames), "quadros", out.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
