#!/usr/bin/env python3
"""Assemble rendered boards and mix narration, music and frame-gated chalk."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 48000


def run(command):
    subprocess.run(command, check=True)


def probe(path):
    result = subprocess.run([
        'ffprobe', '-v', 'error', '-show_streams', '-show_format',
        '-of', 'json', str(path),
    ], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def duration(path):
    return float(probe(path)['format']['duration'])


def read_audio(path, seconds, loop=False):
    command = ['ffmpeg', '-v', 'error']
    if loop:
        command += ['-stream_loop', '-1']
    command += ['-i', str(path), '-t', str(seconds), '-vn', '-ac', '1',
                '-ar', str(RATE), '-f', 'f32le', '-']
    result = subprocess.run(command, check=True, capture_output=True)
    samples = np.frombuffer(result.stdout, dtype='<f4').copy()
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError(f'Invalid or empty audio: {path}')
    return samples


def normalized(samples, db):
    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
    return samples * (10 ** (db / 20) / max(rms, 1e-8))


def write_wave(path, samples):
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())


def chalk_audio(events, count, sample_path=None, seed=7):
    fps = float(events['fps'])
    if fps <= 0 or abs(events['frame_count'] / fps - count / RATE) > 1 / fps + .005:
        raise ValueError('Drawing event duration differs from rendered video')
    mask = np.zeros(count, dtype=np.float32)
    for frame in events['contact_frames']:
        if not isinstance(frame, int) or frame < 0 or frame >= events['frame_count']:
            raise ValueError('Invalid contact frame')
        mask[round(frame * RATE / fps):round((frame + 1) * RATE / fps)] = 1
    # Fade inside each contact interval, preserving silence on pen lifts.
    edges = np.diff(np.pad(mask, (1, 1)))
    for start, end in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        ramp = min(round(.002 * RATE), (end - start) // 2)
        if ramp:
            mask[start:start + ramp] *= np.linspace(0, 1, ramp)
            mask[end - ramp:end] *= np.linspace(1, 0, ramp)
    if sample_path:
        texture = read_audio(sample_path, count / RATE, loop=True)
        texture = np.resize(texture, count)
    else:
        # Deterministic dry friction texture. A recorded chalk sample can replace it.
        noise = np.random.default_rng(seed).normal(size=count).astype(np.float32)
        texture = noise - np.convolve(noise, np.ones(17) / 17, mode='same')
        texture *= .65 + .35 * np.sin(np.arange(count) * 2 * math.pi * 19 / RATE) ** 2
    return normalized(texture, -29) * mask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    base = args.manifest.resolve().parent

    def asset(value):
        path = (base / value).resolve()
        if not path.is_file():
            raise ValueError(f'Missing asset: {path}')
        return path

    scenes = manifest['scenes']
    if not scenes:
        raise ValueError('At least one scene is required')
    narration = asset(manifest['narration'])
    music = asset(manifest['music'])
    chalk = asset(manifest['chalk_sample']) if manifest.get('chalk_sample') else None
    subtitles = asset(manifest['subtitles']) if manifest.get('subtitles') else None
    videos = [asset(scene['video']) for scene in scenes]
    metadata = [probe(video) for video in videos]
    streams = [next(s for s in item['streams'] if s['codec_type'] == 'video') for item in metadata]
    signature = [(s['width'], s['height'], s['r_frame_rate']) for s in streams]
    if len(set(signature)) != 1:
        raise ValueError('All scenes must have the same dimensions and frame rate')
    lengths = [float(item['format']['duration']) for item in metadata]
    total = sum(lengths)
    voice_duration = duration(narration)
    if voice_duration > total + .05 or total - voice_duration > float(manifest.get('max_tail_seconds', 1.0)):
        raise ValueError('Narration and boards differ in duration. Retiming is required before composition.')
    count = round(total * RATE)
    voice = normalized(read_audio(narration, total), -20)
    voice = np.pad(voice[:count], (0, max(0, count - len(voice))))
    bed = normalized(read_audio(music, total, loop=True), -32)
    bed = np.resize(bed, count)
    # Speech-dependent ducking with 80 ms envelopes.
    block = round(.08 * RATE)
    envelope = np.zeros(count, dtype=np.float32)
    for start in range(0, count, block):
        end = min(count, start + block)
        envelope[start:end] = np.sqrt(np.mean(voice[start:end] ** 2)) > .015
    padded = np.pad(envelope, (block // 2, block - block // 2), mode='edge')
    cumulative = np.cumsum(padded, dtype=np.float64)
    envelope = (cumulative[block:] - cumulative[:-block]) / block
    bed *= 1 - .6 * envelope
    fade = min(RATE, count // 2)
    bed[:fade] *= np.linspace(0, 1, fade)
    bed[-fade:] *= np.linspace(1, 0, fade)
    sound = np.zeros(count, dtype=np.float32)
    offset = 0
    timing = []
    for scene, seconds in zip(scenes, lengths):
        end = min(count, round((sum(lengths[:len(timing)]) + seconds) * RATE))
        events = json.loads(asset(scene['events']).read_text(encoding='utf-8'))
        sound[offset:end] = chalk_audio(events, end - offset, chalk)
        timing.append({'video': scene['video'], 'start_seconds': offset / RATE,
                       'end_seconds': end / RATE, 'contact_frames': len(events['contact_frames'])})
        offset = end
    mix = voice + bed + sound
    peak = float(np.max(np.abs(mix)))
    mix *= min(1, .89 / max(peak, 1e-8))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='chalk-compose-') as temporary:
        temp = Path(temporary)
        write_wave(temp / 'mix.wav', mix)
        # Normalize each board's timebase before concatenation.
        command = ['ffmpeg', '-y', '-v', 'error']
        for video in videos:
            command += ['-i', str(video)]
        command += ['-i', str(temp / 'mix.wav')]
        graph = ';'.join(f'[{i}:v]setpts=PTS-STARTPTS,setsar=1[v{i}]' for i in range(len(videos)))
        graph += ';' + ''.join(f'[v{i}]' for i in range(len(videos)))
        graph += f'concat=n={len(videos)}:v=1:a=0[outv]'
        staged = temp / 'final.mp4'
        command += ['-filter_complex', graph, '-map', '[outv]', '-map', f'{len(videos)}:a',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
                    '-t', str(total), '-movflags', '+faststart', str(staged)]
        run(command)
        result = probe(staged)
        if abs(float(result['format']['duration']) - total) > .1:
            raise ValueError('Final duration verification failed')
        import shutil
        shutil.copyfile(staged, args.output)
    report = {'duration_seconds': total, 'scenes': timing,
              'chalk_source': str(chalk) if chalk else 'synthetic friction',
              'peak_dbfs': 20 * math.log10(max(float(np.max(np.abs(mix))), 1e-8)),
              'subtitle_file': manifest.get('subtitles')}
    args.output.with_suffix('.timeline.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if manifest.get('subtitles'):
        import shutil
        target = args.output.with_suffix('.srt')
        source = subtitles
        if source != target.resolve():
            shutil.copyfile(source, target)
    print(args.output)


if __name__ == '__main__':
    main()
