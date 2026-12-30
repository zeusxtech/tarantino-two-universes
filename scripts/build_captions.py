#!/usr/bin/env python3
"""
Word-level caption generator using Faster-Whisper.
Outputs:
  - out/captions.json (word timestamps for HyperFrames kinetic karaoke captions)
  - out/captions.srt  (clean subtitle file for YouTube Shorts / Instagram Reels)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hh, ms = divmod(ms, 3_600_000)
    mm, ms = divmod(ms, 60_000)
    ss, ms = divmod(ms, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def build_groups(words: list[dict], max_words: int = 3, max_chars: int = 20) -> list[dict]:
    groups: list[dict] = []
    buf: list[dict] = []
    char_len = 0
    for w in words:
        token = w["word"].strip()
        if not token:
            continue
        projected = char_len + len(token) + (1 if buf else 0)
        break_punct = buf and buf[-1]["word"].rstrip().endswith((".", "?", "!", "—", "…"))
        if buf and (len(buf) >= max_words or projected > max_chars or break_punct):
            groups.append(
                {
                    "start": round(buf[0]["start"], 3),
                    "end": round(buf[-1]["end"], 3),
                    "text": " ".join(x["word"].strip() for x in buf),
                    "words": buf,
                }
            )
            buf = []
            char_len = 0
        buf.append({"word": token, "start": round(w["start"], 3), "end": round(w["end"], 3)})
        char_len += len(token) + (1 if len(buf) > 1 else 0)
    if buf:
        groups.append(
            {
                "start": round(buf[0]["start"], 3),
                "end": round(buf[-1]["end"], 3),
                "text": " ".join(x["word"].strip() for x in buf),
                "words": buf,
            }
        )
    return groups


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", default="out/vo_concat.wav")
    parser.add_argument("--out-json", default="out/captions.json")
    parser.add_argument("--out-srt", default="out/captions.srt")
    parser.add_argument("--model", default="base")
    args = parser.parse_args()

    import subprocess
    import wave
    import numpy as np  # type: ignore
    from faster_whisper import WhisperModel  # type: ignore

    # Decode via ffmpeg + stdlib wave to bypass PyAV av.open() version incompatibilities on Python 3.13+
    tmp_16k = Path(args.audio).with_suffix(".16k.wav")
    proc = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", args.audio,
            "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(tmp_16k),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0 or not tmp_16k.exists():
        raise RuntimeError(f"ffmpeg failed decoding {args.audio}: {proc.stderr}")

    with wave.open(str(tmp_16k), "rb") as wf:
        raw_pcm = wf.readframes(wf.getnframes())
    audio_np = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    tmp_16k.unlink(missing_ok=True)

    print(f"Transcribing {args.audio} ({len(audio_np)/16000:.2f}s) with Faster-Whisper ({args.model}, CPU int8)...")
    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_np, language="en", word_timestamps=True, vad_filter=False)

    words: list[dict] = []
    for seg in segments:
        for w in seg.words or []:
            tok = w.word.strip()
            if tok:
                words.append(
                    {
                        "word": tok,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                    }
                )

    groups = build_groups(words, max_words=3, max_chars=20)
    payload = {"words": words, "groups": groups}
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    srt_lines: list[str] = []
    for idx, g in enumerate(groups, start=1):
        srt_lines.append(str(idx))
        srt_lines.append(f"{fmt_srt_time(g['start'])} --> {fmt_srt_time(g['end'])}")
        srt_lines.append(g["text"])
        srt_lines.append("")
    Path(args.out_srt).write_text("\n".join(srt_lines), encoding="utf-8")
    print(f"Saved {len(words)} words / {len(groups)} caption groups -> {args.out_json}, {args.out_srt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
