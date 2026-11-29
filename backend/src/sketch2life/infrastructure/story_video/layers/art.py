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
