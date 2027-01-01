"""The film's music, composed in code: a felt-piano figure in D minor at 72 bpm over a soft sub pulse, placed on
the film's own timeline (narration/timeline.json). Also writes mix.json for mix.py.

python video/score.py narration/timeline.json audio/music.wav
Sections (direction.md §6): S1 one low note, pulse from 4 s, silence before "virtax says"; S2 the figure enters;
S3 piano only, one soft hit when the result appears; S4 steady, one held note under the Stage 1 line; S5 figure
returns; S6 opens once (pad) and resolves on the end card. Deterministic: same timeline, same file.
"""
import json, sys, wave, pathlib
import numpy as np

SR = 48000
BPM = 72
BEAT = 60 / BPM
rng = np.random.default_rng(7)
midi = lambda m: 440 * 2 ** ((m - 69) / 12)


def piano(freq, dur, vel):
    """felt piano: slightly inharmonic partials, soft hammer, upper partials die first"""
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k in range(1, 9):
        f = freq * k * np.sqrt(1 + 0.0004 * k * k)
        if f > 9000:
            break
        amp = vel * (0.62 ** (k - 1)) * (0.6 if k == 2 else 1)
        out += amp * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * np.exp(-t * (1.1 + 0.9 * k) * (freq / 300) ** 0.3)
    att = np.minimum(1, t / 0.012)
    felt = 1 - np.exp(-t / 0.004)  # muted hammer: no click
    return out * att * felt


def pulse(dur, vel, freq=midi(38)):
    n = int(dur * SR)
    t = np.arange(n) / SR
    return vel * np.sin(2 * np.pi * freq * t) * np.minimum(1, t / 0.03) * np.exp(-t * 3.2)


def pad(freqs, dur, vel):
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.minimum(1, t / 2.5) * np.minimum(1, (dur - t) / 2.0)
    s = sum(np.sin(2 * np.pi * f * (1 + d) * t) for f in freqs for d in (-0.002, 0.002)) / (2 * len(freqs))
    return vel * s * env


def reverb(x, secs=2.2, wet=0.28):
    n = int(secs * SR)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / SR * 3.0 / secs * 2.3)
    ir[: int(0.012 * SR)] = 0
    ir /= np.sqrt((ir ** 2).sum())
    L = len(x) + n
    y = np.fft.irfft(np.fft.rfft(x, 2 ** int(np.ceil(np.log2(L)))) * np.fft.rfft(ir, 2 ** int(np.ceil(np.log2(L)))))[:len(x)]
    return (1 - wet) * x + wet * y * 0.6


def main():
    tl = json.load(open(sys.argv[1]))
    out = pathlib.Path(sys.argv[2])
    D = tl["duration"]
    S = {s["id"]: s for s in tl["scenes"]}
    Lm = {l["id"]: l for l in tl["lines"]}
    tr = np.zeros(int((D + 4) * SR))
    dry_pulse = np.zeros_like(tr)

    def put(buf, at, sig):
        a = int(at * SR)
        if a >= len(buf):
            return
        buf[a:a + len(sig)] += sig[: len(buf) - a]

    # chords i VI III VII (Dm Bb F C), low register, one bar each
    prog = [(50, 53, 57), (46, 50, 53), (41, 45, 48), (48, 52, 55)]
    fig = [(0, 0, .55), (1.5, 2, .35), (2, 1, .4), (3, 2, .3)]  # (beat, chord tone, velocity)

    def figure(t0, t1, vel, octave=12, sparse=False):
        bar = 0
        t = t0
        while t < t1 - BEAT:
            ch = prog[bar % 4]
            for b, tone, v in (fig[:1] if sparse else fig):
                at = t + b * BEAT
                if at < t1 - 0.3:
                    put(tr, at, piano(midi(ch[tone] + octave), 3.2, v * vel))
            if not sparse:
                put(tr, t, piano(midi(ch[0]), 4.0, 0.35 * vel))
            t += 4 * BEAT
            bar += 1

    def pulses(t0, t1, vel):
        t = t0
        while t < t1:
            put(dry_pulse, t, pulse(0.7, vel))
            t += BEAT

    s1, s2, s3, s4, s5, s6 = (S[k] for k in ("S1", "S2", "S3", "S4", "S5", "S6"))
    end = lambda s: s["start"] + s["duration"]
    # S1: one low note, pulse from 4 s, silence 0.4 s before "virtax says"
    put(tr, 0.05, piano(midi(38), 6, 0.6))
    hush = s1["start"] + 0 + (Lm["s1c"]["start"] - 0.4)
    pulses(4.0, hush, 0.22)
    put(tr, Lm["s1c"]["start"], piano(midi(50), 4, 0.35))
    # S2: the figure enters on the sight line
    figure(s2["start"], end(s2), 0.55)
    pulses(s2["start"], end(s2), 0.2)
    # S3: piano only, one note a bar; a soft hit (low + high D) when the result appears (the jump cut)
    t = s3["start"]
    while t < end(s3) - 1:
        put(tr, t, piano(midi(57), 3.5, 0.25))
        t += 4 * BEAT
    res = s3["start"] + (Lm["s3e"]["start"] - s3["start"]) - 0.9
    put(tr, res, piano(midi(38), 5, 0.55) + np.pad(piano(midi(74), 4, 0.25), (0, int(SR))) [: int(5 * SR)])
    # S4: steady; one held note under the Stage 1 line, nothing else there
    hold0, hold1 = Lm["s4e"]["start"] - 0.3, Lm["s4e"]["end"] + 0.3
    figure(s4["start"], hold0, 0.5)
    put(tr, hold0, piano(midi(45), hold1 - hold0 + 2.5, 0.45))
    figure(hold1, end(s4), 0.5)
    pulses(s4["start"], end(s4), 0.18)
    # S5: the figure returns, a touch fuller; a low held note under the last line
    last = Lm["s5e"]["start"]
    figure(s5["start"], last, 0.62)
    pulses(s5["start"], last, 0.22)
    put(tr, last, piano(midi(38), end(s5) - last + 3, 0.5))
    # S6: opens once (pad + figure), resolves on Dm at the end card
    figure(s6["start"], end(s6) - 5.5, 0.6)
    put(tr, s6["start"], pad([midi(50), midi(57), midi(62), midi(65)], end(s6) - s6["start"] + 1, 0.16))
    put(tr, end(s6) - 6.2, piano(midi(38), 6, 0.6) + piano(midi(62), 6, 0.3) + piano(midi(65), 6, 0.22))

    mix = reverb(tr) + dry_pulse
    n = int(D * SR)
    mix = mix[:n]
    mix[-int(2.5 * SR):] *= np.linspace(1, 0, int(2.5 * SR))
    mix /= np.abs(mix).max() / 0.7
    st = np.stack([mix, mix * 0.98], 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())
    V = pathlib.Path(__file__).resolve().parent
    json.dump({"duration": D, "vo": "narration/vo_full.wav",
               "music": [{"file": str(out).replace("\\", "/"), "start": 0, "in": 0, "gain_db": -9, "fade_in": 0.05, "fade_out": 2.5, "end": D}],
               "sfx": [{"file": "audio/sfx.wav", "at": 0, "gain_db": -4}],
               "duck": {"threshold": 0.03, "ratio": 6, "attack": 25, "release": 450}, "target_lufs": -14},
              open(V / "mix.json", "w"), indent=1)
    print(f"music {D:.1f}s -> {out}; mix.json written")


if __name__ == "__main__":
    main()
