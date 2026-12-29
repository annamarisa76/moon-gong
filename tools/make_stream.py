#!/usr/bin/env python3
"""Joins the six 1-hour MP3s into one continuous 6-hour stream for iPhone.

HLS, AAC-LC, 30-second pieces, left and right coded fully separately.
One stream means the phone never has to start a new file while it is locked.
Hours are encoded in parallel with an overlap and spliced on exact AAC frames.
Needs ffmpeg.   Usage: python3 make_stream.py AUDIO_DIR
"""
import glob, os, subprocess, sys
from multiprocessing import Pool

D = sys.argv[1]
MP3_HOUR = 150000 * 144          # bytes per hour (24 ms frames of 144 bytes)
LEAD = 160                       # overlap in MP3 frames = 90 AAC frames
AAC_HOUR = 84375                 # AAC frames per hour (1024 samples at 24 kHz)


def encode(h):
    night = b"".join(open(f"{D}/moon-gong-{i + 1}.mp3", "rb").read() for i in range(6))
    lead = LEAD if h else 0
    chunk = night[h * MP3_HOUR - lead * 144:(h + 1) * MP3_HOUR + LEAD * 144]
    adts = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "mp3", "-i", "-", "-c:a", "aac", "-b:a", "48k",
         "-aac_coder", "fast",      # the default coder makes pure tones wobble
         "-aac_ms", "0", "-aac_is", "0", "-aac_pns", "0", "-f", "adts", "-"],
        input=chunk, capture_output=True, check=True).stdout
    cuts, p = [], 0
    while p < len(adts):
        assert adts[p] == 0xFF and adts[p + 1] >> 4 == 0xF
        cuts.append(p)
        p += (adts[p + 3] & 3) << 11 | adts[p + 4] << 3 | adts[p + 5] >> 5
    cuts.append(p)
    first = lead * 576 // 1024
    return adts[cuts[first]:cuts[first + AAC_HOUR]]


if __name__ == "__main__":
    out = f"{D}/stream"
    os.makedirs(out, exist_ok=True)
    with Pool(4) as pool:
        whole = b"".join(pool.map(encode, range(6), chunksize=1))
    for old in glob.glob(f"{out}/*.ts"):
        os.remove(old)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "aac", "-i", "-", "-c", "copy", "-f", "hls",
         "-hls_time", "30", "-hls_playlist_type", "vod", "-hls_flags", "independent_segments",
         "-hls_segment_filename", f"{out}/%03d.ts", f"{out}/night.m3u8"], input=whole, check=True)
