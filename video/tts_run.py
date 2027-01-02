"""Run the skill's tts_takes.py so the voice model fits this laptop's memory.

python video/tts_run.py gen   <tts_takes.py> narration/lines.json [tts_takes options]   # voice only: every take
python video/tts_run.py score <tts_takes.py> narration/lines.json [tts_takes options]   # Whisper only: pick takes
On this Windows laptop every CUDA allocation is also charged to system commit, and other programs leave only a few
GB of it. Chatterbox's loader reads each safetensors file into private memory (os error 1455 / an access violation
inside safetensors). Here the weights come from a read-only file mapping, which is charged nothing, and are copied
straight into the modules' GPU parameters. Even so the voice model and Whisper do not fit together, so the run is
split in two passes over tts_takes.py's own cache: `gen` makes every take with Whisper stubbed out, then `score`
(a new process, the voice model never loaded) transcribes the cached takes and picks the best of each line.
"""
import json, runpy, struct, sys, warnings
import numpy as np
import torch
import chatterbox.tts as ct

DT = {"F32": torch.float32, "F16": torch.float16, "BF16": torch.bfloat16, "I64": torch.int64, "I32": torch.int32,
      "U8": torch.uint8, "BOOL": torch.bool}


def load_mapped(path):
    """safetensors as tensors over a read-only memory map (no copy, no commit charge)"""
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        head = json.loads(f.read(n))
    mm = np.memmap(path, dtype=np.uint8, mode="r")
    out = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the tensors are read-only views; load_state_dict only reads them
        for k, v in head.items():
            if k == "__metadata__":
                continue
            a, b = v["data_offsets"]
            raw = torch.from_numpy(mm[8 + n + a: 8 + n + b])
            out[k] = raw.view(DT[v["dtype"]]).reshape(v["shape"])
    return out


class _NoASR:  # gen pass: takes are made and cached, nothing is scored yet
    def __init__(self, *a, **k): pass
    def transcribe(self, *a, **k): return [], None


class _NoTTS:  # score pass: every take is already cached, so the voice model is never needed
    sr = 24000
    @classmethod
    def from_pretrained(cls, *a, **k): return cls()
    def generate(self, *a, **k): raise SystemExit("score pass found an uncached take: run the gen pass first")


PHASE = sys.argv[1] if len(sys.argv) > 1 else ""
if PHASE == "score":
    ct.ChatterboxTTS = _NoTTS
    # Whisper has never met "virtax" and writes "Vertex" for anything near it. Naming both words lets it choose by
    # sound, so a take scores 1.0 only when it is heard as "virtax" rather than as "vertex".
    import faster_whisper
    _W = faster_whisper.WhisperModel
    class _Told(_W):
        def transcribe(self, *a, **k):
            k.setdefault("initial_prompt", "Words: virtax, vertex, Backsight.")
            return super().transcribe(*a, **k)
    faster_whisper.WhisperModel = _Told
elif torch.cuda.is_available():
    ct.load_file = load_mapped
    # build the big modules on the GPU, so their weights take no CPU copy either
    for name in ("T3", "S3Gen", "VoiceEncoder"):
        cls = getattr(ct, name)
        def make(*a, _cls=cls, **k):
            with torch.device("cuda"):
                return _cls(*a, **k)
        setattr(ct, name, make)
if PHASE == "gen":
    import faster_whisper
    faster_whisper.WhisperModel = _NoASR

if __name__ == "__main__":
    assert PHASE in ("gen", "score"), __doc__
    script = sys.argv[2]
    sys.argv = [script] + sys.argv[3:]
    runpy.run_path(script, run_name="__main__")
