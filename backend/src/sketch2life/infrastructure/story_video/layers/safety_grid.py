"""Build bounded review images from the backgrounds and props used by Layers."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Sequence

from PIL import Image

from sketch2life.application.video_pipeline.ports import VideoPipelineError

_CELL = (384, 216)
_COLUMNS = 4
_MAX_TILES = 16


def check_asset_grid(assets: Sequence[Image.Image], check: Callable[[bytes], str]) -> None:
    if not assets:
        raise VideoPipelineError("G3_UNKNOWN")
    unique = []
    seen = set()
    for asset in assets:
        picture = asset.convert("RGBA")
        key = (picture.size, hashlib.sha256(picture.tobytes()).digest())
        if key not in seen:
            seen.add(key)
            unique.append(picture)

    for start in range(0, len(unique), _MAX_TILES):
        batch = unique[start:start + _MAX_TILES]
        columns = min(_COLUMNS, len(batch))
        rows = (len(batch) + columns - 1) // columns
        width, height = _CELL
        grid = Image.new("RGB", (columns * width, rows * height), "white")
        for index, picture in enumerate(batch):
            tile = picture.copy()
            tile.thumbnail((width - 8, height - 8), Image.Resampling.LANCZOS)
            left = index % columns * width + (width - tile.width) // 2
            top = index // columns * height + (height - tile.height) // 2
            grid.paste(tile, (left, top), tile)
        with io.BytesIO() as encoded:
            grid.save(encoded, format="PNG")
            payload = encoded.getvalue()

        for _ in range(2):
            try:
                verdict = check(payload)
            except (VideoPipelineError, TimeoutError):
                verdict = "UNKNOWN"
            if verdict == "PASS":
                break
            if verdict == "UNSAFE":
                raise VideoPipelineError("G3_UNSAFE")
        else:
            raise VideoPipelineError("G3_UNKNOWN")
