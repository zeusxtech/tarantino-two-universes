#!/usr/bin/env python3
"""
Human-sounding voiceover generator using Qwen3-TTS 1.7B (Apache 2.0):
  Step 1 (--mode audition): Generates 3 witty movie-buff narrator candidates via VoiceDesign.
  Step 2 (--mode generate --pick N): Locks the chosen candidate via Base create_voice_clone_prompt,
         synthesizes every scene consistently, trims dead air, and applies warm podcast EQ.

Runs on Google Colab T4 GPU (uses float16 + sdpa for Turing SM 7.5 compatibility).
"""

from __future__ import annotations

import argparse
import gc
import json
import shutil
import subprocess
import sys
from pathlib import Path


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_qwen(model_id: str):
    import torch
    from qwen_tts import Qwen3TTSModel  # type: ignore

    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    device_map = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"Loading {model_id} on {device_map} ({dtype})...")
    return Qwen3TTSModel.from_pretrained(
        model_id,
        device_map=device_map,
        dtype=dtype,
    )


def free_model(model) -> None:
    import torch

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def postprocess_voice(raw_wav: Path, out_wav: Path) -> None:
    """Trim leading/trailing silence (keeping ~80ms breath room) and add warm podcast EQ + compression."""
    tmp_trim = raw_wav.with_suffix(".trimmed.wav")
    used_src = raw_wav

    if shutil.which("auto-editor"):
        proc = subprocess.run(
            [
                "auto-editor",
                str(raw_wav),
                "--margin",
                "0.08sec",
                "--no-open",
                "-o",
                str(tmp_trim),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode == 0 and tmp_trim.exists() and tmp_trim.stat().st_size > 1000:
            used_src = tmp_trim

    # Warm intimate storytelling mic chain: high-pass 75Hz, slight low-mid warmth, crisp 3.2kHz presence, soft compressor
    af = (
        "silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.05,"
        "areverse,silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.08,areverse,"
        "highpass=f=75,"
        "equalizer=f=185:t=q:w=1.2:g=2.2,"
        "equalizer=f=3200:t=q:w=1.4:g=1.6,"
        "equalizer=f=7200:t=q:w=2.0:g=-1.2,"
        "acompressor=threshold=-20dB:ratio=2.8:attack=12:release=140:makeup=2,"
        "alimiter=limit=0.95"
    )
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(used_src),
            "-af",
            af,
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        shutil.copyfile(used_src, out_wav)
    tmp_trim.unlink(missing_ok=True)


def run_audition(script: dict, out_dir: Path) -> None:
    import soundfile as sf

    vd_cfg = script["voice_design"]["narrator"]
    model = load_qwen(vd_cfg["model"])
    cal_text = vd_cfg["calibration_text"]
    lang = vd_cfg["language"]
    aud_dir = ensure_dir(out_dir / "auditions")

    for idx, instruct in enumerate(vd_cfg["instruct_variants"], start=1):
        print(f"Generating audition candidate #{idx}...")
        wavs, sr = model.generate_voice_design(
            text=cal_text,
            language=lang,
            instruct=instruct,
        )
        raw = aud_dir / f"candidate_{idx}_raw.wav"
        clean = aud_dir / f"candidate_{idx}.wav"
        sf.write(str(raw), wavs[0], sr)
        postprocess_voice(raw, clean)
        raw.unlink(missing_ok=True)
        print(f"  saved {clean}")

    # Also synthesize a distinct archive-quote voice reference (used if QT's original broadcast audio isn't found)
    q_cfg = script["voice_design"]["quote_reader"]
    q_wavs, q_sr = model.generate_voice_design(
        text="There's actually two separate universes. The realer-than-real universe, and the movie universe.",
        language=q_cfg["language"],
        instruct=q_cfg["instruct"],
    )
    q_raw = aud_dir / "quote_reader_raw.wav"
    q_clean = aud_dir / "quote_reader_ref.wav"
    sf.write(str(q_raw), q_wavs[0], q_sr)
    postprocess_voice(q_raw, q_clean)
    q_raw.unlink(missing_ok=True)
    print(f"  saved {q_clean}")

    free_model(model)
    print("\nAuditions complete! Listen to candidate_1.wav .. candidate_3.wav, then run --mode generate --pick <1|2|3>.")


def run_generate(script: dict, out_dir: Path, pick: int, clips_status_path: Path) -> None:
    import soundfile as sf

    vd_cfg = script["voice_design"]["narrator"]
    aud_dir = out_dir / "auditions"
    vo_dir = ensure_dir(out_dir / "vo")
    ref_audio = aud_dir / f"candidate_{pick}.wav"
    quote_ref = aud_dir / "quote_reader_ref.wav"

    if not ref_audio.exists():
        print(f"Ref audio {ref_audio} not found — running audition automatically first.")
        run_audition(script, out_dir)

    clips_status = {}
    if clips_status_path.exists():
        clips_status = json.loads(clips_status_path.read_text(encoding="utf-8"))

    use_real_interview_audio = bool(
        clips_status.get("reel_qt_interview", {}).get("has_real_quote", False)
    )

    model = load_qwen(vd_cfg["base_model"])
    narrator_prompt = model.create_voice_clone_prompt(
        ref_audio=str(ref_audio),
        ref_text=vd_cfg["calibration_text"],
        x_vector_only_mode=False,
    )

    quote_prompt = None
    if not use_real_interview_audio and quote_ref.exists():
        quote_prompt = model.create_voice_clone_prompt(
            ref_audio=str(quote_ref),
            ref_text="There's actually two separate universes. The realer-than-real universe, and the movie universe.",
            x_vector_only_mode=False,
        )

    lang = vd_cfg["language"]
    meta: dict[str, dict] = {}
    for scene in script["scenes"]:
        sid = scene["id"]
        speaker = scene["speaker"]
        text = scene["text"]
        out_wav = vo_dir / f"{sid}.wav"

        if speaker == "tarantino_interview" and use_real_interview_audio:
            raw_clip = Path("assets/clips/reel_qt_interview.mp4")
            print(f"[REAL AUDIO] Extracting Tarantino interview audio for {sid}")
            raw_tmp = vo_dir / f"{sid}_raw.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(raw_clip), "-vn", "-ar", "48000", "-ac", "1", str(raw_tmp),
                ],
                check=False,
            )
            postprocess_voice(raw_tmp, out_wav)
            raw_tmp.unlink(missing_ok=True)
            meta[sid] = {"speaker": "tarantino_real", "wav": str(out_wav), "text": text}
            continue

        prompt = quote_prompt if (speaker == "tarantino_interview" and quote_prompt is not None) else narrator_prompt
        print(f"[SYNTH] {sid} ({speaker}): {text[:64]}...")
        wavs, sr = model.generate_voice_clone(
            text=text,
            language=lang,
            voice_clone_prompt=prompt,
            do_sample=True,
            top_p=0.9,
            temperature=0.72,
            repetition_penalty=1.05,
        )
        raw_tmp = vo_dir / f"{sid}_raw.wav"
        sf.write(str(raw_tmp), wavs[0], sr)
        postprocess_voice(raw_tmp, out_wav)
        raw_tmp.unlink(missing_ok=True)
        meta[sid] = {
            "speaker": "archive_quote" if speaker == "tarantino_interview" else "narrator",
            "wav": str(out_wav),
            "text": text,
        }

    free_model(model)
    (out_dir / "vo_manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"\nSynthesized {len(meta)} voiceover tracks into {vo_dir}/")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", default="script.json")
    parser.add_argument("--out-dir", default="out")
    parser.add_argument("--clips-status", default="out/clips_status.json")
    parser.add_argument("--mode", choices=["audition", "generate"], required=True)
    parser.add_argument("--pick", type=int, default=1)
    args = parser.parse_args()

    script = json.loads(Path(args.script).read_text(encoding="utf-8"))
    out_dir = ensure_dir(Path(args.out_dir))

    if args.mode == "audition":
        run_audition(script, out_dir)
    else:
        run_generate(script, out_dir, max(1, min(3, args.pick)), Path(args.clips_status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
