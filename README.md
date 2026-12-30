# Tarantino's Two Universes — 120s 9:16 Video Essay Studio

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/zeusxtech/tarantino-two-universes/blob/setup-studio/colab/Tarantino_Two_Universes_Studio.ipynb)

Fully automated, **zero-manual-upload** production kit that creates a **90–120s vertical (`1080×1920`, `30fps`)** Reels / YouTube Shorts film essay explaining **Quentin Tarantino's Two-Universe Theory** (*Realer-Than-Real* vs. *Movie-Movie*).

## What's Automated (Zero Manual Clip Uploads)

1. **Multi-source clip fetching** (`scripts/fetch_clips.py`):
   - Verified real YouTube URLs (Miramax, Movieclips, 4K scene uploads, official trailers)
   - Verified **GetYarn** (`getyarn.io`) quote-clip MP4 extraction
   - Automatic `yt-dlp` multi-query fallbacks (`ytsearch5:` + Dailymotion / Internet Archive fallback)
   - Automatic section trimming (`--download-sections`) so only short transformative clips (2–6s) are pulled and normalized for 9:16 split-screens / letterbox cards
   - If the original *The Project* (2016) TV broadcast clip isn't publicly reachable, the script automatically grabs real Quentin Tarantino interview B-roll + switches the quote line to a distinct documentary-quote voice with a Grindhouse quote card.
2. **Human-sounding voiceover** (`scripts/generate_vo.py`):
   - **Qwen3-TTS 1.7B (`VoiceDesign` → `Base` Clone, Apache 2.0)** running on a free **Google Colab T4 GPU**
   - Auditions 3 witty movie-buff narrator takes inline, locks your chosen voice prompt once, and synthesizes every line consistently
   - Auto-trims dead air and applies warm studio EQ, compression, and `-14 LUFS` loudness mastering
3. **Music & Grindhouse SFX** (`scripts/generate_sfx.py`):
   - Auto-fetches royalty-free retro surf/western music from **Mixkit** (with procedural retro guitar/bass groove fallback if blocked)
   - Synthesizes film splice, shutter snap, whoosh, cinema boom, and vinyl-scratch SFX via FFmpeg
4. **Word-synced kinetic captions** (`scripts/build_captions.py`):
   - `faster-whisper` word-level timestamps → `out/captions.json` + `out/captions.srt`
   - Reels/Shorts safe-zone aware (bottom `340px`, right `130px` clear)
5. **Grindhouse 9:16 render** (`templates/hyperframes/` + `scripts/render_fallback_ffmpeg.py`):
   - Primary renderer: **HyperFrames + GSAP** (35mm film grain, Kill Bill yellow & crimson cards, top/bottom split-screens, animated SVG red-string conspiracy map, word-by-word yellow pop captions)
   - Automatic backup renderer: pure **FFmpeg + ASS** kinetic subtitles if headless Chrome hits Colab limits

## Credits & Skill Patterns Used

- **Core Pipeline:** `zeusxtech/video-toolkit` (`video-pipeline`) & `OpenMontageInc/OpenMontage` (`openmontage`)
- **Renderer:** [`heygen-com/hyperframes`](https://github.com/heygen-com/hyperframes) (Apache 2.0)
- **Media & Quote-Clip Sourcing Patterns:** [`playlikeboy/video-studio`](https://github.com/playlikeboy/video-studio), [`kelciour/playphrase`](https://github.com/kelciour/playphrase), [`zhangzhanglaila/ai-montage-agent`](https://github.com/zhangzhanglaila/ai-montage-agent)
- **Pacing / Safe Zones / Motion Craft:** [`Viprasol-Tech/claude-video-editing-skills`](https://github.com/Viprasol-Tech/claude-video-editing-skills), [`iamaanahmad/agents-video-editing-skills`](https://github.com/iamaanahmad/agents-video-editing-skills), [`sanky369/yt-hyperframes-agent`](https://github.com/sanky369/yt-hyperframes-agent)
- **TTS:** [`QwenLM/Qwen3-TTS`](https://github.com/QwenLM/Qwen3-TTS) (Apache 2.0)

## Quick Start (Google Colab Free T4 GPU)

1. Zip this folder (or upload it to your Google Drive).
2. Open `colab/Tarantino_Two_Universes_Studio.ipynb` in Google Colab.
3. Select **Runtime → Change runtime type → T4 GPU**.
4. Run **Box 1 → Box 7** in order. Box 4 plays 3 narrator auditions right in the browser so you pick your favorite; everything else runs completely automatically and downloads `final_9x16.mp4` + `captions.srt`.

## Local Validation (No GPU Needed)

```bash
python3 scripts/validate_project.py
python3 scripts/build_timeline.py --dry-run
```
