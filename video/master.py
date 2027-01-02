"""Re-master final.mp4's sound so the delivered AAC, not just the WAV, meets -14 LUFS and true peak <= -1.5 dBTP.

python video/master.py final.mp4      (after mix.py; reads master.wav, rewrites final.mp4's audio, video copied)
AAC encoding overshoots the WAV's true peak by about 1 dB, so the WAV is normalised to a lower peak ceiling until
the encoded file measures inside the limits.
"""
import json, os, re, subprocess, sys

def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr[-2000:])
    return p.stderr

def measure(f):
    e = run(["ffmpeg", "-hide_banner", "-nostats", "-i", f, "-map", "0:a", "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = e[e.rfind("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+) LUFS", tail).group(1)), float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail).group(1))

final = sys.argv[1]
tmp_wav, tmp_mp4 = "master_tp.wav", final + ".tmp.mp4"
for tp in (-3.0, -3.5, -4.0, -4.5):
    js = run(["ffmpeg", "-hide_banner", "-i", "master.wav", "-af", f"loudnorm=I=-14:TP={tp}:LRA=11:print_format=json", "-f", "null", "-"])
    m = json.loads(js[js.rfind("{"):js.rfind("}") + 1])
    run(["ffmpeg", "-y", "-v", "error", "-i", "master.wav", "-af",
         f"loudnorm=I=-14:TP={tp}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
         f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true", "-ar", "48000", "-c:a", "pcm_s24le", tmp_wav])
    run(["ffmpeg", "-y", "-v", "error", "-i", final, "-i", tmp_wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", tmp_mp4])
    i, p = measure(tmp_mp4)
    print(f"ceiling {tp} dBTP -> encoded {i} LUFS, true peak {p} dBTP")
    if p <= -1.8 and abs(i + 14) <= 0.5:
        os.replace(tmp_mp4, final); os.remove(tmp_wav)
        break
else:
    sys.exit("could not meet -14 LUFS / -1.5 dBTP in the encoded file")
