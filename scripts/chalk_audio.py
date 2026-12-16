#!/usr/bin/env python3
"""为深绿粉笔手绘动画生成与笔迹同步的粉笔书写音效，并可混入 MP4。

两种音源，优先真实录音：
  - `--sample FILE`：读取真实粉笔书写录音（wav/mp3），按绘制窗口裁切/循环/门控后混入，
    这是「常规书写音效」的首选；素材授权由调用方负责核对。
  - 不传 --sample 时的本地合成兜底：偏中低频的摩擦声 + 逐笔画起落包络 + 颗粒抖动，
    刻意压掉 8kHz 以上的刺耳成分（合成版曾因高频过亮被判定刺耳）。
  - 上色窗口更轻更闷，其余停留时间留白，末尾自然淡出。

新版传 --events 使用实际渲染帧，精度为一帧。旧版无事件调用保留按标注估算的兼容模式。

用法：
  python3 scripts/chalk_audio.py ANNOTATION.json OUTPUT.wav \
      --total-ms 8000 --mix-into VIDEO.mp4 [--final VIDEO_SFX.mp4]

如果没有标注文件，用 --default 8s 的默认节奏（起笔 0.2s、描线 2.24s、上色 0.7s）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 48000
INK_RATIO = 0.32   # 与 render_stream_whiteboard.py 保持一致
WASH_RATIO = 0.10


# ──────────────────────────────────────────────────────────────
# 绘制窗口
# ──────────────────────────────────────────────────────────────
def drawing_windows(annotation: dict | None, total_ms: int) -> list[tuple[float, float, str]]:
    """返回 [(start_ms, duration_ms, kind)]，kind = ink / wash。"""
    if not annotation or not annotation.get("elements"):
        return [(200.0, 2240.0, "ink"), (2440.0, 700.0, "wash")]
    out: list[tuple[float, float, str]] = []
    for element in sorted(annotation["elements"], key=lambda e: e["reveal"]["startMs"]):
        reveal = element["reveal"]
        start = float(reveal["startMs"])
        dur = float(reveal["durationMs"])
        ink = dur * INK_RATIO
        wash = dur * WASH_RATIO
        out.append((start, ink, "ink"))
        out.append((start + ink, wash, "wash"))
    return [(s, d, k) for s, d, k in out if s < total_ms and d > 0]


# ──────────────────────────────────────────────────────────────
# 声音构件
# ──────────────────────────────────────────────────────────────
def _friction_noise(rng: np.random.Generator, n: int, brightness: float = 1.0) -> np.ndarray:
    """粉笔在黑板上滑行的摩擦噪声：偏中高频、颗粒感、不刺耳。"""
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    x = rng.standard_normal(n).astype(np.float32)
    # 一阶高通，去掉低频隆隆声
    hp = np.empty_like(x)
    hp[0] = x[0]
    hp[1:] = x[1:] - 0.86 * x[:-1]
    # 较重的低通 + 一层中低频沙沙，把谱质心压到 4-6kHz，避免 8kHz 以上刺耳
    kernel_len = 10 if brightness >= 0.8 else 16
    y = np.convolve(hp, np.ones(kernel_len, dtype=np.float32) / kernel_len, mode="same")
    low = np.convolve(x, np.ones(32, dtype=np.float32) / 32, mode="same")
    return (0.45 * y + 0.55 * low).astype(np.float32)


def _grain_curve(rng: np.random.Generator, n: int) -> np.ndarray:
    """平滑的随机幅度起伏 = 笔压不均 / 粉笔颗粒。"""
    knots = max(2, n // 90 + 2)
    values = rng.uniform(0.0, 1.0, knots).astype(np.float32)
    return np.interp(
        np.linspace(0, knots - 1, n), np.arange(knots), values
    ).astype(np.float32)


def _stroke_envelope(n: int, attack_ms: float = 12.0, release_ms: float = 38.0) -> np.ndarray:
    env = np.ones(n, dtype=np.float32)
    a = min(max(1, int(SR * attack_ms / 1000)), n // 4 or 1)
    r = min(max(1, int(SR * release_ms / 1000)), n // 3 or 1)
    env[:a] = np.linspace(0.0, 1.0, a, dtype=np.float32) ** 1.4
    env[-r:] *= np.linspace(1.0, 0.0, r, dtype=np.float32) ** 1.2
    return env


def _add_stroke(track: np.ndarray, start_ms: float, length_ms: float,
                rng: np.random.Generator, strength: float) -> None:
    n = int(SR * length_ms / 1000)
    i0 = int(SR * start_ms / 1000)
    if n <= 0 or i0 >= len(track):
        return
    n = min(n, len(track) - i0)
    seg = _friction_noise(rng, n)
    grain = 0.55 + 0.75 * _grain_curve(rng, n)
    t = np.arange(n, dtype=np.float32) / SR
    trem = 0.88 + 0.12 * np.sin(2 * np.pi * rng.uniform(5.0, 11.0) * t + rng.uniform(0, 6.28))
    seg *= _stroke_envelope(n) * grain * trem * strength
    track[i0:i0 + n] += seg


def _add_squeak(track: np.ndarray, start_ms: float, length_ms: float,
                rng: np.random.Generator, strength: float) -> None:
    """偶发的粉笔「吱」声：窄带、轻微上滑、音量很低。"""
    n = int(SR * length_ms / 1000)
    i0 = int(SR * start_ms / 1000)
    if n <= 0 or i0 >= len(track):
        return
    n = min(n, len(track) - i0)
    t = np.arange(n, dtype=np.float32) / SR
    f0 = rng.uniform(1700.0, 2900.0)
    f1 = f0 * rng.uniform(1.05, 1.22)
    phase = 2 * np.pi * (f0 * t + (f1 - f0) * t * t / (2 * length_ms / 1000))
    tone = np.sin(phase).astype(np.float32)
    env = np.maximum(np.sin(np.pi * np.linspace(0, 1, n, dtype=np.float32)), 0.0) ** 1.5
    track[i0:i0 + n] += tone * env * strength * (0.7 + 0.3 * _friction_noise(rng, n))


def _add_grit(track: np.ndarray, start_ms: float, end_ms: float,
              rng: np.random.Generator, count: int, strength: float) -> None:
    """粉笔颗粒刮擦 / 顿笔的短促爆点。"""
    for _ in range(count):
        at = rng.uniform(start_ms, end_ms)
        n = int(SR * rng.uniform(0.004, 0.014))
        i0 = int(SR * at / 1000)
        if i0 + n >= len(track):
            continue
        burst = _friction_noise(rng, n, brightness=1.0)
        burst *= np.hanning(n).astype(np.float32) * strength * rng.uniform(0.5, 1.0)
        track[i0:i0 + n] += burst


def _add_wash(track: np.ndarray, start_ms: float, length_ms: float,
              rng: np.random.Generator, strength: float) -> None:
    """上色段：更闷更轻的连续扫擦声，缓慢收尾。"""
    n = int(SR * length_ms / 1000)
    i0 = int(SR * start_ms / 1000)
    if n <= 0 or i0 >= len(track):
        return
    n = min(n, len(track) - i0)
    seg = _friction_noise(rng, n, brightness=0.45)
    seg *= (0.55 + 0.55 * _grain_curve(rng, n)) * strength
    env = np.linspace(1.0, 0.25, n, dtype=np.float32)
    env[:int(SR * 0.03)] *= np.linspace(0, 1, int(SR * 0.03), dtype=np.float32)
    track[i0:i0 + n] += seg * env


# ──────────────────────────────────────────────────────────────
# 合成整条音轨
# ──────────────────────────────────────────────────────────────
def build_track(total_ms: int, annotation: dict | None,
                seed: int = 7, volume: float = 0.55,
                squeaks: bool = True) -> np.ndarray:
    rng = np.random.default_rng(seed)
    track = np.zeros(int(SR * total_ms / 1000), dtype=np.float32)

    for start, dur, kind in drawing_windows(annotation, total_ms):
        end = min(start + dur, total_ms)
        if kind == "ink":
            cursor = start
            while cursor < end:
                length = rng.uniform(100.0, 260.0)
                gap = rng.uniform(18.0, 70.0)
                actual = min(length, end - cursor)
                _add_stroke(track, cursor, actual, rng, strength=rng.uniform(0.75, 1.0))
                cursor += actual + gap
            _add_grit(track, start, end, rng, count=max(8, int(dur / 70)), strength=0.30)
            if squeaks and dur > 400:
                for _ in range(rng.integers(1, 4)):
                    at = rng.uniform(start, max(start + 1, end - 120))
                    _add_squeak(track, at, rng.uniform(45.0, 100.0), rng, strength=0.055)
        else:
            _add_wash(track, start, end - start, rng, strength=0.42)

    # 轻微房间感（黑板前的近场反射），不做长混响以免糊掉颗粒感
    for delay_ms, gain in ((27, 0.11), (58, 0.05)):
        d = int(SR * delay_ms / 1000)
        if d < len(track):
            track[d:] += track[:-d] * gain

    # 全局淡入淡出 + 归一 + 软限幅
    fade_in = max(1, int(SR * 0.03))
    fade_out = max(1, int(SR * 0.15))
    track[:fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)
    track[-fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)
    peak = float(np.max(np.abs(track)))
    if peak > 1e-6:
        track *= 0.92 / peak
    track = np.tanh(np.nan_to_num(track) * 1.15) * volume
    return np.clip(track, -0.98, 0.98)


# ──────────────────────────────────────────────────────────────
# 真实录音模式（推荐）
# ──────────────────────────────────────────────────────────────
def load_sample(path: Path) -> np.ndarray:
    """用 ffmpeg 把任意音频解码成 48k 单声道 float32。"""
    out = Path(tempfile.mkdtemp(prefix="chalk_sfx_")) / "sample.f32"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", str(SR), "-f", "f32le", str(out)],
        check=True,
    )
    data = np.fromfile(out, dtype="<f4").copy()
    if data.size < SR // 4:
        raise RuntimeError(f"素材太短或解码失败: {path}")
    return data


def build_track_from_sample(total_ms: int, annotation: dict | None, sample: np.ndarray,
                            seed: int = 7, volume: float = 0.55,
                            offset_ms: float = 0.0) -> np.ndarray:
    """把真实粉笔书写录音按绘制窗口铺到时间轴上，保留原始音色，只做同步与轻微笔画门控。"""
    rng = np.random.default_rng(seed)
    track = np.zeros(int(SR * total_ms / 1000), dtype=np.float32)
    cursor = int(SR * offset_ms / 1000)

    for start, dur, kind in drawing_windows(annotation, total_ms):
        i0 = int(SR * start / 1000)
        n = min(int(SR * dur / 1000), len(track) - i0)
        if n <= 0:
            continue
        idx = (cursor + np.arange(n)) % len(sample)
        seg = sample[idx] * (1.0 if kind == "ink" else 0.45)
        if kind == "ink":
            # 逐笔画的轻微起落，笔画间保留真实录音的连续底噪，不做硬切静音
            gate = np.ones(n, dtype=np.float32)
            pos = 0
            while pos < n:
                length = int(SR * rng.uniform(0.10, 0.26))
                gap = int(SR * rng.uniform(0.018, 0.07))
                length = min(length, n - pos)
                env = _stroke_envelope(length, 8.0, 25.0)
                gate[pos:pos + length] = np.minimum(
                    gate[pos:pos + length], 0.35 + 0.65 * env
                )
                pos += length + gap
            seg *= gate
        track[i0:i0 + n] += seg
        cursor += n

    fade_in = max(1, int(SR * 0.03))
    fade_out = max(1, int(SR * 0.15))
    track[:fade_in] *= np.linspace(0, 1, fade_in, dtype=np.float32)
    track[-fade_out:] *= np.linspace(1, 0, fade_out, dtype=np.float32)
    peak = float(np.max(np.abs(track)))
    if peak > 1e-6:
        track *= 0.92 / peak
    return np.clip(np.tanh(np.nan_to_num(track) * 1.1) * volume, -0.98, 0.98)


def write_wav(track: np.ndarray, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (track * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def mix_into(video: Path, wav: Path, final: Path) -> Path:
    final.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video), "-i", str(wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart", str(final),
    ]
    subprocess.run(cmd, check=True)
    return final


def main() -> int:
    p = argparse.ArgumentParser(description="粉笔手绘动画音效生成 / 混音")
    p.add_argument("annotation", nargs="?", type=Path, help="标注 json；省略则用默认 8 秒节奏")
    p.add_argument("output", type=Path, help="输出 WAV 路径")
    p.add_argument("--total-ms", type=int, default=None,
                   help="音轨总时长，需与视频一致；缺省取标注 sceneDurationMs，再缺省 8000")
    p.add_argument("--seed", type=int, default=7, help="随机种子，固定即可复现")
    p.add_argument("--volume", type=float, default=0.55, help="整体音量 0-1，默认 0.55")
    p.add_argument("--no-squeak", action="store_true", help="去掉合成兜底里偶发的「吱」声")
    p.add_argument("--sample", type=Path,
                   help="真实粉笔书写录音（wav/mp3）；提供后优先使用，不再合成。授权由调用方核对")
    p.add_argument("--sample-offset-ms", type=float, default=0.0,
                   help="从素材的第几毫秒开始取，用于挑最好听的一段")
    p.add_argument("--mix-into", type=Path, help="把 WAV 混入该视频（视频流直接复制）")
    p.add_argument("--events", type=Path, help="渲染器实际落笔事件，优先于标注窗口")
    p.add_argument("--final", type=Path, help="混音后的 MP4 路径；缺省为 <视频名>-sfx.mp4")
    args = p.parse_args()

    ann = None
    if args.annotation:
        try:
            ann = json.loads(args.annotation.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"[err] 无法读取标注: {e}", file=sys.stderr)
            return 1
    total_ms = args.total_ms
    if total_ms is None and ann and ann.get("sceneDurationMs"):
        total_ms = int(ann["sceneDurationMs"])
    total_ms = total_ms or 8000

    if args.events:
        from compose_short import chalk_audio
        events = json.loads(args.events.read_text(encoding="utf-8"))
        count = round(events["frame_count"] / events["fps"] * SR)
        with tempfile.TemporaryDirectory(prefix="chalk-sample-") as temporary:
            sample_path = None
            if args.sample:
                sample = load_sample(args.sample)
                offset = max(0, round(args.sample_offset_ms * SR / 1000))
                if offset >= len(sample):
                    raise ValueError("Sample offset exceeds audio length")
                sample_path = write_wav(sample[offset:], Path(temporary) / "sample.wav")
            track = chalk_audio(events, count, sample_path, seed=args.seed) * (args.volume / .55)
        print("SOURCE=frame-contact-events")
    elif args.sample:
        sample = load_sample(args.sample)
        track = build_track_from_sample(
            total_ms, ann, sample, seed=args.seed,
            volume=args.volume, offset_ms=args.sample_offset_ms,
        )
        print(f"SOURCE={args.sample}")
    else:
        track = build_track(total_ms, ann, seed=args.seed,
                            volume=args.volume, squeaks=not args.no_squeak)
        print("SOURCE=synthesized-fallback")
    wav = write_wav(track, args.output)
    print(f"AUDIO={wav}")

    if args.mix_into:
        final = args.final or args.mix_into.with_name(args.mix_into.stem + "-sfx.mp4")
        out = mix_into(args.mix_into, wav, final)
        print(f"OUTPUT={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
