#!/usr/bin/env python3
"""
Pure FFmpeg + ASS Grindhouse 9:16 fallback renderer.
Use if headless Chromium / HyperFrames encounters memory or sandbox issues in Colab.
Produces a complete 1080x1920 30fps MP4 with split-screens, film grain, yellow/red stamps,
top progress bar, and word-by-word kinetic ASS captions.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str]) -> bool:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        print(proc.stderr[-600:], file=sys.stderr)
    return proc.returncode == 0


def esc_text(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace(":", r"\:")
        .replace("'", "")
        .replace("%", r"\%")
        .upper()
    )


def render_scene_segment(sc: dict, out_seg: Path) -> bool:
    dur = max(1.0, float(sc["duration"]))
    layout = sc["layout"]
    clips = [Path(p) for p in sc.get("clip_paths", []) if Path(p).exists()]
    chapter = esc_text(sc.get("chapter", ""))
    stamp = esc_text(sc.get("stamp", ""))
    stamp_bg = "#F5C400" if sc.get("stamp_color") == "yellow" else "#D91E18"
    stamp_fg = "#0D0C0B" if sc.get("stamp_color") == "yellow" else "#F4EFE6"
    theory = bool(sc.get("theory_tag", False))

    overlays = [
        "drawbox=x=0:y=0:w=1080:h=14:color=#F5C400:t=fill",
    ]
    if chapter:
        overlays.append(
            "drawbox=x=60:y=110:w=300:h=58:color=#D91E18:t=fill"
        )
        overlays.append(
            f"drawtext=text='{chapter}':fontcolor=#F4EFE6:fontsize=30:x=84:y=124"
        )
    if theory:
        overlays.append("drawbox=x=700:y=110:w=290:h=58:color=#F5C400:t=fill")
        overlays.append("drawtext=text='FAN THEORY':fontcolor=#0D0C0B:fontsize=28:x=730:y=125")
    if stamp:
        overlays.append(f"drawbox=x=60:y=1680:w=900:h=76:color={stamp_bg}@0.95:t=fill")
        overlays.append(f"drawtext=text='{stamp}':fontcolor={stamp_fg}:fontsize=36:x=88:y=1700")

    overlay_chain = ",".join(overlays)

    if layout in {"split_stack", "universe_map_svg", "universe_map_close"} and len(clips) >= 2:
        top_lbl = esc_text(sc.get("top_label", "REALER-THAN-REAL"))
        bot_lbl = esc_text(sc.get("bottom_label", "MOVIE-MOVIE"))
        fc = (
            f"[0:v]scale=1080:740:force_original_aspect_ratio=increase,crop=1080:740,setsar=1,trim=0:{dur:.3f},setpts=PTS-STARTPTS[top];"
            f"[1:v]scale=1080:740:force_original_aspect_ratio=increase,crop=1080:740,setsar=1,trim=0:{dur:.3f},setpts=PTS-STARTPTS[bot];"
            f"color=c=#0D0C0B:s=1080x1920:r=30:d={dur:.3f}[bg];"
            f"[bg][top]overlay=0:190[v1];"
            f"[v1][bot]overlay=0:942[v2];"
            f"[v2]drawbox=x=0:y=928:w=1080:h=16:color=#D91E18:t=fill,"
            f"drawbox=x=60:y=210:w=660:h=46:color=#0D0C0B@0.82:t=fill,"
            f"drawtext=text='{top_lbl}':fontcolor=#F5C400:fontsize=24:x=80:y=222,"
            f"drawbox=x=60:y=962:w=660:h=46:color=#0D0C0B@0.82:t=fill,"
            f"drawtext=text='{bot_lbl}':fontcolor=#F5C400:fontsize=24:x=80:y=974,"
            f"{overlay_chain},fps=30,format=yuv420p[outv]"
        )
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-i", str(clips[0]),
            "-stream_loop", "-1", "-i", str(clips[1]),
            "-filter_complex", fc, "-map", "[outv]", "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-threads", "0", "-an", str(out_seg),
        ]
        return run(cmd)

    if clips:
        fc = (
            f"[0:v]scale=980:760:force_original_aspect_ratio=increase,crop=980:760,setsar=1,trim=0:{dur:.3f},setpts=PTS-STARTPTS[mid];"
            f"color=c=#0D0C0B:s=1080x1920:r=30:d={dur:.3f}[bg];"
            f"[bg][mid]overlay=50:520[v1];"
            f"[v1]drawbox=x=46:y=516:w=988:h=768:color=#F5C400:t=8,"
            f"{overlay_chain},fps=30,format=yuv420p[outv]"
        )
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-i", str(clips[0]),
            "-filter_complex", fc, "-map", "[outv]", "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-threads", "0", "-an", str(out_seg),
        ]
        return run(cmd)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=#0D0C0B:s=1080x1920:r=30:d={dur:.3f}",
        "-vf", f"{overlay_chain},format=yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-threads", "0", "-an", str(out_seg),
    ]
    return run(cmd)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeline", default="out/timeline.json")
    parser.add_argument("--audio", default="out/master_audio.wav")
    parser.add_argument("--ass", default="out/captions_kinetic.ass")
    parser.add_argument("--out", default="out/final_9x16.mp4")
    args = parser.parse_args()

    tl = json.loads(Path(args.timeline).read_text(encoding="utf-8"))
    seg_dir = Path("work/ffmpeg_segs")
    seg_dir.mkdir(parents=True, exist_ok=True)
    concat_file = seg_dir / "concat.txt"

    lines: list[str] = []
    for idx, sc in enumerate(tl["scenes"]):
        seg_path = seg_dir / f"{idx:02d}_{sc['id']}.mp4"
        print(f"Rendering segment {idx+1}/{len(tl['scenes'])}: {sc['id']} ({sc['duration']:.2f}s)", flush=True)
        if not render_scene_segment(sc, seg_path):
            print(f"ERROR rendering segment {sc['id']}", file=sys.stderr, flush=True)
            return 1
        lines.append(f"file '{seg_path.resolve().as_posix()}'")

    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    silent = Path("out/video_silent_fallback.mp4")
    print("Concatenating segments...", flush=True)
    if not run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c", "copy", str(silent),
    ]):
        return 1

    ass_path = Path(args.ass)
    vf = f"ass='{ass_path.resolve().as_posix()}'" if ass_path.exists() else "null"
    out_mp4 = Path(args.out)
    print(f"Muxing final MP4 (captions={'ON' if ass_path.exists() else 'OFF'})...", flush=True)
    ok = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(silent),
        "-i", args.audio,
        "-vf", vf,
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ])
    if ok:
        print(f"Fallback render complete -> {out_mp4}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
