"""FEAT-099 P4: the words for the reviewed background set, one entry per place.

The places are those of ``layer_places.PLACES`` in the backend (a test keeps them equal). Pictures
painted from these words are drafts until a person approves each one.
"""

VARIANTS = 2
_FRAME = (
    "Full-frame crayon illustration to every edge, waxy strokes, a calm picture for a young child. "
    "Empty scenery with nothing alive: no people, no animals, no faces, no text, no letters. "
    "{scene} The middle of the picture is open and uncluttered. {ground}"
)
_GROUND = "Open flat ground fills the lower quarter, its far edge a straight quiet line."


def _words(scene: str, ground: str = _GROUND) -> str:
    return _FRAME.format(scene=scene, ground=ground)


PROMPTS = {
    "meadow": _words("A grassy meadow under a pale blue sky with soft white clouds and low far hills."),
    "road": _words(
        "A quiet town street under a pale blue sky with small simple houses far away.",
        "A wide empty grey road runs flat across the lower quarter.",
    ),
    "garden": _words("A flower garden with round green bushes far back under a pale blue sky."),
    "water": _words(
        "Calm clear blue water seen from the side with soft rays of light.",
        "A low sandy bottom with a few plants lies along the lower edge only.",
    ),
    "sky": _words(
        "A wide blue sky with a few soft white clouds.",
        "Only small clouds in the lower quarter, no land.",
    ),
    "night": _words("A deep blue night sky with small yellow stars and a round moon in one corner."),
    "room": _words(
        "A tidy warm room with a plain wall and one window to the side.",
        "A bare wooden floor fills the lower quarter, its far edge a straight line.",
    ),
    "forest": _words(
        "A gentle sunny forest with tall brown trunks and round green treetops far back."
    ),
    "farm": _words(
        "A farm yard under a pale blue sky with a wooden fence and a small red barn far away.",
        "Open flat straw-coloured ground fills the lower quarter, its far edge a straight line.",
    ),
    "pond": _words(
        "A still blue pond with lily pads and reeds under a pale blue sky.",
        "A flat grassy bank fills the lower quarter in front of the water.",
    ),
}

# FEAT-099 Rev 9: what is still missing from the reviewed library.
NEW_PLACES = ("forest", "farm", "pond")
_THING = (
    "A child's crayon drawing of {thing}, alone in the middle of plain white paper, waxy strokes "
    "and a thick dark outline, nothing else on the paper, no ground, no shadow, no faces, no text."
)
_THINGS = {
    "flower": "one flower with big pink petals, a yellow middle and a green stem with two leaves",
    "hive": "one golden beehive hanging from a short leafy branch",
    "branch": "one brown tree branch with green leaves, lying level",
    "tree": "one tree with a brown trunk and a round green crown",
    "nest": "one brown straw nest holding three small eggs",
    "house": "one small house with a red roof, a door and two windows",
    "rock": "one rounded grey rock",
    "bush": "one round green bush with a few red berries",
}
THING_PROMPTS = {name: _THING.format(thing=words) for name, words in _THINGS.items()}
