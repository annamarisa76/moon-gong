#!/usr/bin/env python3
"""Moon Gong: renders the 6-hour binaural gong track.

Writes six 1-hour MP3s (OUT/moon-gong-1.mp3 ...). Run make_stream.py afterwards
to turn them into the continuous stream the iPhone plays.

Everything lives on one 6-hour timeline. It is rendered in parallel parts that
overlap slightly and are spliced on exact MP3 frame boundaries, so tones and
ringing gongs carry straight across every join.
Needs numpy and ffmpeg.   Usage: python3 make_audio.py OUT
"""
import subprocess, sys, os
from multiprocessing import Pool
import numpy as np

SR, HOURS = 24000, 6
TOTAL = HOURS * 3600
BLOCK = 30                       # seconds rendered at a time
PART = 1800                      # seconds per parallel part
FRAME, FRAME_BYTES = 576, 144    # one MP3 frame at 24 kHz / 48 kbps = 24 ms
LEAD = 100                       # overlap frames before and after each part
CARRIER, UNDER = 210.42, 105.21  # Hz
TONE_AMP, UNDER_AMP, GONG_AMP = 0.13, 0.022, 0.26
FADE_IN, FADE_OUT = 20, 300
GONG_LEN = 60
TAU = 2 * np.pi


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def beat(t):
    """Beat frequency in Hz at time t (seconds)."""
    m = np.asarray(t) / 60
    b = 10 - 4 * smooth((m - 5) / 15) - 3.5 * smooth((m - 20) / 25)
    # After 45 min: wander inside 2-3.5 Hz, setting off gently from 2.5 Hz.
    d = np.maximum(m - 45, 0)
    d = np.where(d < 10, d * d / 20, d - 5)
    wander = 2.75 + 0.75 * np.sin(np.arcsin(-1 / 3) + TAU * d / 23
                                  + 0.8 * np.sin(TAU * d / 61))
    return np.where(m < 45, b, wander)


def gong_schedule(rng):
    """~30 s apart, easing to ~90 s by the one-hour mark, then quieter."""
    out, t = [], 12.0
    while t < TOTAL - 100:
        gain = 1 - 0.6 * smooth((t - 3600) / 5400)
        out.append((t, gain * rng.uniform(0.85, 1.0)))
        gap = 30 + 60 * smooth((t - 600) / 3000)
        t += gap * rng.uniform(0.9, 1.1)
    return out


# (ratio to fundamental, level, seconds to fade by 60 dB, attack seconds)
PARTIALS = [(1.00, 1.00, 62, 0.35), (1.52, 0.34, 48, 0.5), (2.74, 0.26, 36, 0.8),
            (3.41, 0.17, 30, 1.1), (4.13, 0.12, 25, 1.5), (5.27, 0.075, 20, 1.9),
            (6.58, 0.045, 16, 2.3), (8.12, 0.025, 12, 2.6)]
NOTES = [82.0, 88.0, 92.0, 98.0, 112.0, 118.0]


def spin(f, n):
    """exp(i*2*pi*f*t) for n samples, built quickly from two short tables."""
    m = 1200
    w = 1j * TAU * f / SR
    return np.outer(np.exp(w * m * np.arange(-(-n // m))), np.exp(w * np.arange(m))).ravel()[:n]


def make_gong(index):
    rng = np.random.default_rng([21042, index])
    n = GONG_LEN * SR
    t = np.arange(n) / SR
    f0 = rng.choice(NOTES) * rng.uniform(0.995, 1.005)
    out = np.zeros((n, 2))
    for i, (ratio, level, t60, attack) in enumerate(PARTIALS):
        f = f0 * ratio * (1 + rng.uniform(-0.006, 0.006) * (i > 0))
        env = level * np.exp(-6.91 * t / t60)
        k = int(attack * SR)
        env[:k] *= smooth(t[:k] / attack)
        split = rng.uniform(0.10, 0.18) if i == 0 else rng.uniform(0.3, 1.1)
        p1, p2 = rng.uniform(0, TAU, 2)
        depth = 0.25 if i == 0 else 0.6    # the slow shimmer
        width = 0.0 if i == 0 else 0.5     # overtones slightly wide, low note centred
        main, twin = spin(f, n), spin(f + split, n)
        for ch, side in ((0, -1), (1, 1)):
            out[:, ch] += env / (1 + depth) * (
                main * np.exp(1j * p1) + depth * twin * np.exp(1j * (p2 + side * width))).imag
    out *= smooth((GONG_LEN - t) / 12)[:, None]     # lands on true silence
    return (out / np.abs(out).max()).astype(np.float32)


def render(part):
    """Render + encode one part; returns (its exact MP3 frames, peak level)."""
    lead = LEAD * FRAME if part else 0
    first = part * PART * SR - lead
    last = (part + 1) * PART * SR + LEAD * FRAME
    grid = np.arange(0, last / SR + 0.02, 0.01)      # beat phase up to `first`
    b = beat(grid)
    table = np.concatenate([[0], np.cumsum((b[1:] + b[:-1]) / 2 * 0.01)])
    cycles = np.interp(first / SR, grid, table)
    gongs = [(i, round(at * SR), g) for i, (at, g) in
             enumerate(gong_schedule(np.random.default_rng(21042)))]
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-c:a", "libmp3lame", "-b:a", "48k", "-joint_stereo", "0", "-reservoir", "0",
         "-compression_level", "2", "-write_xing", "0", "-id3v2_version", "0",
         "-f", "mp3", f"{OUT}/part{part}.tmp"], stdin=subprocess.PIPE)
    cache, peak = {}, 0.0
    for s0 in range(first, last, BLOCK * SR):
        n = min(BLOCK * SR, last - s0)
        t = (s0 + np.arange(n)) / SR
        c = np.cumsum(beat(t)) / SR
        ph = TAU * (cycles + c)
        cycles = (cycles + c[-1])
        carrier = TAU * ((CARRIER * t) % 1.0)
        under = UNDER_AMP * np.sin(TAU * ((UNDER * t) % 1.0))
        mix = np.stack([TONE_AMP * np.sin(carrier - ph / 2) + under,
                        TONE_AMP * np.sin(carrier + ph / 2) + under], axis=1)
        for i, at, gain in gongs:
            a, z = max(at, s0), min(at + GONG_LEN * SR, s0 + n)
            if a < z:
                if i not in cache:
                    cache[i] = make_gong(i) * np.float32(GONG_AMP * gain)
                mix[a - s0:z - s0] += cache[i][a - at:z - at]
            elif at + GONG_LEN * SR <= s0:
                cache.pop(i, None)
        mix *= (smooth(t / FADE_IN) * smooth((TOTAL - t) / FADE_OUT))[:, None]
        peak = max(peak, float(np.abs(mix).max()))
        enc.stdin.write(mix.astype("<f4").tobytes())
    enc.stdin.close()
    assert enc.wait() == 0
    data = open(f"{OUT}/part{part}.tmp", "rb").read()
    os.remove(f"{OUT}/part{part}.tmp")
    skip = lead // FRAME * FRAME_BYTES
    data = data[skip:skip + PART * SR // FRAME * FRAME_BYTES]
    assert len(data) == PART * SR // FRAME * FRAME_BYTES
    # every frame: MPEG-2 layer III, 48 kbps, 24 kHz, plain (not joint) stereo
    for p in range(0, len(data), FRAME_BYTES):
        assert data[p] == 0xFF and data[p + 1] & 0xFE == 0xF2 and data[p + 2] >> 2 == 0x19 \
            and data[p + 3] >> 6 == 0, (part, p)
    return data, peak


def main():
    os.makedirs(OUT, exist_ok=True)
    with Pool(4) as pool:
        parts = pool.map(render, range(TOTAL // PART), chunksize=1)
    print("peak before encoding", round(max(p for _, p in parts), 3))
    night = b"".join(d for d, _ in parts)
    hour = len(night) // HOURS
    for h in range(HOURS):
        with open(f"{OUT}/moon-gong-{h + 1}.mp3", "wb") as f:
            f.write(night[h * hour:(h + 1) * hour])


if __name__ == "__main__":
    OUT = sys.argv[1]
    main()
