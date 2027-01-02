#!/usr/bin/env bash
# One command from repo data to final.mp4 + 720p copy:   bash video/build.sh [--recapture S4a,S4b]
# (re)capture -> facts -> narration lines -> voice takes (cached) -> timeline -> captions -> render -> music/sfx
# -> mix -> 720p -> thumbnail -> youtube.md -> QA
set -euo pipefail
V="$(cd "$(dirname "$0")" && pwd)"; cd "$V"
SK="${VIDEO_TOOLS:?set VIDEO_TOOLS to the folder holding the film tool scripts (tts_takes.py, captions.py, mix.py, ...)}"
PY="$HOME/.venvs/tts/Scripts/python"; [ -x "$PY" ] || PY="$HOME/.venvs/tts/bin/python"
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"   # the voice and Whisper models are cached; no network needed
if [ "${1:-}" = "--recapture" ]; then node capture.mjs shots.json --only "$2"; fi
python facts.py > /dev/null
python lines.py
# built-in Chatterbox voice (no --ref), 3 seeds a line, Whisper picks; two passes so both models fit in memory
# lines with "virtax" or a hard word in a weak spot get 7 seeds (Whisper must hear "virtax", not "vertex")
HARD=s1c,s2a,s2c,s4b,s4g,s5d,s5e
"$PY" tts_run.py gen   "$SK/tts_takes.py" narration/lines.json --seeds 3 --out narration/takes
"$PY" tts_run.py gen   "$SK/tts_takes.py" narration/lines.json --seeds 7 --only "$HARD" --out narration/takes
"$PY" tts_run.py score "$SK/tts_takes.py" narration/lines.json --seeds 3 --out narration/takes
"$PY" tts_run.py score "$SK/tts_takes.py" narration/lines.json --seeds 7 --only "$HARD" --out narration/takes
python slow.py narration/takes narration/takes_slow
python "$SK/vo_timeline.py" narration/lines.json narration/takes_slow --film film/film.json --write --out narration
mkdir -p film/src/data film/public/captures
cp data/facts.json narration/timeline.json film/src/data/
cp captures/*.events.json film/src/data/
cp captures/*.mp4 film/public/captures/
"$PY" "$SK/captions.py" narration/vo_full.wav narration/script.txt --out narration/captions
cp narration/captions/film.srt film.srt
(cd film && npx remotion render src/index.ts Film out/film.mp4 --codec=h264 --crf=16 --pixel-format=yuv420p --color-space=bt709 --muted)
python score.py narration/timeline.json audio/music.wav
python sfx.py narration/timeline.json audio/sfx.wav
python "$SK/mix.py" mix.json --mux film/out/film.mp4 final.mp4
python master.py final.mp4   # the encoded AAC must meet the peak limit too
rm -f film/out/film.mp4   # the silent render is an intermediate only (disk is tight)
ffmpeg -v error -y -i final.mp4 -vf scale=1280:720 -c:v libx264 -crf 27 -preset slow -c:a aac -b:a 128k final_720p.mp4
(cd film && npx remotion still src/index.ts Thumb out/thumb.png)
ffmpeg -v error -y -i film/out/thumb.png -vf scale=1280:720 -q:v 2 thumbnail.jpg
python kit.py > /dev/null
python "$SK/qa_video.py" final.mp4 --limit 179 --vo narration/vo_full.wav
