#!/usr/bin/env python3
"""
Automatic BGM & Grindhouse SFX provider:
  1. Attempts to download a royalty-free retro surf/western MP3 from Mixkit.
  2. Falls back to yt-dlp royalty-free surf/western search.
  3. Guaranteed fallback: synthesizes a subtle vintage tremolo-bass groove via FFmpeg.
  4. Procedurally synthesizes 5 crisp Grindhouse SFX via FFmpeg (zero external deps).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def run(cmd: list[str], timeout: int = 90) -> bool:
    proc = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout
    )
    return proc.returncode == 0


def try_mixkit_download(pages: list[str], dest_mp3: Path) -> bool:
    for page in pages:
        req = urllib.request.Request(page, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status != 200:
                    continue
                html = resp.read().decode("utf-8", errors="ignore")
        except (urllib.error.URLError, TimeoutError):
            continue

        # Public Mixkit preview/download MP3 URLs embedded in page metadata
        matches = re.findall(
            r"https://assets\.mixkit\.co/music/(?:download/)?[a-zA-Z0-9_\-/]+\.mp3",
            html,
        )
        for url in matches[:6]:
            try:
                mreq = urllib.request.Request(
                    url, headers={"User-Agent": USER_AGENT, "Referer": page}
                )
                with urllib.request.urlopen(mreq, timeout=30) as mresp:
                    if mresp.status == 200:
                        data = mresp.read()
                        if len(data) > 150_000:
                            dest_mp3.write_bytes(data)
                            print(f"[BGM OK] Mixkit -> {url}")
                            return True
            except (urllib.error.URLError, TimeoutError):
                continue
    return False


def try_ytdlp_bgm(queries: list[str], dest_wav: Path) -> bool:
    stem = dest_wav.with_suffix("")
    for q in queries:
        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-playlist",
            "--no-warnings",
            "--match-filter",
            "duration > 60 & duration < 300",
            "--max-downloads",
            "1",
            "-x",
            "--audio-format",
            "wav",
            "-o",
            str(stem) + ".%(ext)s",
            q,
        ]
        try:
            run(cmd, timeout=90)
        except subprocess.TimeoutExpired:
            continue
        if dest_wav.exists() and dest_wav.stat().st_size > 100_000:
            print(f"[BGM OK] yt-dlp -> {q}")
            return True
    return False


def synth_retro_groove_bgm(dest_wav: Path, dur_s: int = 135) -> bool:
    """Procedural retro spaghetti-western/surf bass + subtle vinyl crackle fallback."""
    expr = (
        "0.28*sin(2*PI*(82.41+0*(t))*t)*(0.5+0.5*sin(2*PI*3.2*t))*exp(-mod(t,0.75)*3.5)"
        "+0.18*sin(2*PI*123.47*t)*(0.5+0.5*sin(2*PI*1.6*t))*exp(-mod(t+0.375,0.75)*4.2)"
        "+0.10*sin(2*PI*164.81*t)*exp(-mod(t,1.5)*2.4)"
    )
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={dur_s}",
        "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.015:d={dur_s}:r=48000",
        "-filter_complex",
        "[0:a]lowpass=f=680,aecho=0.8:0.75:190:0.35[g];[1:a]highpass=f=2400[n];[g][n]amix=inputs=2:weights='1 0.35',volume=0.8",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dest_wav),
    ]
    ok = run(cmd, timeout=90)
    if ok:
        print(f"[BGM SYNTH] Procedural retro western groove -> {dest_wav}")
    return ok


def synth_sfx(sfx_dir: Path) -> None:
    sfx_dir.mkdir(parents=True, exist_ok=True)
    specs = {
        # Crisp cinema sub-bass boom on chapter drops
        "sfx_boom": [
            "-f", "lavfi", "-i", "aevalsrc='0.75*sin(2*PI*(95*exp(-t*4.5)+36)*t)*exp(-t*3.2)':s=48000:d=0.65",
            "-af", "lowpass=f=220,afade=t=out:st=0.4:d=0.25",
        ],
        # Filtered noise whip-whoosh for split-screen entrances
        "sfx_whoosh": [
            "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.55:d=0.38:r=48000",
            "-af", "bandpass=f=900:w=700,afade=t=in:st=0:d=0.08,afade=t=out:st=0.14:d=0.24",
        ],
        # 35mm film splice click/pop
        "sfx_splice": [
            "-f", "lavfi", "-i", "aevalsrc='0.8*sin(2*PI*1800*t)*exp(-t*90)+0.5*sin(2*PI*240*t)*exp(-t*35)':s=48000:d=0.14",
            "-af", "highpass=f=180",
        ],
        # Vintage camera shutter / freeze-frame snap
        "sfx_shutter": [
            "-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.6:d=0.12:r=48000",
            "-af", "bandpass=f=2400:w=1800,afade=t=out:st=0.02:d=0.10",
        ],
        # Record-scratch / tape-stop sting for the Jackie Brown twist
        "sfx_scratch": [
            "-f", "lavfi", "-i", "aevalsrc='0.55*sin(2*PI*(520*exp(-t*4.2))*t)*exp(-t*2.4)':s=48000:d=0.45",
            "-af", "bandpass=f=700:w=900,afade=t=out:st=0.25:d=0.20",
        ],
    }
    for name, inputs in specs.items():
        out_wav = sfx_dir / f"{name}.wav"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            *inputs, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
        ]
        if run(cmd, timeout=30):
            print(f"[SFX OK] {out_wav}")
        else:
            print(f"[SFX WARN] Failed to generate {name}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="clips_manifest.json")
    parser.add_argument("--out-dir", default="assets/audio")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sfx_dir = out_dir / "sfx"
    synth_sfx(sfx_dir)

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    bgm_cfg = manifest["bgm"]
    bgm_mp3 = out_dir / "bgm.mp3"
    bgm_wav = out_dir / "bgm.wav"

    got = try_mixkit_download(bgm_cfg.get("mixkit_pages", []), bgm_mp3)
    if got:
        run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(bgm_mp3), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(bgm_wav),
        ])
        bgm_mp3.unlink(missing_ok=True)
    elif not try_ytdlp_bgm(bgm_cfg.get("ytdlp_fallback_queries", []), bgm_wav):
        synth_retro_groove_bgm(bgm_wav)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
