"""Stretch every chosen take to TEMPO of its speed (pitch and formants kept), so the built-in voice reads at a
calm technical pace (~150-165 wpm) instead of its native ~230 wpm.

python video/slow.py narration/takes narration/takes_slow
"""
import pathlib, subprocess, sys

TEMPO = 0.90
src, dst = map(pathlib.Path, sys.argv[1:3])
dst.mkdir(parents=True, exist_ok=True)
stamp = dst / "tempo.txt"  # a changed TEMPO re-stretches every take
fresh = stamp.exists() and stamp.read_text() == str(TEMPO)
for w in sorted(src.glob("*.wav")):
    o = dst / w.name
    if fresh and o.exists() and o.stat().st_mtime > w.stat().st_mtime:
        continue
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(w), "-af",
                    f"rubberband=tempo={TEMPO}:pitch=1:formant=preserved:pitchq=quality:window=long", str(o)], check=True)
stamp.write_text(str(TEMPO))
print("stretched", len(list(dst.glob("*.wav"))), "takes ->", dst)
