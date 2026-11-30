from PIL import Image, ImageDraw
import pytest

from sketch2life.infrastructure.story_video.layers.art import (
    clean_subject_mask, outlined_subject_mask, photo_paper_bounds, photo_subject_mask,
)


@pytest.mark.parametrize("colour", [(20, 160, 30), (235, 205, 0)])
def test_photographed_paper_and_coloured_subject(colour):
    image = Image.new("RGB", (200, 160), (70, 45, 25))
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 189, 149), fill="white")
    draw.rectangle((50, 45, 135, 120), fill=colour, outline="black", width=3)
    draw.ellipse((155, 15, 175, 35), fill="yellow")
    bounds = photo_paper_bounds(image)
    assert bounds[0] > 0 and bounds[1] > 0
    assert bounds[2] < image.width and bounds[3] < image.height
    region = image.crop(bounds)
    mask = clean_subject_mask(photo_subject_mask(region), bounds, image.size,
                              (4, 4, 15, 16), ((15, 1, 19, 5),), 20)
    assert mask.getpixel((90 - bounds[0], 80 - bounds[1])) == 255
    assert mask.getpixel((165 - bounds[0], 25 - bounds[1])) == 0


def test_subject_touching_paper_edge_is_not_discarded_as_a_thin_component():
    image = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(image).rectangle((0, 25, 65, 80), fill="green", outline="black", width=3)
    mask = clean_subject_mask(photo_subject_mask(image), (0, 0, 100, 100), image.size,
                              (0, 3, 15, 18), (), 20)
    assert mask.getpixel((10, 50)) == 255


@pytest.mark.parametrize("colour", ["saddlebrown", "royalblue"])
def test_outline_separates_connected_grass_and_distant_marks(colour):
    image = Image.new("RGB", (240, 180), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, 190, 130), fill=colour, outline="black", width=4)
    draw.line((80, 128, 80, 155), fill="black", width=5)
    draw.line((80, 155, 20, 155), fill="green", width=3)
    draw.ellipse((205, 10, 230, 35), fill="yellow")
    fallback = photo_subject_mask(image)
    mask = outlined_subject_mask(image, fallback)
    assert mask.getpixel((110, 80)) == 255
    assert mask.getpixel((80, 145)) == 255
    assert mask.getpixel((30, 155)) == 0
    assert mask.getpixel((215, 20)) == 0


def test_unoutlined_light_drawing_uses_fallback():
    image = Image.new("RGB", (100, 100), "white")
    ImageDraw.Draw(image).ellipse((15, 15, 85, 85), fill=(230, 180, 20))
    fallback = photo_subject_mask(image)
    assert outlined_subject_mask(image, fallback).tobytes() == fallback.tobytes()


def test_broken_back_outline_keeps_body_without_nearby_scenery():
    image = Image.new("RGB", (800, 450), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((180, 150, 610, 320), fill="saddlebrown", outline="black", width=4)
    draw.line((330, 151, 365, 151), fill="white", width=12)
    draw.line((260, 317, 260, 390), fill="black", width=5)
    draw.line((260, 390, 80, 390), fill="green", width=4)
    draw.ellipse((690, 20, 740, 70), fill="yellow")
    mask = outlined_subject_mask(image, photo_subject_mask(image))
    assert mask.getpixel((350, 170)) == 255
    assert mask.getpixel((260, 370)) == 255
    assert mask.getpixel((100, 390)) == 0
    assert mask.getpixel((710, 40)) == 0


def test_narrow_leg_gaps_remain_transparent():
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((120, 100, 670, 260), fill="saddlebrown", outline="black", width=5)
    draw.rectangle((180, 250, 240, 420), fill="saddlebrown", outline="black", width=5)
    draw.rectangle((275, 250, 335, 420), fill="saddlebrown", outline="black", width=5)
    draw.rectangle((500, 250, 560, 420), fill="saddlebrown", outline="black", width=5)
    draw.rectangle((595, 250, 655, 420), fill="saddlebrown", outline="black", width=5)
    mask = outlined_subject_mask(image, photo_subject_mask(image))
    assert mask.getpixel((400, 150)) == 255
    assert mask.getpixel((210, 350)) == 255
    assert mask.getpixel((257, 350)) == 0
    assert mask.getpixel((577, 350)) == 0
