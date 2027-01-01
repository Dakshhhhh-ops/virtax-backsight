"""The film's few sound effects, synthesised and placed on the film's own timeline.

python video/sfx.py narration/timeline.json audio/sfx.wav
- detent: the sight line (S2, S4, S6 entrances), a dry instrument click with a short metallic tail
- tick: the cut on action into S3
- click: the two real clicks in the captures (run button, viewer violation), at the times the scenes play them
Offsets mirror film/src/scenes (S3 starts its take 2.2 s before the click; S4's viewer take 1.6 s before it).
"""
import json, sys, wave, pathlib
import numpy as np

SR = 48000
rng = np.random.default_rng(3)


def detent():
    t = np.arange(int(0.35 * SR)) / SR
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0025)
    ring = 0.35 * np.sin(2 * np.pi * 2350 * t) * np.exp(-t / 0.05) + 0.2 * np.sin(2 * np.pi * 3710 * t) * np.exp(-t / 0.03)
    return 0.5 * click + ring


def tick():
    t = np.arange(int(0.08 * SR)) / SR
    return 0.45 * rng.standard_normal(len(t)) * np.exp(-t / 0.0015) + 0.15 * np.sin(2 * np.pi * 1200 * t) * np.exp(-t / 0.01)


def click():
    t = np.arange(int(0.12 * SR)) / SR
    return 0.5 * np.sin(2 * np.pi * 900 * t) * np.exp(-t / 0.008) + 0.25 * rng.standard_normal(len(t)) * np.exp(-t / 0.002)


def main():
    tl = json.load(open(sys.argv[1]))
    out = pathlib.Path(sys.argv[2])
    S = {s["id"]: s["start"] for s in tl["scenes"]}
    L = {l["id"]: l["start"] for l in tl["lines"]}
    tr = np.zeros(int((tl["duration"] + 1) * SR))

    def put(at, sig, g=1.0):
        a = int(at * SR)
        tr[a:a + len(sig)] += g * sig[: len(tr) - a]

    for s in ("S2", "S4", "S6"):
        put(S[s], detent(), 0.8)
    put(S["S3"], tick(), 0.7)
    put(S["S3"] + 2.2, click(), 0.6)
    put(L["s4i"] - 0.4 + 1.6, click(), 0.6)
    tr = tr[: int(tl["duration"] * SR)]
    st = np.stack([tr, tr], 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(st, -1, 1) * 32767).astype(np.int16).tobytes())
    print("sfx ->", out)


if __name__ == "__main__":
    main()
