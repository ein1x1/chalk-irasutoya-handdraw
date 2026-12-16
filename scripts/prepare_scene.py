#!/usr/bin/env python3
"""Normalize the chalkboard background and create a full-canvas reveal annotation."""

from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


GREEN = (36, 55, 44)


def is_background(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return g - r >= 5 and g - b >= 2 and max(rgb) < 135


def background_mask(image: Image.Image) -> np.ndarray:
    width, height = image.size
    pixels = image.load()
    seen = bytearray(width * height)
    queue: deque[tuple[int, int]] = deque()
    for x in range(width):
        queue.extend(((x, 0), (x, height - 1)))
    for y in range(height):
        queue.extend(((0, y), (width - 1, y)))
    while queue:
        x, y = queue.popleft()
        pos = y * width + x
        if seen[pos] or not is_background(pixels[x, y]):
            continue
        seen[pos] = 1
        if x:
            queue.append((x - 1, y))
        if x + 1 < width:
            queue.append((x + 1, y))
        if y:
            queue.append((x, y - 1))
        if y + 1 < height:
            queue.append((x, y + 1))
    return np.frombuffer(seen, dtype=np.uint8).reshape(height, width).astype(bool)


def normalize_background(image: Image.Image) -> None:
    mask = background_mask(image)
    array = np.asarray(image, dtype=np.uint8).copy()
    array[mask] = GREEN
    image.paste(Image.fromarray(array))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("annotation", type=Path)
    parser.add_argument("--theme", required=True)
    parser.add_argument("--duration-ms", type=int, default=8000)
    parser.add_argument("--label")
    parser.add_argument("--font", type=Path)
    parser.add_argument("--label-x", type=int)
    parser.add_argument("--label-y", type=int)
    parser.add_argument("--font-size", type=int, default=38)
    args = parser.parse_args()

    image = Image.open(args.source).convert("RGB")
    normalize_background(image)
    width, height = image.size

    if args.label:
        if not args.font or args.label_x is None or args.label_y is None:
            parser.error("--label requires --font, --label-x and --label-y")
        font = ImageFont.truetype(str(args.font), args.font_size)
        text_width = font.getlength(args.label)
        position = (args.label_x - text_width / 2, args.label_y)
        shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).text(
            (position[0] + 2, position[1] + 3), args.label,
            font=font, fill=(0, 0, 0, 45), stroke_width=0,
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(1.5))
        image.paste(shadow, (0, 0), shadow)
        ImageDraw.Draw(image).text(
            position, args.label, font=font, fill=(244, 240, 230), stroke_width=0,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output)
    annotation = {
        "sceneId": args.output.stem,
        "canvas": {"width": width, "height": height},
        "storyBasis": args.theme,
        "sceneDurationMs": args.duration_ms,
        "elements": [{
            "id": args.output.stem,
            "label": args.theme,
            "sequence": 1,
            "narrativeRole": args.theme,
            "subtitle": args.theme,
            "type": "illustration",
            "region": {"x": 0, "y": 0, "width": width, "height": height},
            "reveal": {
                "direction": "left_to_right",
                "startMs": 200,
                "durationMs": max(1000, args.duration_ms - 1000),
                "maskPaddingPx": 24,
                "protectedRegions": [],
            },
            "handPath": {
                "start": [int(width * 0.18), int(height * 0.35)],
                "end": [int(width * 0.82), int(height * 0.68)],
                "easing": "easeInOut",
            },
        }],
    }
    args.annotation.parent.mkdir(parents=True, exist_ok=True)
    args.annotation.write_text(
        json.dumps(annotation, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(args.output)
    print(args.annotation)


if __name__ == "__main__":
    main()
