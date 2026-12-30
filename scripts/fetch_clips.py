#!/usr/bin/env python3
"""
Automated multi-source clip acquisition & FFmpeg normalization.
Zero manual clip uploads required.

Cascade per clip:
  1. Verified direct YouTube URLs via yt-dlp (--download-sections short window)
  2. Verified GetYarn quote-clip pages (standard HTTP og:video / <video> MP4)
  3. yt-dlp multi-query ytsearch5: fallback
  4. Dailymotion / generic yt-dlp fallback for interview clip
  5. Styled Grindhouse slate fallback (only if every internet source fails)

Writes out/clips_status.json consumed by generate_vo.py and build_timeline.py.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def run(cmd: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def probe_duration(video_path: Path) -> float:
    proc = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        timeout=30,
    )
    if proc.returncode == 0:
        try:
            return float(proc.stdout.strip())
        except ValueError:
            pass
    return 0.0


def probe_has_audio(video_path: Path) -> bool:
    proc = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        timeout=30,
    )
    return proc.returncode == 0 and bool(proc.stdout.strip())


def download_getyarn_mp4(page_url: str, dest: Path) -> bool:
    """Fetch a public GetYarn clip page and extract og:video / video src MP4.
    Never bypasses CAPTCHAs or bot challenges."""
    req = urllib.request.Request(page_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            if resp.status != 200:
                return False
            body = resp.read().decode("utf-8", errors="ignore")
    except (urllib.error.URLError, TimeoutError):
        return False

    lower = body.lower()
    if any(marker in lower for marker in ("cf-challenge", "captcha", "verify you are human")):
        return False

    patterns = [
        r'<meta[^>]+property=["\']og:video(?::secure_url|:url)?["\'][^>]+content=["\'](https?://[^"\']+\.mp4[^"\']*)["\']',
        r'<source[^>]+src=["\'](https?://[^"\']+\.mp4[^"\']*)["\']',
        r'(https://y\.yarn\.co/[a-zA-Z0-9\-_]+\.mp4)',
    ]
    mp4_url = None
    for pat in patterns:
        m = re.search(pat, body, flags=re.IGNORECASE)
        if m:
            mp4_url = html.unescape(m.group(1))
            break

    if not mp4_url:
        return False

    vreq = urllib.request.Request(
        mp4_url,
        headers={"User-Agent": USER_AGENT, "Referer": "https://getyarn.io/"},
    )
    try:
        with urllib.request.urlopen(vreq, timeout=45) as resp:
            if resp.status != 200:
                return False
            data = resp.read()
            if len(data) < 40_000:
                return False
            dest.write_bytes(data)
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


def ytdlp_base_cmd(cookies: Path | None) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-warnings",
        "--geo-bypass",
        "--retries",
        "2",
        "--socket-timeout",
        "25",
    ]
    if cookies and cookies.exists():
        cmd.extend(["--cookies", str(cookies)])
    return cmd


def download_via_ytdlp(
    target: str,
    dest_stem: Path,
    start_s: float,
    dur_s: float,
    is_search: bool,
    cookies: Path | None,
) -> Path | None:
    """Download a trimmed section via yt-dlp. Falls back to full clip <= 5 min if section fetch fails."""
    out_tmpl = str(dest_stem) + ".%(ext)s"
    for old in dest_stem.parent.glob(dest_stem.name + ".*"):
        if old.suffix in {".mp4", ".mkv", ".webm", ".part"}:
            old.unlink(missing_ok=True)

    fmt = "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[height<=720]/best"
    end_s = start_s + max(dur_s + 3.0, 8.0)

    def pick_downloaded() -> Path | None:
        for ext in (".mp4", ".mkv", ".webm"):
            cand = dest_stem.with_suffix(ext)
            if cand.exists() and cand.stat().st_size > 30_000:
                return cand
        return None

    # Attempt 1: trimmed section (fast, tiny download)
    cmd = ytdlp_base_cmd(cookies) + [
        "-f",
        fmt,
        "--merge-output-format",
        "mp4",
        "--download-sections",
        f"*{max(0.0, start_s):.1f}-{end_s:.1f}",
        "--force-keyframes-at-cuts",
        "-o",
        out_tmpl,
    ]
    if is_search:
        cmd.extend(["--match-filter", "duration > 15 & duration < 900", "--max-downloads", "1"])
    cmd.append(target)

    try:
        proc = run(cmd, timeout=120)
        got = pick_downloaded()
        if got:
            return got
        # yt-dlp returns non-zero when --max-downloads stops a search after 1 hit
        if proc.returncode == 101 and got:
            return got
    except subprocess.TimeoutExpired:
        pass

    # Attempt 2: plain short-video fetch without --download-sections
    cmd2 = ytdlp_base_cmd(cookies) + [
        "-f",
        "b[height<=720][ext=mp4]/b[height<=720]/best[height<=720]",
        "--match-filter",
        "duration > 8 & duration < 420",
        "-o",
        out_tmpl,
    ]
    if is_search:
        cmd2.extend(["--max-downloads", "1"])
    cmd2.append(target)

    try:
        run(cmd2, timeout=120)
        got = pick_downloaded()
        if got:
            return got
    except subprocess.TimeoutExpired:
        pass

    return None


def target_dimensions(framing: str) -> tuple[int, int]:
    if framing in {"split_top", "split_bottom"}:
        return (1080, 760)
    if framing == "interview_frame":
        return (980, 620)
    if framing == "single_freeze":
        return (980, 760)
    return (1080, 720)


def normalize_clip(
    raw_path: Path,
    out_path: Path,
    framing: str,
    target_dur_s: float,
    start_s: float,
    mute_audio: bool,
) -> bool:
    w, h = target_dimensions(framing)
    raw_dur = probe_duration(raw_path)
    seek = 0.0
    if raw_dur > target_dur_s + 2.5 and start_s > 0:
        # Only seek inside the raw file if it's actually longer than start_s
        seek = min(start_s, max(0.0, raw_dur - target_dur_s - 0.5))

    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1,fps=30,format=yuv420p"
    )
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if seek > 0.2:
        cmd.extend(["-ss", f"{seek:.2f}"])
    cmd.extend(["-i", str(raw_path), "-t", f"{target_dur_s + 1.5:.2f}", "-vf", vf])
    cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart"])
    if mute_audio or not probe_has_audio(raw_path):
        cmd.append("-an")
    else:
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"])
    cmd.append(str(out_path))

    proc = run(cmd, timeout=120)
    return proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 20_000


def make_grindhouse_slate(out_path: Path, movie: str, framing: str, dur_s: float) -> bool:
    """Create a stylized film-card fallback ONLY if all online sources fail."""
    w, h = target_dimensions(framing)
    safe_title = re.sub(r"[^A-Za-z0-9 &:'\-\.\(\)]+", " ", movie)[:44]
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=#14110f:s={w}x{h}:r=30:d={dur_s:.2f}",
        "-vf",
        (
            "noise=alls=14:allf=t,"
            f"drawbox=x=24:y=24:w={w-48}:h={h-48}:color=#F5C400@0.85:t=6,"
            f"drawtext=text='ARCHIVE REEL':fontcolor=#F5C400:fontsize=52:x=(w-text_w)/2:y=(h/2)-54,"
            f"drawtext=text='{safe_title}':fontcolor=#F4EFE6:fontsize=28:x=(w-text_w)/2:y=(h/2)+18,"
            "format=yuv420p"
        ),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-an",
        str(out_path),
    ]
    return run(cmd, timeout=45).returncode == 0


def check_interview_quote_match(video_path: Path) -> tuple[bool, str]:
    """Use faster-whisper (if installed) to verify whether the interview clip
    actually contains Tarantino's 'two separate universes' / 'movie universe' quote."""
    if not probe_has_audio(video_path):
        return False, ""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        return False, ""

    tmp_wav = video_path.with_suffix(".check.wav")
    proc = run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-t",
            "180",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(tmp_wav),
        ],
        timeout=60,
    )
    if proc.returncode != 0 or not tmp_wav.exists():
        return False, ""

    try:
        model = WhisperModel("base", compute_type="int8")
        segments, _ = model.transcribe(str(tmp_wav), language="en")
        full = " ".join(s.text.strip() for s in segments)
    except Exception:
        return False, ""
    finally:
        tmp_wav.unlink(missing_ok=True)

    lower = full.lower()
    hits = sum(
        1
        for kw in ("two separate universes", "separate universe", "realer than real", "movie universe", "kill bill")
        if kw in lower
    )
    return hits >= 2, full[:400]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="clips_manifest.json")
    parser.add_argument("--raw-dir", default="work/raw_clips")
    parser.add_argument("--out-dir", default="assets/clips")
    parser.add_argument("--status-out", default="out/clips_status.json")
    parser.add_argument("--cookies", default="")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    raw_dir = ensure_dir(Path(args.raw_dir))
    out_dir = ensure_dir(Path(args.out_dir))
    ensure_dir(Path(args.status_out).parent)
    cookies = Path(args.cookies) if args.cookies else None

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("ERROR: ffmpeg/ffprobe not found on PATH.", file=sys.stderr)
        return 1

    results: dict[str, Any] = {}
    for entry in manifest["clips"]:
        cid = entry["clip_id"]
        movie = entry["movie"]
        dur_s = float(entry["target_duration_s"])
        framing = entry["framing"]
        mute_audio = bool(entry.get("mute_audio", True))
        is_interview = bool(entry.get("is_interview", False))
        final_clip = out_dir / f"{cid}.mp4"

        if args.skip_existing and final_clip.exists() and final_clip.stat().st_size > 25_000:
            print(f"[SKIP] {cid} (already exists)")
            results[cid] = {
                "status": "ready",
                "source": "cached",
                "path": str(final_clip),
                "duration_s": round(probe_duration(final_clip), 2),
                "has_real_quote": False,
            }
            continue

        print(f"\n==> Fetching {cid} ({movie})")
        raw_found: Path | None = None
        used_source = "none"
        raw_seek = float(entry.get("start_offset_s", 0.0))

        for src in entry["sources"]:
            stype = src["type"]
            stem = raw_dir / f"{cid}_raw"
            if stype == "getyarn":
                cand = stem.with_suffix(".mp4")
                print(f"    try getyarn: {src['url']}")
                if download_getyarn_mp4(src["url"], cand):
                    raw_found = cand
                    raw_seek = 0.0
                    used_source = src["url"]
                    break
            elif stype == "youtube":
                s_start = float(src.get("start_s", entry.get("start_offset_s", 0.0)))
                print(f"    try youtube: {src['url']} @{s_start:.0f}s")
                got = download_via_ytdlp(
                    src["url"],
                    stem,
                    start_s=s_start,
                    dur_s=max(dur_s, 12.0 if is_interview else dur_s),
                    is_search=False,
                    cookies=cookies,
                )
                if got:
                    raw_found = got
                    # Downloaded section already starts near s_start; avoid double seeking
                    raw_seek = 0.0
                    used_source = src["url"]
                    break
            elif stype == "ytdlp_search":
                print(f"    try search:  {src['query']}")
                got = download_via_ytdlp(
                    src["query"],
                    stem,
                    start_s=0.0 if is_interview else 10.0,
                    dur_s=20.0 if is_interview else dur_s,
                    is_search=True,
                    cookies=cookies,
                )
                if got:
                    raw_found = got
                    raw_seek = 0.0
                    used_source = src["query"]
                    break

        if raw_found and normalize_clip(raw_found, final_clip, framing, dur_s, raw_seek, mute_audio):
            has_real_quote = False
            quote_transcript = ""
            if is_interview:
                has_real_quote, quote_transcript = check_interview_quote_match(raw_found)
                print(
                    f"    interview quote detected: {has_real_quote}"
                    + (f" ({quote_transcript[:90]}...)" if quote_transcript else " (will use Archive Quote voice over real QT interview video)")
                )
            print(f"[OK]   {cid} -> {final_clip} ({probe_duration(final_clip):.1f}s) from {used_source}")
            results[cid] = {
                "status": "ready",
                "source": used_source,
                "path": str(final_clip),
                "duration_s": round(probe_duration(final_clip), 2),
                "has_real_quote": has_real_quote,
                "quote_transcript": quote_transcript,
            }
        else:
            print(f"[SLATE] {cid} — all online sources failed; generating Grindhouse archive card")
            ok = make_grindhouse_slate(final_clip, movie, framing, dur_s)
            results[cid] = {
                "status": "slate" if ok else "missing",
                "source": "grindhouse_slate",
                "path": str(final_clip),
                "duration_s": dur_s,
                "has_real_quote": False,
            }

    Path(args.status_out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    ready_count = sum(1 for v in results.values() if v["status"] == "ready")
    slate_count = sum(1 for v in results.values() if v["status"] == "slate")
    print(f"\nDone: {ready_count}/{len(results)} real clips ready, {slate_count} Grindhouse slates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
