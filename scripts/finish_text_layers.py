#!/usr/bin/env python3
"""Overlay fading titles and single-line subtitles on a clean chalk video."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from compose_short import probe


def load_cues(path):
    cues = json.loads(path.read_text(encoding='utf-8'))
    previous_end = 0.0
    for cue in cues:
        if not 0 <= cue['start'] < cue['end'] or cue['start'] < previous_end:
            raise ValueError(f'Invalid or overlapping cue in {path}')
        text = cue['text']
        if not text or '\n' in text or any(unicodedata.category(c).startswith('P') for c in text):
            raise ValueError(f'Cues must be single-line text without punctuation: {text!r}')
        previous_end = cue['end']
    return cues


def text_overlay(text, width, font_path, font_size):
    font = ImageFont.truetype(str(font_path), font_size)
    if font.getlength(text) > width * .9:
        raise ValueError(f'Split this subtitle into shorter semantic cues: {text}')
    tile = Image.new('RGBA', (width, font_size * 2), (0, 0, 0, 0))
    shadow = Image.new('RGBA', tile.size, (0, 0, 0, 0))
    x = (width - font.getlength(text)) / 2
    ImageDraw.Draw(shadow).text((x + 1, 9), text, font=font, fill=(0, 0, 0, 45), stroke_width=0)
    tile = Image.alpha_composite(tile, shadow.filter(ImageFilter.GaussianBlur(1.2)))
    ImageDraw.Draw(tile).text((x, 7), text, font=font, fill=(244, 240, 230, 255), stroke_width=0)
    array = np.asarray(tile)
    return array[:, :, :3][:, :, ::-1].copy(), array[:, :, 3:4].astype(np.float32) / 255


def paste(frame, overlay, top, opacity):
    color, alpha = overlay
    alpha = alpha * opacity
    region = frame[top:top + color.shape[0]]
    region[:] = (region * (1 - alpha) + color * alpha).astype(np.uint8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('titles', type=Path, help='JSON list of start/end/text cues in seconds')
    parser.add_argument('captions', type=Path, help='JSON list of aligned single-line cues')
    parser.add_argument('output', type=Path)
    parser.add_argument('--font', required=True, type=Path, help='Source Han Sans SC Heavy font')
    args = parser.parse_args()
    metadata = probe(args.source)
    stream = next(s for s in metadata['streams'] if s['codec_type'] == 'video')
    numerator, denominator = map(int, stream['r_frame_rate'].split('/'))
    fps = numerator / denominator
    width, height = stream['width'], stream['height']
    portrait = height > width
    output_size = (1080, 1920) if portrait else (1920, 1080)
    title_size = max(8, round(width * .081 if portrait else height * .0722))
    caption_size = max(8, round(width * .0556 if portrait else height * .0556))
    title_y = round(height * (.1523 if portrait else .0722))
    caption_y = round(height * (.8477 if portrait else .8583))
    titles, captions = load_cues(args.titles), load_cues(args.captions)
    duration = float(metadata['format']['duration'])
    for cue in titles + captions:
        if cue['end'] > duration + 1 / fps:
            raise ValueError('Text cue extends beyond the source duration')
    title_images = [text_overlay(c['text'], width, args.font, title_size) for c in titles]
    caption_images = [text_overlay(c['text'], width, args.font, caption_size) for c in captions]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='chalk-text-', dir=args.output.parent) as directory:
        staged = Path(directory) / 'finished.mp4'
        command = ['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24',
                   '-s', f'{width}x{height}', '-r', stream['r_frame_rate'], '-i', 'pipe:0',
                   '-i', str(args.source), '-map', '0:v', '-map', '1:a?',
                   '-vf', f'scale={output_size[0]}:{output_size[1]}:flags=lanczos',
                   '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p',
                   '-c:a', 'copy', '-map_metadata', '1', '-movflags', '+faststart', str(staged)]
        process = subprocess.Popen(command, stdin=subprocess.PIPE)
        capture = cv2.VideoCapture(str(args.source))
        frame_index = 0
        try:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                seconds = frame_index / fps
                for cue, overlay in zip(titles, title_images):
                    if cue['start'] <= seconds < cue['end']:
                        opacity = min(1, (seconds - cue['start']) / .3, (cue['end'] - seconds - 1 / fps) / .35)
                        paste(frame, overlay, title_y, max(0, opacity))
                        break
                for cue, overlay in zip(captions, caption_images):
                    if cue['start'] <= seconds < cue['end']:
                        paste(frame, overlay, caption_y, 1)
                        break
                process.stdin.write(frame.tobytes())
                frame_index += 1
        finally:
            capture.release()
            process.stdin.close()
        if process.wait() != 0:
            raise RuntimeError('Text overlay encoding failed')
        if abs(frame_index / fps - duration) > 1 / fps + .01:
            raise RuntimeError('Unexpected decoded source duration')
        if abs(float(probe(staged)['format']['duration']) - duration) > .1:
            raise RuntimeError('Text overlay output duration changed')
        staged.replace(args.output)
    print(args.output)


if __name__ == '__main__':
    main()
