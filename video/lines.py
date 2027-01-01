"""narration.json + data/facts.json -> narration/lines.json (the placeholders filled from the repo).

python video/lines.py     (after video/facts.py). tts_takes.py caches by text, so a changed line is the only
one re-voiced.
"""
import json, pathlib, re

V = pathlib.Path(__file__).resolve().parent
F = json.loads((V / "data/facts.json").read_text())
WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def say(n):
    n = int(n)
    if n < 20:
        return WORDS[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else "-" + WORDS[n % 10])
    raise ValueError(n)  # shortcut: only what these lines need, below 100


B = F["baseline"]
fill = {
    "S1_RESULT": F["s1_sentence"]["caption"],
    "BASELINE_1": f"On the releases with the bug, {B['silent']} of {B['flagged']} flagged trials got nothing but ok from virtax.",
    "BASELINE_2": f"For {B['bugs_all_silent']} of the {B['bugs_flagged']} bugs, every flagged trial was silent.",
}
spoken = lambda t: re.sub(r"\b\d+\b", lambda m: say(m.group()), t)
assert spoken("40 of 66") == "forty of sixty-six"

out = []
for l in json.loads((V / "narration.json").read_text(encoding="utf-8")):
    l = dict(l)
    m = re.fullmatch(r"\{(\w+)\}", l["caption"])
    if m:
        l["caption"] = fill[m.group(1)]
        l["spoken"] = spoken(l["caption"])
    # the voice says "virtax" as "vertex" unless it is respelled
    l["spoken"] = re.sub(r"(?i)virtax", "Vir-tax", l["spoken"]).replace("Backsight", "Back-sight")
    # calm, deliberate read for an audience of engineers (the built-in voice runs fast at its defaults)
    l.setdefault("exaggeration", 0.45)
    l.setdefault("cfg", 0.3)
    out.append(l)
(V / "narration").mkdir(exist_ok=True)
(V / "narration/lines.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(out), "lines;", sum(len(l["caption"].split()) for l in out), "words")
