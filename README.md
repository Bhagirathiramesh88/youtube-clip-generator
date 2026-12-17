# YouTube Clip Generator

Turns a long-form YouTube video into flagged 15–20 second Shorts clips: transcribe, pick highlights, cut, caption, and 9:16 crop. It can also watch a channel list for videos whose views per hour pass a threshold.

Only clip videos you own, have written permission to use, or that are in a paid clipping program. Do not upload clips without reviewing and approving each one.

## Setup

Requirements: Python 3.10+, `ffmpeg`, and `yt-dlp` on PATH.

```bash
pip install -r requirements.txt
```

Set these environment variables (never commit keys):

- `XAI_API_KEY` — Grok speech-to-text
- `MODEL_API_KEY` — Meta Model API / Muse, for picking highlights
- `YT_API_KEY` — YouTube Data API, only for watch mode

## Clip one video

```bash
python scripts/autoclip.py clip "<youtube-url-or-file>"
```

Results land in `output/<video-id>/`, including `clips.csv` with start, end, duration, flag, score, replay, title, and hook for each clip.

Flags: `SHORT 15-20s` is the target length, `Shorts (<=60s)` is still valid for Shorts, and `long` is too long.

## How the ranking works

- YouTube's "Most replayed" graph splits a video into about 100 equal slices and scores how often viewers rewatch each one. YouTube's official API doesn't offer it; yt-dlp can read it from the page and return a `heatmap` field.
- The script fetches the heatmap and tells Muse which zones were replayed most, asking Muse to prefer moments in those zones.
- It adds any replay peaks Muse missed as extra candidates.
- Each clip gets a final score: 60% replay strength and 40% Muse's own score. The `heat_weight` setting in `config.json` controls the mix.
- Overlapping clips are dropped, so you don't get three versions of the same peak.
- `clips.csv` has a `replay` column from 0 to 1 so you can see why each clip ranked.
- If no heatmap is available, ranking falls back to Muse's picks only, unless `require_heatmap` is true.

## Watch mode

Add one permitted `@handle` or `UC...` channel ID per line to `channels.txt`, tune `min_views`, `min_views_per_hour`, and `max_age_hours` in `config.json`, then run:

```bash
python scripts/autoclip.py watch
```

It triggers `clip` when views and views-per-hour pass the thresholds, and records finished video IDs in `done.json`. Schedule it with cron, Windows Task Scheduler, or GitHub Actions every 30 minutes, with keys stored as secrets.

## Skill

`SKILL.md` in this repo is the Muse skill definition for this workflow, so an agent can run it end to end: confirm permission, confirm keys are set, clip or watch, report clips from `clips.csv`, and never upload without approval.

## Notes

- Add your own commentary, hook text, or editing to every clip; plain re-uploads risk YouTube's reused content policy.
- Transcripts and picks are cached, so reruns cost nothing.
- Costs are small (Grok STT about $0.10 per audio hour, plus Muse Spark tokens), but an API key needs billing set up with Meta.
