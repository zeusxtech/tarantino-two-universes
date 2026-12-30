#!/usr/bin/env python3
"""
Timeline compiler & audio mastering script.
- Computes frame-accurate start/end times for every scene from real WAV durations (or --dry-run estimates).
- Concatenates VO tracks into out/vo_concat.wav (with scene pauses).
- Mixes VO + sidechain-ducked BGM + timed SFX into out/master_audio.wav normalized to -14 LUFS.
- Writes out/timeline.json (for HyperFrames + GSAP) and out/captions_kinetic.ass (for FFmpeg fallback).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def probe_duration(path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode == 0:
        try:
            return float(proc.stdout.strip())
        except ValueError:
            pass
    return 0.0


def estimate_spoken_seconds(text: str, wpm: float = 156.0) -> float:
    words = max(1, len(text.split()))
    punct_bonus = text.count("…") * 0.35 + text.count("—") * 0.2 + text.count(".") * 0.14 + text.count("?") * 0.18
    return round((words / (wpm / 60.0)) + punct_bonus, 3)


def fmt_ass_time(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    hh, cs = divmod(cs, 360_000)
    mm, cs = divmod(cs, 6_000)
    ss, cs = divmod(cs, 100)
    return f"{hh}:{mm:02d}:{ss:02d}.{cs:02d}"


def build_ass_subtitles(groups: list[dict], out_ass: Path, width: int = 1080, height: int = 1920) -> None:
    """Create word-highlight kinetic ASS subtitles inside Reels/Shorts safe zones."""
    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        # Primary white, active yellow via inline override; bottom safe margin 340px, right 130px
        "Style: Kinetic,DejaVu Sans Condensed,62,&H00E6EFF4,&H0000C4F5,&H000B0C0D,&H80000000,"
        "-1,0,0,0,100,100,1,0,1,5,3,2,60,130,350,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])
    events: list[str] = []
    for g in groups:
        words = g.get("words", [])
        if not words:
            continue
        for i, active in enumerate(words):
            w_start = float(active["start"])
            w_end = float(active["end"]) if i == len(words) - 1 else max(float(active["end"]), float(words[i + 1]["start"]))
            if w_end <= w_start:
                w_end = w_start + 0.12
            parts = []
            for j, w in enumerate(words):
                txt = w["word"].upper().replace("{", "").replace("}", "")
                if j == i:
                    parts.append(r"{\c&H0000C4F5&\fscx110\fscy110}" + txt + r"{\c&H00E6EFF4&\fscx100\fscy100}")
                else:
                    parts.append(txt)
            events.append(f"Dialogue: 0,{fmt_ass_time(w_start)},{fmt_ass_time(w_end)},Kinetic,,0,0,0,,{' '.join(parts)}")
    out_ass.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")


def build_vo_concat(scenes_tl: list[dict], out_wav: Path) -> bool:
    inputs: list[str] = []
    fc_parts: list[str] = []
    concat_labels: list[str] = []
    for idx, sc in enumerate(scenes_tl):
        wav = Path(sc["vo_wav"])
        if not wav.exists():
            return False
        inputs.extend(["-i", str(wav)])
        pause_s = max(0.05, float(sc["pause_after_ms"]) / 1000.0)
        fc_parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,apad=pad_dur={pause_s:.3f}[a{idx}]")
        concat_labels.append(f"[a{idx}]")
    fc = ";".join(fc_parts) + f";{''.join(concat_labels)}concat=n={len(scenes_tl)}:v=0:a=1[out]"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs, "-filter_complex", fc, "-map", "[out]",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return proc.returncode == 0 and out_wav.exists()


def build_master_audio(
    vo_concat: Path,
    bgm_wav: Path,
    sfx_dir: Path,
    scenes_tl: list[dict],
    total_dur: float,
    out_master: Path,
) -> bool:
    inputs: list[str] = ["-i", str(vo_concat)]
    next_idx = 1
    has_bgm = bgm_wav.exists()
    bgm_idx = -1
    if has_bgm:
        bgm_idx = next_idx
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_wav)])
        next_idx += 1

    sfx_events: list[tuple[int, float]] = []
    for sc in scenes_tl:
        t0 = float(sc["start"])
        for offset_idx, sfx_name in enumerate(sc.get("sfx", [])):
            wav = sfx_dir / f"{sfx_name}.wav"
            if wav.exists():
                idx = next_idx
                inputs.extend(["-i", str(wav)])
                next_idx += 1
                delay_ms = int(round((t0 + offset_idx * 0.25) * 1000))
                sfx_events.append((idx, delay_ms))

    fc_parts: list[str] = ["[0:a]asplit=2[vo_main][vo_sc]"]
    mix_labels = ["[vo_main]"]

    if has_bgm:
        fade_out_st = max(0.5, total_dur - 1.8)
        fc_parts.append(
            f"[{bgm_idx}:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out_st:.3f}:d=1.8,"
            f"volume=0.22[bgm_raw]"
        )
        fc_parts.append(
            "[bgm_raw][vo_sc]sidechaincompress=threshold=0.04:ratio=7:attack=18:release=260:makeup=1[bgm_duck]"
        )
        mix_labels.append("[bgm_duck]")
    else:
        fc_parts.append("[vo_sc]anullsink")

    for i, (s_idx, delay_ms) in enumerate(sfx_events):
        fc_parts.append(f"[{s_idx}:a]adelay={delay_ms}|{delay_ms},volume=0.38[sfx{i}]")
        mix_labels.append(f"[sfx{i}]")

    fc_parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
        f"loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.95[master]"
    )

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs, "-filter_complex", ";".join(fc_parts),
        "-map", "[master]", "-t", f"{total_dur:.3f}",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_master),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        print("Audio mix warning:", proc.stderr[-500:], file=sys.stderr)
    return proc.returncode == 0 and out_master.exists()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", default="script.json")
    parser.add_argument("--manifest", default="clips_manifest.json")
    parser.add_argument("--vo-dir", default="out/vo")
    parser.add_argument("--clips-dir", default="assets/clips")
    parser.add_argument("--audio-dir", default="assets/audio")
    parser.add_argument("--captions-json", default="out/captions.json")
    parser.add_argument("--out-dir", default="out")
    parser.add_argument("--phase", choices=["concat", "finalize"], default="finalize")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vo_dir = Path(args.vo_dir)
    clips_dir = Path(args.clips_dir)

    cursor = 0.0
    scenes_tl: list[dict[str, Any]] = []
    for sc in script["scenes"]:
        sid = sc["id"]
        vo_wav = vo_dir / f"{sid}.wav"
        if args.dry_run or not vo_wav.exists():
            spoken_s = estimate_spoken_seconds(sc["text"])
        else:
            spoken_s = probe_duration(vo_wav) or estimate_spoken_seconds(sc["text"])
        pause_s = float(sc.get("pause_after_ms", 200)) / 1000.0
        dur_s = round(spoken_s + pause_s, 3)

        clip_paths = [str((clips_dir / f"{cid}.mp4").as_posix()) for cid in sc.get("clips", [])]
        scenes_tl.append(
            {
                **sc,
                "start": round(cursor, 3),
                "end": round(cursor + dur_s, 3),
                "spoken_duration": round(spoken_s, 3),
                "duration": dur_s,
                "vo_wav": str(vo_wav),
                "clip_paths": clip_paths,
            }
        )
        cursor += dur_s

    total_dur = round(cursor, 3)

    if args.phase == "concat" and not args.dry_run:
        vo_concat = out_dir / "vo_concat.wav"
        ok = build_vo_concat(scenes_tl, vo_concat)
        if not ok:
            print("ERROR: failed to build vo_concat.wav", file=sys.stderr)
            return 1
        print(f"Concatenated VO -> {vo_concat} ({probe_duration(vo_concat):.2f}s)")
        return 0

    captions_data = {"words": [], "groups": []}
    cap_path = Path(args.captions_json)
    if not args.dry_run and cap_path.exists():
        captions_data = json.loads(cap_path.read_text(encoding="utf-8"))

    timeline = {
        "title": script["title"],
        "format": script["format"],
        "safe_zone": script["safe_zone"],
        "total_duration": total_dur,
        "scenes": scenes_tl,
        "caption_groups": captions_data.get("groups", []),
    }
    tl_path = out_dir / "timeline.json"
    tl_path.write_text(json.dumps(timeline, indent=2), encoding="utf-8")

    # Copy timeline into templates/hyperframes for zero-config static serving
    hf_dir = Path("templates/hyperframes")
    if hf_dir.exists():
        (hf_dir / "timeline.json").write_text(json.dumps(timeline, indent=2), encoding="utf-8")

    if args.dry_run:
        print(f"[DRY-RUN] {len(scenes_tl)} scenes, estimated total duration = {total_dur:.2f}s -> {tl_path}")
        return 0

    vo_concat = out_dir / "vo_concat.wav"
    if not vo_concat.exists():
        build_vo_concat(scenes_tl, vo_concat)

    if captions_data.get("groups"):
        build_ass_subtitles(captions_data["groups"], out_dir / "captions_kinetic.ass")

    audio_dir = Path(args.audio_dir)
    ok_master = build_master_audio(
        vo_concat=vo_concat,
        bgm_wav=audio_dir / "bgm.wav",
        sfx_dir=audio_dir / "sfx",
        scenes_tl=scenes_tl,
        total_dur=total_dur,
        out_master=out_dir / "master_audio.wav",
    )
    print(f"Timeline -> {tl_path} ({total_dur:.2f}s) | master_audio={ok_master}")
    return 0 if ok_master else 1


if __name__ == "__main__":
    raise SystemExit(main())
