---
name: youtube-clip-generator
description: Turns a long-form YouTube video into flagged 15-20 second Shorts clips (transcribe, pick highlights, cut, caption, 9:16 crop) and can watch a channel list for videos whose views per hour pass a threshold. Use when the user asks to clip a YouTube video, make Shorts from a long video, find highlight moments, or set up the clip trigger. Do not use for videos the user does not own or lacks permission to clip.
---

# YouTube Clip Generator

Bundled script: `scripts/autoclip.py` (Python 3.10+, needs ffmpeg and yt-dlp on PATH; `pip install requests openai`).

## Before starting, confirm with the user
1. The video is theirs, or they have written permission, or it is in a paid clipping program. If not, stop and say why.
2. These env vars are set: `XAI_API_KEY` (Grok STT), `MODEL_API_KEY` (Meta Model API / Muse), and `YT_API_KEY` (only for watch mode). Never print or commit keys.
3. Whether they want vertical 9:16 and burned-in captions (default: both on in `config.json`).

## Workflow: clip one video
1. Copy `scripts/autoclip.py` into the working folder if it is not there.
2. Run `python autoclip.py clip "<youtube-url-or-file>"`.
3. Read `output/<video-id>/clips.csv`. Report each clip: start, end, duration, flag, score, replay, title, hook.
4. Flags: `SHORT 15-20s` = target length; `Shorts (<=60s)` = still valid for Shorts; `long` = too long.
5. If a stage fails, read the error, fix the script (STT response fields are the most likely mismatch), rerun. Transcripts and picks are cached, so reruns cost nothing.
6. Put the finished clips in `output/<video-id>/` for the user to review. Do not upload anything unless the user approves each clip.

## How the ranking works
- YouTube's "Most replayed" graph splits a video into about 100 equal slices and scores how often viewers rewatch each one. YouTube's official API doesn't offer it; yt-dlp can read it from the page and return a `heatmap` field.
- The script fetches the heatmap for each video and tells Muse which zones were replayed most, asking Muse to prefer moments in those zones.
- It adds any replay peaks Muse missed as extra candidates.
- Each clip gets a final score: 60% replay strength and 40% Muse's own score. The `heat_weight` setting in `config.json` controls the mix.
- Overlapping clips are dropped, so you don't get three versions of the same peak.
- `clips.csv` has a `replay` column from 0 to 1 so you can see why each clip ranked.
- If no heatmap is available, ranking falls back to Muse's picks only, unless `require_heatmap` is true.

## Workflow: watch mode (trigger)
1. Create `channels.txt` with one `@handle` or `UC...` channel ID per line, only permitted channels.
2. Tune `config.json`: `min_views`, `min_views_per_hour`, `max_age_hours`.
3. Run `python autoclip.py watch`. It triggers `clip` when views per hour and views pass the thresholds, and records finished IDs in `done.json`.
4. To schedule, suggest cron, Windows Task Scheduler, or a GitHub Actions workflow every 30 minutes with keys stored as secrets.

## Rules
- Add the user's own commentary, hook text or editing to every clip; plain re-uploads risk YouTube's reused content policy.
- Prefer playlistItems and videos.list over search.list to save YouTube API quota.
- Keep changes small; run the script after each change.
- Costs are small (Grok STT about $0.10 per audio hour; Muse Spark tokens), but remind the user an API key needs billing set up with Meta.

## Good first improvements
Face-aware 9:16 crop, word-level captions, a `review` command sorted by score, approved-only upload.

## Signature enhancement style (BhaskarPlayz, added Dec 17, 2026)
After base clips are cut, produce enhanced versions (never overwrite base clips) in `output/<video-id>/enhanced/`:
- Emotional background score: original synthesized music only (no copyrighted tracks), slow minor-key piano/pad, mixed low under speech with fades, varied slightly per clip.
- Emoji captions: large animated emoji overlays matched to each clip's emotion/hook, pop-in at hook and mid-clip, clear of the speaker's face and burned-in captions. Verify color emoji render (no tofu).
- Black-and-white to color transitions where they fit: start desaturated for somber/warning hooks, bloom to color at the reveal/punchline.
- No watermark (removed at user request Dec 17, 2026).
- Signature gradient frame and animated progress bar at the very bottom.
- Keep 1080x1920 H.264+AAC, same durations; verify with ffprobe and a contact sheet.
- Default set size when the user asks for a series: 15 clips per video, top clip published first, then one per day.

## Approved final format (Dec 17, 2026)
User rejected AI-voiceover commentary (too wordy, voice sounded bad). Final format for all Shorts:
- Plain enhanced clip, 15-20 seconds total, 1080x1920, burned captions + hook overlay, emoji pop-ins, B&W-to-color ramp, original synthesized score low under speech, gradient frame, progress bar.
- NO watermark, NO voiceover.
- Each clip gets a long story caption file (`final/captions/<id>_clipNN_caption.txt`): title with emoji + #Shorts, 4-5 original paragraphs with context and the answer/takeaway from surrounding transcript, credit + link to original episode, hashtags, pinned-comment question.
- Output finals to `output/<video-id>/final/` as `<id>_clipNN_final.mp4`; zip videos+captions per set.
- Channel: AI Analyst Academy (@AIAnalystAcademy), not BhaskarPlayz. Schedule top-scored first, 3/day slots 9am/12pm/6pm ET when multiple series run.
- Sample first for any format change; render the rest only after user approval. Show the sample video in chat.
- Maintain `content-inventory.md` listing every clip, status, and ideas backlog.
- Rights: user confirmed Dec 17, 2026 they do NOT have permission for third-party source videos; never promise clips are copyright-safe. Credit/link originals in every description. Own-footage reels (e.g. weight-loss journey) are preferred where possible.
