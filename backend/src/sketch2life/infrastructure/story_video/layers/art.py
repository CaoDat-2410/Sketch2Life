"""The subject of a drawing as its own layer. Every pixel of it comes from the drawing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PIL import Image, ImageChops, ImageDraw, ImageFilter

_INK_DISTANCE: Final = 28  # how far from the paper colour a pixel must be to count as drawn
_MIN_SHARE: Final = 0.005  # less drawn area than this is no subject
_CLOSE_SIZE: Final = 7  # joins the gaps of a crayon outline before its inside is filled
_MARGIN: Final = 0.06  # of the subject's longer side, on every side of what a model is shown


@dataclass(frozen=True, slots=True)
class SubjectArt:
    image: Image.Image  # RGBA, cropped to the subject
    whole_card: bool = False  # no subject was found: the whole drawing is moved as one card
    paper: tuple[int, int, int] = (255, 255, 255)  # the colour the subject was drawn on


def _paper_colour(picture: Image.Image) -> tuple[int, int, int]:
    """The most common colour along the border."""

    width, height = picture.size
    edge = max(2, min(width, height) // 50)
    strips = (
        (0, 0, width, edge),
        (0, height - edge, width, height),
        (0, 0, edge, height),
        (width - edge, 0, width, height),
    )
    channels = []
    for band in range(3):
        values: list[int] = []
        for box in strips:
            histogram = picture.crop(box).getchannel(band).histogram()
            values = [a + b for a, b in zip(values or [0] * 256, histogram, strict=True)]
        half, seen = sum(values) / 2, 0
        for level, count in enumerate(values):
            seen += count
            if seen >= half:
                channels.append(level)
                break
    return channels[0], channels[1], channels[2]


def drawn_mask(drawing: Image.Image) -> Image.Image:
    """255 where something is drawn on the paper, the small gaps of crayon strokes joined."""

    picture = drawing.convert("RGB")
    difference = ImageChops.difference(
        picture, Image.new("RGB", picture.size, _paper_colour(picture))
    )
    red, green, blue = difference.split()
    ink = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    ink = ink.point(lambda value: 255 if value > _INK_DISTANCE else 0)
    return ink.filter(ImageFilter.MaxFilter(_CLOSE_SIZE)).filter(
        ImageFilter.MinFilter(_CLOSE_SIZE)
    )


def paper_mask(drawing: Image.Image) -> Image.Image:
    """255 where the subject is: drawn pixels and whatever a closed outline holds.

    The floor used when no segmentation mask exists; it expects a drawing on plain paper.
    """

    picture = drawing.convert("RGB")
    closed = drawn_mask(picture)
    framed = Image.new("L", (picture.width + 2, picture.height + 2), 0)
    framed.paste(closed, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)  # the paper reachable from outside
    filled = framed.crop((1, 1, picture.width + 1, picture.height + 1))
    return filled.point(lambda value: 0 if value == 128 else 255)


def photo_paper_bounds(drawing: Image.Image) -> tuple[int, int, int, int]:
    """Find a large light paper region in a photograph, conservatively falling back to the image."""
    from sketch2life.infrastructure.story_video.layers.cutout import components

    sample = drawing.convert("RGB")
    sample.thumbnail((400, 400))
    mask = Image.new("L", sample.size)
    mask.putdata([255 if min(pixel) >= 145 and max(pixel) - min(pixel) < 55 else 0
                  for pixel in sample.getdata()])
    mask = mask.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7))
    found = components(mask)
    if not found:
        return (0, 0, *drawing.size)
    largest = max(found, key=lambda part: part.area)
    if largest.area < sample.width * sample.height * 0.3:
        return (0, 0, *drawing.size)
    x1, y1, x2, y2 = largest.box
    return (round(x1 * drawing.width / sample.width), round(y1 * drawing.height / sample.height),
            round(x2 * drawing.width / sample.width), round(y2 * drawing.height / sample.height))


def photo_subject_mask(drawing: Image.Image) -> Image.Image:
    """Separate marks from slowly varying paper illumination before filling outlines."""
    picture = drawing.convert("RGB")
    background = picture.filter(ImageFilter.GaussianBlur(max(8, min(picture.size) // 25)))
    differences = ImageChops.difference(picture, background).split()
    contrast = ImageChops.lighter(ImageChops.lighter(*differences[:2]), differences[2])
    ink = contrast.point(lambda value: 255 if value > 40 else 0)
    ink = ink.filter(ImageFilter.MaxFilter(_CLOSE_SIZE)).filter(ImageFilter.MinFilter(_CLOSE_SIZE))
    framed = Image.new("L", (picture.width + 2, picture.height + 2), 0)
    framed.paste(ink, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)
    return framed.crop((1, 1, picture.width + 1, picture.height + 1)).point(
        lambda value: 0 if value == 128 else 255
    )


def outlined_subject_mask(drawing: Image.Image, fallback: Image.Image) -> Image.Image:
    """Prefer a substantial connected dark outline when it encloses a subject.

    Coloured or open drawings without a strong outline retain the existing fallback.
    """
    from sketch2life.infrastructure.story_video.layers.cutout import _labelled, _measured, _painted

    sample = drawing.convert("RGB")
    sample.thumbnail((800, 800))
    ink = Image.new("L", sample.size)
    ink.putdata([
        255 if (pixel[0] * 299 + pixel[1] * 587 + pixel[2] * 114 < 115_000
                and pixel[1] <= max(pixel[0], pixel[2]) * 1.2) else 0
        for pixel in sample.getdata()
    ])
    # Limit closing so nearby legs and paper edges do not become one shape.
    # Scale for small drawings, with a cap for large photographs.
    close = min(25, max(7, round(max(sample.size) * 0.03) | 1))
    ink = ink.filter(ImageFilter.MaxFilter(close)).filter(ImageFilter.MinFilter(close))
    framed = Image.new("L", (sample.width + 2, sample.height + 2))
    framed.paste(ink, (1, 1))
    ImageDraw.floodfill(framed, (0, 0), 128)
    filled = framed.crop((1, 1, sample.width + 1, sample.height + 1)).point(
        lambda value: 0 if value == 128 else 255
    )
    pieces = _labelled(filled)
    if not pieces:
        return fallback
    largest = max(pieces, key=lambda runs: _measured(runs).area)
    part = _measured(largest)
    fallback_area = sum(fallback.histogram()[128:]) * sample.width * sample.height / (
        fallback.width * fallback.height
    )
    if part.area < sample.width * sample.height * 0.05 or part.area < fallback_area * 0.35:
        return fallback
    return _painted(sample.size, largest).resize(drawing.size, Image.Resampling.NEAREST)


def clean_subject_mask(mask: Image.Image, crop: tuple[int, int, int, int],
                       size: tuple[int, int], main: tuple, secondary: tuple,
                       grid: int) -> Image.Image:
    """Remove secondary boxes outside the main box and slender border components."""
    from sketch2life.infrastructure.story_video.layers.cutout import _labelled, _measured, _painted

    result = mask.copy()
    remove = ImageDraw.Draw(result)
    main_px = tuple(round(v * size[i % 2] / grid) for i, v in enumerate(main))
    for box in secondary:
        x1, y1, x2, y2 = (round(v * size[i % 2] / grid) for i, v in enumerate(box))
        # Subtract only the parts of the secondary rectangle outside the main rectangle.
        for rect in ((x1, y1, x2, min(y2, main_px[1])),
                     (x1, max(y1, main_px[3]), x2, y2),
                     (x1, max(y1, main_px[1]), min(x2, main_px[0]), min(y2, main_px[3])),
                     (max(x1, main_px[2]), max(y1, main_px[1]), x2, min(y2, main_px[3]))):
            a, b, c, d = rect
            if c > a and d > b:
                remove.rectangle((a - crop[0], b - crop[1], c - crop[0] - 1, d - crop[1] - 1), fill=0)
    for runs in _labelled(result):
        part = _measured(runs)
        x1, y1, x2, y2 = part.box
        w, h = x2 - x1, y2 - y1
        if (x1 == 0 or y1 == 0 or x2 == result.width or y2 == result.height) and min(w, h) < max(w, h) * 0.12:
            result = ImageChops.subtract(result, _painted(result.size, runs))
    return result


def window_around(
    box: tuple[int, int, int, int] | None, size: tuple[int, int]
) -> tuple[int, int, int, int]:
    """The subject's box with a margin, inside the picture; the whole picture without a box."""

    width, height = size
    if box is None:
        return 0, 0, width, height
    margin = round(_MARGIN * max(box[2] - box[0], box[3] - box[1]))
    return (max(0, box[0] - margin), max(0, box[1] - margin),
            min(width, box[2] + margin), min(height, box[3] + margin))


def cut_subject(drawing: Image.Image, mask: Image.Image) -> SubjectArt:
    """The masked subject cropped to its own box, or the whole drawing when the mask holds nothing
    usable.
    """

    picture = drawing.convert("RGB")
    paper = _paper_colour(picture)
    mask = mask.convert("L")
    if mask.size != picture.size:
        mask = mask.resize(picture.size, Image.Resampling.NEAREST)
    box = mask.getbbox()
    drawn = sum(mask.histogram()[128:])
    if box is None or drawn < _MIN_SHARE * picture.width * picture.height:
        whole = picture.convert("RGBA")
        return SubjectArt(whole, whole_card=True, paper=paper)
    layer = picture.convert("RGBA")
    layer.putalpha(mask)
    return SubjectArt(layer.crop(box), paper=paper)


__all__ = ["SubjectArt", "cut_subject", "drawn_mask", "paper_mask", "window_around"]
