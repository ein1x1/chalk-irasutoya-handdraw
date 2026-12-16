#!/usr/bin/env python3
"""Add exactly one matching cover frame and shift the body audio and SRT."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image

from compose_short import probe


def shifted_srt(text, seconds):
    def shift(match):
        hours, minutes, seconds_part, milliseconds = map(int, match.groups())
        total = round(((hours * 3600 + minutes * 60 + seconds_part) * 1000 + milliseconds) + seconds * 1000)
        return f'{total // 3600000:02}:{total // 60000 % 60:02}:{total // 1000 % 60:02},{total % 1000:03}'
    return re.sub(r'(\d{2,}):(\d{2}):(\d{2}),(\d{3})', shift, text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('cover', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--subtitles', type=Path)
    args = parser.parse_args()
    metadata = probe(args.source)
    video = next(s for s in metadata['streams'] if s['codec_type'] == 'video')
    fps = Fraction(video['r_frame_rate'])
    offset = float(1 / fps)
    duration = float(metadata['format']['duration']) + offset
    with Image.open(args.cover) as image:
        if image.size != (video['width'], video['height']):
            raise ValueError('Design a cover with the same dimensions as the selected video')
    source_frames = int(video['nb_frames']) if video.get('nb_frames', '').isdigit() else None
    audio = next((s for s in metadata['streams'] if s['codec_type'] == 'audio'), None)
    graph = '[0:v]trim=end_frame=1,setpts=PTS-STARTPTS,setsar=1[cover];'
    graph += '[1:v]setpts=PTS-STARTPTS,setsar=1[body];[cover][body]concat=n=2:v=1:a=0[outv]'
    if audio:
        sample_delay = round(int(audio['sample_rate']) * offset)
        graph += f';[1:a]adelay={sample_delay}S:all=1[outa]'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='chalk-cover-', dir=args.output.parent) as temporary:
        staged = Path(temporary) / 'covered.mp4'
        command = ['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', str(fps),
                   '-i', str(args.cover), '-i', str(args.source), '-filter_complex', graph,
                   '-map', '[outv]']
        if audio:
            command += ['-map', '[outa]', '-c:a', 'aac', '-b:a', '192k']
        command += ['-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', str(fps),
                    '-map_metadata', '1', '-t', str(duration), '-movflags', '+faststart', str(staged)]
        subprocess.run(command, check=True)
        result = probe(staged)
        result_video = next(s for s in result['streams'] if s['codec_type'] == 'video')
        if source_frames and int(result_video['nb_frames']) != source_frames + 1:
            raise RuntimeError('Cover output must add exactly one video frame')
        if abs(float(result['format']['duration']) - duration) > offset + .01:
            raise RuntimeError('Unexpected duration after adding the cover frame')
        staged.replace(args.output)
    subtitles = args.subtitles or args.source.with_suffix('.srt')
    if subtitles.is_file():
        args.output.with_suffix('.srt').write_text(shifted_srt(subtitles.read_text(encoding='utf-8'), offset), encoding='utf-8')
    args.output.with_suffix('.cover.json').write_text(json.dumps({
        'cover_frames': 1, 'cover_file': args.cover.name, 'fps': str(fps),
        'body_offset_seconds': offset, 'audio_delay_samples': sample_delay if audio else None,
        'duration_seconds': float(result['format']['duration']),
        'frame_count': int(result_video['nb_frames']),
    }, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(args.output)


if __name__ == '__main__':
    main()
