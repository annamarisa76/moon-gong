#!/usr/bin/env python3
"""Measures the finished MP3s.  Usage: python3 check_audio.py AUDIO_DIR"""
import subprocess, sys, os
from multiprocessing import Pool
import numpy as np
from make_audio import SR, CARRIER, UNDER, beat
D = sys.argv[1]

def decode(src, *a):
    raw = subprocess.run(["ffmpeg", "-v", "error", *a, "-i", src, "-f", "f32le", "-ac", "2", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, 2)

def tone(x, lo, hi):
    n = 1 << 21
    s = np.abs(np.fft.rfft(x * np.hanning(len(x)), n))
    f = np.fft.rfftfreq(n, 1 / SR); m = (f > lo) & (f < hi)
    return f[m][s[m].argmax()], 4 * s[m].max() / len(x)

def hour(h):
    x = decode(f"{D}/moon-gong-{h+1}.mp3")
    out = [f"hour {h+1}: {len(x)/SR:.3f}s  {os.path.getsize(f'{D}/moon-gong-{h+1}.mp3')/1e6:.1f} MB  peak {20*np.log10(np.abs(x).max()):.1f} dBFS"]
    lv = 10 * np.log10((x[:len(x)//SR*SR].reshape(-1, SR, 2) ** 2).mean((1, 2)) + 1e-12)
    out.append("  avg level by 10 min (dB): " + " ".join(f"{v:.1f}" for v in lv.reshape(6, -1).mean(1)))
    body = lv[60:] if h == 0 else lv[:-330] if h == 5 else lv
    out.append(f"  biggest 1-second rise: {np.diff(body).max():.1f} dB")
    for m in ([1, 4, 12, 20, 32, 46] if h == 0 else [2, 20, 40, 52]):
        s = x[m*60*SR:(m*60+16)*SR]
        l, la = tone(s[:, 0], 203, 218); r, ra = tone(s[:, 1], 203, 218)
        want = beat(h*3600 + m*60 + np.arange(17)).mean()
        u = tone(s[:, 0], 104.6, 106.2)
        out.append(f"  {h}h{m:02}  L {l:.2f}  R {r:.2f}  beat {r-l:.2f} (want {want:.2f})  centre {(l+r)/2:.2f}  amp {la:.3f}/{ra:.3f}  under {u[0]:.2f}@{u[1]:.3f}")
    return "\n".join(out)

def joins(_):
    out = []
    n = [f"{D}/moon-gong-{h}.mp3" for h in range(1, 7)]
    for h in range(1, 6):
        # each side of the hour mark, as one stream: any click shows as odd high-frequency energy
        a = open(n[h-1], "rb").read()[-144*1250:] + open(n[h], "rb").read()[:144*1250]
        p = subprocess.run(["ffmpeg", "-v", "error", "-f", "mp3", "-i", "-", "-f", "f32le", "-ac", "2", "-"], input=a, capture_output=True).stdout
        y = np.frombuffer(p, "<f4").reshape(-1, 2)
        e = np.abs(np.diff(y, n=3, axis=0)).max(1)[SR:-SR]
        c = len(e)//2
        out.append(f"  hour mark {h}: {e[c-1500:c+1500].max():.5f} vs elsewhere {e.max():.5f}")
    return "joins (roughness at join vs normal):\n" + "\n".join(out)

def stream(h):
    """The continuous stream must match the MP3s: one minute mid-hour and one across each hour mark."""
    out = []
    pcm = lambda b, f: np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-f", f, "-i", "-", "-f", "f32le", "-"], input=b, capture_output=True).stdout, "<f4").reshape(-1, 2)
    for at in ([h*3600 + 1800] + ([h*3600 + 3570] if h < 5 else [])):
        ts = b"".join(open(f"{D}/stream/{k:03}.ts", "rb").read() for k in range(at//30, at//30 + 2))
        y = pcm(ts, "mpegts")
        mp3 = b"".join(open(f"{D}/moon-gong-{i+1}.mp3", "rb").read() for i in range(h, min(h+2, 6)))
        o = at - h*3600
        x = pcm(mp3[o*6000:(o+60)*6000], "mp3")
        best = None
        n = 40 * SR; a = SR * 10
        for lag in range(-3072, 3073, 1):          # find the encoder's fixed small delay
            e = np.abs(x[a:a+4000] - y[a+lag:a+lag+4000]).mean()
            if best is None or e < best[0]: best = (e, lag)
        g = best[1]
        d = x[a:a+n] - y[a+g:a+g+n]
        rough = np.abs(np.diff(y[a:-a], n=3, axis=0)).max()
        out.append(f"  stream at {at/3600:.2f}h: differs from MP3 by {10*np.log10((d**2).mean()/(x[a:a+n]**2).mean()):.0f} dB, offset {g/SR*1000:.0f} ms, worst single difference {np.abs(d).max():.4f}, roughness {rough:.5f}")
    return "\n".join(out)

if __name__ == "__main__":
    with Pool(4) as p:
        jobs = [p.apply_async(joins, (0,)), *[p.apply_async(stream, (h,)) for h in range(6)]] + [p.apply_async(hour, (h,)) for h in range(6)]
        for j in jobs: print(j.get(), flush=True)
