#!/usr/bin/env python3
"""Portable one-command entrypoint for preparing and rendering a generated scene."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Generated source image in the selected aspect ratio")
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--theme", required=True)
    parser.add_argument("--stem", default="chalk-scene")
    parser.add_argument("--duration-ms", type=int, default=8000)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--ink-ratio", type=float, default=0.5, help="描线时长占比，默认适配中高复杂度插画")
    parser.add_argument("--long-edge", type=int, default=1080)
    parser.add_argument("--label")
    parser.add_argument("--font", type=Path)
    parser.add_argument("--label-x", type=int)
    parser.add_argument("--label-y", type=int)
    parser.add_argument("--no-audio", action="store_true", help="不生成粉笔书写音效")
    parser.add_argument("--audio-volume", type=float, default=0.55, help="音效音量 0-1")
    parser.add_argument("--audio-seed", type=int, default=7, help="音效随机种子（可复现）")
    parser.add_argument("--sfx-sample", type=Path,
                        help="真实粉笔书写录音（wav/mp3）；提供后优先使用，授权由调用方核对")
    parser.add_argument("--sfx-sample-offset-ms", type=float, default=0.0,
                        help="从素材的第几毫秒开始取")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    scripts = root / "scripts"
    assets = root / "assets"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    image = args.output_dir / f"{args.stem}.png"
    annotation = args.output_dir / f"{args.stem}.annotation.json"
    video = args.output_dir / f"{args.stem}-chalk-handdraw.mp4"

    prepare = [
        sys.executable,
        str(scripts / "prepare_scene.py"),
        str(args.source),
        str(image),
        str(annotation),
        "--theme",
        args.theme,
        "--duration-ms",
        str(args.duration_ms),
    ]
    if args.label:
        if not args.font or args.label_x is None or args.label_y is None:
            parser.error("--label requires --font, --label-x and --label-y")
        prepare.extend([
            "--label", args.label,
            "--font", str(args.font),
            "--label-x", str(args.label_x),
            "--label-y", str(args.label_y),
        ])
    subprocess.run(prepare, check=True)

    render = [
        sys.executable,
        str(scripts / "render_stream_whiteboard.py"),
        str(image),
        str(annotation),
        str(video),
        str(assets / "drawing-hand-chalk.png"),
        "--ink-path", "skeleton",
        "--ink-mask", "auto",
        "--color-fill", "contour-wipe",
        "--stroke-detail", "full",
        "--ink-ratio", str(args.ink_ratio),
        "--total-ms", str(args.duration_ms),
        "--fps", str(args.fps),
        "--cap-long-edge", str(args.long_edge),
        "--canvas-color", "#24372C",
        "--ink-color", "#F4F0E6",
    ]
    subprocess.run(render, check=True)

    # 粉笔书写音效按实际渲染落笔帧门控，再混入视频
    if not args.no_audio:
        audio = args.output_dir / f"{args.stem}-chalk-sfx.wav"
        video_with_audio = args.output_dir / f"{args.stem}-chalk-handdraw-sfx.mp4"
        sfx = [
            sys.executable,
            str(scripts / "chalk_audio.py"),
            str(annotation), str(audio),
            "--events", str(video.with_suffix(".events.json")),
            "--total-ms", str(args.duration_ms),
            "--volume", str(args.audio_volume),
            "--seed", str(args.audio_seed),
            "--mix-into", str(video),
            "--final", str(video_with_audio),
        ]
        if args.sfx_sample:
            sfx.extend([
                "--sample", str(args.sfx_sample),
                "--sample-offset-ms", str(args.sfx_sample_offset_ms),
            ])
        # 静音子脚本的 OUTPUT= 行，避免与统一入口的最终输出混淆
        subprocess.run(sfx, check=True, stdout=subprocess.DEVNULL)
        print(f"AUDIO={audio}")
        print(f"OUTPUT_WITH_AUDIO={video_with_audio}")

    print(f"IMAGE={image}")
    print(f"ANNOTATION={annotation}")
    print(f"OUTPUT={video}")


if __name__ == "__main__":
    main()
