#!/usr/bin/env python3
"""autoclip.py - automated long-form -> Shorts clipper.

  clip  <youtube-url | file>   download, transcribe (Grok), pick (Muse), cut + flag clips
  watch                        poll your watch list; when a video's views/hour pass the
                               threshold, run `clip` on it automatically

Setup:  pip install requests openai ; install ffmpeg + yt-dlp
Keys :  XAI_API_KEY (Grok), MODEL_API_KEY (Meta Model API / Muse), YT_API_KEY (YouTube Data API)
Files:  config.json (created on first run), channels.txt (one @handle or UC... id per line)

Only clip videos you own or have written permission to use.
"""
import argparse, csv, json, os, re, subprocess, sys, time
from datetime import datetime, timezone
import requests

DEFAULT_CFG = {
    "stt_url": "https://api.x.ai/v1/stt", "stt_model": "grok-voice-transcribe-2.0",
    "muse_base": "https://api.meta.ai/v1", "muse_model": "muse-spark-1.3",
    "clip_min": 15, "clip_max": 20, "clips_per_video": 8,
    "chunk_minutes": 20, "chunk_overlap_minutes": 2, "chunk_if_longer_minutes": 30,
    "min_views": 200000, "min_views_per_hour": 100000, "max_age_hours": 48,
    "recent_per_channel": 5, "use_heatmap": True, "heat_weight": 0.6, "require_heatmap": False, "heat_peaks": 6, "out_dir": "output", "vertical": True, "captions": True,
}

def load_cfg():
    if not os.path.exists("config.json"):
        json.dump(DEFAULT_CFG, open("config.json", "w"), indent=2)
    cfg = dict(DEFAULT_CFG); cfg.update(json.load(open("config.json")))
    return cfg

def sh(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)

def need(key):
    if key not in os.environ: sys.exit(f"Set the {key} environment variable first.")
    return os.environ[key]

def read_json(p, default):
    return json.load(open(p)) if os.path.exists(p) else default

def vid_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", url)
    return m.group(1) if m else re.sub(r"\W", "_", os.path.basename(url))

# ---------- download + transcribe ----------
def download(url, work):
    if os.path.isfile(url): return url
    out = os.path.join(work, vid_id(url) + ".mp4")
    if not os.path.exists(out):
        sh(["yt-dlp", "-f", "bv*[height<=1080]+ba/b", "--merge-output-format", "mp4", "-o", out, url])
    return out

def transcribe(video, cfg, work):
    cache = os.path.join(work, "transcript.json")
    if os.path.exists(cache): return json.load(open(cache))
    mp3 = os.path.join(work, "audio.mp3")
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", mp3])
    with open(mp3, "rb") as f:
        r = requests.post(cfg["stt_url"], headers={"Authorization": f"Bearer {need('XAI_API_KEY')}"},
                          files={"file": f}, data={"model": cfg["stt_model"], "format": "true"}, timeout=900)
    r.raise_for_status()
    data = r.json(); json.dump(data, open(cache, "w"))
    return data

def to_segments(data):
    segs = data.get("segments")
    if segs:
        return [(float(s["start"]), float(s["end"]), (s.get("text") or "").strip()) for s in segs]
    out, cur, st = [], [], None
    for w in data.get("words", []):
        if st is None: st = float(w["start"])
        cur.append(w.get("word") or w.get("text", ""))
        if len(cur) >= 14 or re.search(r"[.!?]$", cur[-1]):
            out.append((st, float(w["end"]), " ".join(cur))); cur, st = [], None
    if cur: out.append((st, float(data["words"][-1]["end"]), " ".join(cur)))
    return out

# ---------- pick with Muse ----------
def chunks(segs, cfg):
    total = segs[-1][1] if segs else 0
    if total <= cfg["chunk_if_longer_minutes"] * 60: return [segs]
    size, ov = cfg["chunk_minutes"] * 60, cfg["chunk_overlap_minutes"] * 60
    out, t = [], 0
    while t < total:
        out.append([s for s in segs if s[1] > t and s[0] < t + size]); t += size - ov
    return out

def muse(prompt, cfg):
    from openai import OpenAI
    c = OpenAI(base_url=cfg["muse_base"], api_key=need("MODEL_API_KEY"))
    r = c.chat.completions.create(model=cfg["muse_model"], messages=[{"role": "user", "content": prompt}])
    return r.choices[0].message.content

def parse_json_list(txt):
    m = re.search(r"\[.*\]", txt, re.S)
    try: return json.loads(m.group(0)) if m else []
    except json.JSONDecodeError: return []

def pick(segs, cfg, heat=None):
    lo, hi, n = cfg["clip_min"], cfg["clip_max"], cfg["clips_per_video"]
    cands = []
    hot = ""
    if heat:
        zones = "\n".join(f"[{m - 15:.0f}-{m + 15:.0f}] replay={v:.2f}"
                          for m, v in heat_peaks(heat, 10, 20))
        hot = ("\n\nMOST-REPLAYED ZONES (viewers replayed these most, 1.0 = peak). Strongly prefer "
               "moments that overlap these zones:\n" + zones)
    for part in chunks(segs, cfg):
        lines = "\n".join(f"[{s:.1f}-{e:.1f}] {t}" for s, e, t in part)
        prompt = (
            "You are a YouTube Shorts editor. First decide the video type (podcast, interview, vlog, "
            "tutorial, stream...) and tune your picks to it. Then choose up to "
            f"{n} standalone moments: strong hooks, emotional peaks, bold opinions, reveals, conflict, "
            f"quotable lines, story peaks. Each must be {lo}-{hi} seconds, start at the beginning of a "
            "sentence and end at the end of one, and make sense without context. "
            'Return ONLY a JSON list: [{"start":float,"end":float,"score":0-100,"title":str,'
            '"hook":str,"reason":str}]' + hot + "\n\nTRANSCRIPT:\n" + lines)
        cands += parse_json_list(muse(prompt, cfg))
    return cands

def snap(c, segs, cfg):
    lo, hi = cfg["clip_min"], cfg["clip_max"]
    s = min(segs, key=lambda x: abs(x[0] - float(c["start"])))[0]
    e = min(segs, key=lambda x: abs(x[1] - float(c["end"])))[1]
    if e - s > hi: e = s + hi
    if e - s < lo: e = s + lo
    c["start"], c["end"] = round(s, 2), round(e, 2)
    return c

def dedupe(cands, limit):
    keep = []
    for c in sorted(cands, key=lambda x: -float(x.get("score", 0))):
        ok = True
        for k in keep:
            ov = min(c["end"], k["end"]) - max(c["start"], k["start"])
            if ov > 0.2 * min(c["end"] - c["start"], k["end"] - k["start"]): ok = False; break
        if ok: keep.append(c)
        if len(keep) >= limit: break
    return sorted(keep, key=lambda x: x["start"])

def flag(d, cfg):
    if cfg["clip_min"] <= d <= cfg["clip_max"]: return "SHORT 15-20s"
    return "Shorts (<=60s)" if d <= 60 else "long"


# ---------- most-replayed heatmap ----------
def get_heatmap(url, work):
    p = os.path.join(work, "heatmap.json")
    if os.path.exists(p): return json.load(open(p))
    h = []
    if not os.path.isfile(url):
        try:
            r = subprocess.run(["yt-dlp", "--skip-download", "--print", "%(heatmap)j", url],
                               capture_output=True, text=True, timeout=120)
            h = json.loads(r.stdout.strip() or "null") or []
        except Exception:
            h = []
    if h: json.dump(h, open(p, "w"))
    return h

def heat_avg(h, s, e):
    tot = w = 0.0
    for b in h:
        ov = min(e, b["end_time"]) - max(s, b["start_time"])
        if ov > 0: tot += ov * b["value"]; w += ov
    return tot / w if w else 0.0

def heat_peaks(h, n, span):
    best, used = [], []
    for b in sorted(h, key=lambda x: -x["value"]):
        mid = (b["start_time"] + b["end_time"]) / 2
        if all(abs(mid - u) > span for u in used):
            used.append(mid); best.append((mid, b["value"]))
        if len(best) >= n: break
    return best

def apply_heat(cands, h, segs, cfg):
    if not h: return cands
    span = cfg["clip_max"]
    for mid, val in heat_peaks(h, cfg["heat_peaks"], span):
        s = mid - span / 2
        cands.append({"start": max(s, 0), "end": max(s, 0) + span, "score": 50,
                      "title": "Most-replayed moment", "hook": "", "reason": f"replay peak {val:.2f}"})
    for c in cands:
        c = snap(c, segs, cfg)
        c["replay"] = round(heat_avg(h, c["start"], c["end"]), 3)
        llm = float(c.get("score", 0))
        c["llm_score"] = llm
        c["score"] = round(100 * (cfg["heat_weight"] * c["replay"] + (1 - cfg["heat_weight"]) * llm / 100), 1)
    return cands

# ---------- cut ----------
def srt_time(t):
    h, r = divmod(t, 3600); m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"

def write_srt(segs, s, e, path):
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        for a, b, t in segs:
            if b > s and a < e and t:
                n += 1
                f.write(f"{n}\n{srt_time(max(a, s) - s)} --> {srt_time(min(b, e) - s)}\n{t}\n\n")
    return n

def cut(video, segs, c, outdir, name, cfg):
    s, e = c["start"], c["end"]
    out = f"{name}.mp4"
    vf = []
    if cfg["vertical"]: vf.append("crop=ih*9/16:ih,scale=1080:1920")
    if cfg["captions"] and write_srt(segs, s, e, os.path.join(outdir, name + ".srt")):
        vf.append(f"subtitles={name}.srt:force_style='FontSize=14,Alignment=2,Outline=2'")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(s), "-to", str(e), "-i", os.path.abspath(video)]
    if vf: cmd += ["-vf", ",".join(vf)]
    cmd += ["-c:v", "libx264", "-c:a", "aac", out]
    try: sh(cmd, cwd=outdir)
    except subprocess.CalledProcessError:
        cmd2 = [x for x in cmd if x not in ("-vf", ",".join(vf))] if vf else cmd
        sh(cmd2, cwd=outdir)
    return os.path.join(outdir, out)

def run_clip(url, cfg):
    vid = vid_id(url)
    work = os.path.join(cfg["out_dir"], vid); os.makedirs(work, exist_ok=True)
    video = download(url, work)
    segs = to_segments(transcribe(video, cfg, work))
    pp = os.path.join(work, "picks.json")
    heat = get_heatmap(url, work) if cfg["use_heatmap"] else []
    if cfg["require_heatmap"] and not heat:
        print("No most-replayed data yet for", vid); return None
    print(f"most-replayed data: {'yes (' + str(len(heat)) + ' bins)' if heat else 'not available, using AI picks only'}")
    cands = read_json(pp, None)
    if cands is None: cands = pick(segs, cfg, heat); json.dump(cands, open(pp, "w"))
    cands = [c for c in cands if "start" in c and "end" in c]
    cands = apply_heat(cands, heat, segs, cfg) if heat else [snap(c, segs, cfg) for c in cands]
    picks = dedupe(cands, cfg["clips_per_video"])
    rows = []
    for i, c in enumerate(picks, 1):
        d = c["end"] - c["start"]
        f = cut(video, segs, c, work, f"{vid}_clip{i:02d}", cfg)
        rows.append([vid, i, c["start"], c["end"], round(d, 1), flag(d, cfg), c.get("score"), c.get("replay"),
                     c.get("title"), c.get("hook"), c.get("reason"), f])
        print(f"[{flag(d, cfg)}] {vid} clip{i:02d} {c['start']}-{c['end']}s score={c.get('score')} replay={c.get('replay')} {c.get('title','')}")
    with open(os.path.join(work, "clips.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["video", "id", "start", "end", "dur", "flag", "score", "replay", "title", "hook", "reason", "file"])
        w.writerows(rows)
    return rows

# ---------- watch (trigger) ----------
YT = "https://www.googleapis.com/youtube/v3"

def yt_get(path, **params):
    params["key"] = need("YT_API_KEY")
    r = requests.get(f"{YT}/{path}", params=params, timeout=30); r.raise_for_status()
    return r.json()

def uploads_playlist(ch):
    p = {"part": "contentDetails"}
    p["id" if ch.startswith("UC") else "forHandle"] = ch
    items = yt_get("channels", **p).get("items", [])
    return items[0]["contentDetails"]["relatedPlaylists"]["uploads"] if items else None

def run_watch(cfg):
    chans = [l.strip() for l in open("channels.txt") if l.strip() and not l.startswith("#")]
    done = read_json("done.json", [])
    now = datetime.now(timezone.utc)
    for ch in chans:
        try:
            pl = uploads_playlist(ch)
            if not pl: print("no channel", ch); continue
            items = yt_get("playlistItems", part="contentDetails", playlistId=pl,
                           maxResults=cfg["recent_per_channel"]).get("items", [])
            ids = [i["contentDetails"]["videoId"] for i in items]
            if not ids: continue
            vids = yt_get("videos", part="statistics,snippet", id=",".join(ids)).get("items", [])
            for v in vids:
                vid = v["id"]
                if vid in done: continue
                pub = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
                age = max((now - pub).total_seconds() / 3600, 0.25)
                views = int(v["statistics"].get("viewCount", 0))
                vph = views / age
                print(f"{ch} {vid} views={views} age={age:.1f}h vph={vph:,.0f}")
                if age <= cfg["max_age_hours"] and views >= cfg["min_views"] and vph >= cfg["min_views_per_hour"]:
                    print("TRIGGER ->", vid)
                    try:
                        res = run_clip(f"https://www.youtube.com/watch?v={vid}", cfg)
                        if res is not None:
                            done.append(vid); json.dump(done, open("done.json", "w"))
                    except Exception as ex:
                        print("clip failed", vid, ex)
        except Exception as ex:
            print("channel failed", ch, ex)

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("clip"); c.add_argument("url")
    sub.add_parser("watch")
    a = ap.parse_args(); cfg = load_cfg()
    if a.cmd == "clip": run_clip(a.url, cfg)
    else: run_watch(cfg)

if __name__ == "__main__":
    main()
