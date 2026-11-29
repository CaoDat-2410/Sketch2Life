"""The world behind the drawing: a painted default background and small effects, all repeatable."""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw


def default_background(size: tuple[int, int], seed: int = 7) -> Image.Image:
    """A plain sky and ground, used when preparation gave no painted background."""

    width, height = size
    fade = Image.linear_gradient("L").resize(size)
    sky = Image.composite(
        Image.new("RGB", size, (250, 248, 238)), Image.new("RGB", size, (200, 227, 246)), fade
    )
    draw = ImageDraw.Draw(sky)
    ground = round(height * 0.76)
    draw.rectangle((0, ground, width, height), fill=(176, 208, 134))
    jitter = random.Random(seed)
    for _ in range(width // 6):
        x, y = jitter.randrange(width), jitter.randrange(ground, height)
        reach = max(4, height // 60)
        draw.line(
            (x, y, x + jitter.randint(-3, 3), y - jitter.randint(reach // 2, reach)),
            fill=(126, 170, 92),
            width=2,
        )
    return sky


def draw_effect(
    draw: ImageDraw.ImageDraw, effect: str, seconds: float, size: tuple[int, int], strength: float
) -> None:
    """One frame of an effect. ``strength`` (0 to 1) thins it while a fact is being shown."""

    if effect == "none" or strength <= 0:
        return
    width, height = size
    unit = height / 720
    jitter = random.Random(effect)  # a text seed is stable between runs
    for index in range(round(26 * strength)):
        x0, y0, phase = jitter.random(), jitter.random(), jitter.random()
        age = (seconds * (0.12 + 0.1 * phase) + y0) % 1.0
        if effect == "rain":
            x, y = (
                (x0 * width - age * 80 * unit) % width,
                (y0 * height + seconds * 520 * unit) % height,
            )
            draw.line(
                (x, y, x - 5 * unit, y + 20 * unit),
                fill=(110, 150, 215),
                width=max(1, round(3 * unit)),
            )
        elif effect == "bubbles":
            x = x0 * width + 14 * unit * math.sin(seconds * 2 + index)
            y, r = (1 - age) * height, (6 + 12 * phase) * unit
            draw.ellipse(
                (x - r, y - r, x + r, y + r), outline=(90, 160, 215), width=max(1, round(2 * unit))
            )
        elif effect == "dust":
            x, y = (x0 * width - seconds * 90 * unit) % width, height * (0.77 - 0.07 * age)
            r = (4 + 14 * age) * unit
            shade = round(188 + 40 * age)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(shade + 12, shade, shade - 24))
        elif effect == "clouds":
            if index >= 5:
                break
            x = (x0 * width + seconds * (18 + 14 * phase) * unit) % (
                width + 200 * unit
            ) - 100 * unit
            y = (0.06 + 0.22 * y0) * height
            for dx, dy, r in ((-34, 6, 24), (0, -6, 34), (36, 6, 26)):
                draw.ellipse(
                    (
                        x + (dx - r) * unit,
                        y + (dy - r) * unit,
                        x + (dx + r) * unit,
                        y + (dy + r) * unit,
                    ),
                    fill=(255, 255, 255),
                )
        elif effect == "leaves":
            x = x0 * width + 34 * unit * math.sin(seconds * 1.5 + index)
            y = age * height * 0.82
            draw.ellipse(
                (x - 9 * unit, y - 5 * unit, x + 9 * unit, y + 5 * unit), fill=(112, 168, 70)
            )
        else:  # stars and sparkles twinkle in place
            x, y = x0 * width, y0 * height * (0.45 if effect == "stars" else 0.75)
            r = (3 + 9 * abs(math.sin(seconds * (1.5 + 2 * phase) + index))) * unit
            colour = (236, 180, 30) if effect == "stars" else (232, 130, 180)
            draw.line((x - r, y, x + r, y), fill=colour, width=max(1, round(3 * unit)))
            draw.line((x, y - r, x, y + r), fill=colour, width=max(1, round(3 * unit)))


__all__ = ["default_background", "draw_effect"]
