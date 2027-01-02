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
    if n < 10000 and (n < 1000 or n % 1000 >= 100):  # 1440 -> fourteen hundred and forty, as it is read aloud
        h = ("a" if n // 100 == 1 else say(n // 100)) + " hundred"
        return h if n % 100 == 0 else h + " and " + say(n % 100)
    raise ValueError(n)  # shortcut: only what these lines need


B, M, L, R = F["baseline"], F["mutation"], F["changelog"], F["replay"]
# numbers the narration states in words: fail the build if the repo no longer says them
assert R["copies"] == 8 and abs(R["worst_offset_s"] - 0.3) < 0.05, "S1 copies / offset changed"
assert len(F["s1"]["rows"]) == 4, "Stage 1 row count changed"
assert (L["i5_copies_shared"], L["i5_copies_total"], L["i5_trials"], L["i5_run_len"], L["i5_after_ack"]) == \
    ("30", "58", "8 of 10", "2 to 6", "108 of the 111"), "calibration review numbers changed"
fill = {
    "MUT_B": f"{say(M['killing_classes']).capitalize()} kinds of corrupted history, where it must name the right clause.",
    "MUT_C": f"{say(M['equiv_classes']).capitalize()} kinds of behaviour that look wrong but are legal, where it must stay quiet.",
    "MUT_E": f"Every killing mutant caught: {M['killing_caught']} of {M['killing_applied']}. Not one false alarm in {M['equiv_applied']}." if M["equiv_flagged"] == 0
             else f"Killing mutants caught: {M['killing_caught']} of {M['killing_applied']}; false alarms: {M['equiv_flagged']} in {M['equiv_applied']}.",
    "S1_RESULT": F["s1_sentence"]["caption"],
    "BASELINE_1": f"On the releases with the bug, {B['silent']} of {B['flagged']} flagged trials got nothing but ok from virtax.",
    "RECHECK": f"A recheck workflow read all {F['changelog']['recheck_histories']} published histories again: every verdict held.",
    "BASELINE_2": f"#{B['hero']['row'][1:]}: flagged {B['hero']['flagged']} of {B['hero']['valid']} times, and {'not one' if not B['hero']['api_error'] else B['hero']['api_error']} API error.",
}
def issue(m):  # an issue number is read in pairs: #2447 -> twenty-four forty-seven
    n = m.group(1)
    return say(n[:2]) + " " + (say(n[2:]) if n[2] != "0" else "oh " + say(n[3]))
spoken = lambda t: re.sub(r"\b\d+\b", lambda m: say(m.group()), re.sub(r"#(\d{4})\b", issue, t))
assert spoken("40 of 66") == "forty of sixty-six" and spoken("#2447") == "twenty-four forty-seven"
assert spoken("1440 of 927") == "fourteen hundred and forty of nine hundred and twenty-seven"
assert spoken("167 of 244, 500") == "a hundred and sixty-seven of two hundred and forty-four, five hundred"

out = []
for l in json.loads((V / "narration.json").read_text(encoding="utf-8")):
    l = dict(l)
    m = re.fullmatch(r"\{(\w+)\}", l["caption"])
    if m:
        l["caption"] = fill[m.group(1)]
        l["spoken"] = spoken(l["caption"])
    # the voice says "virtax" as "vertex" unless it is respelled
    l["spoken"] = re.sub(r"(?i)virtax", "Vir-tax", l["spoken"]).replace("Backsight", "Back-sight")
    l["spoken"] = re.sub(r"\bok\b", "okay", l["spoken"])
    # calm, deliberate read for an audience of engineers (the built-in voice runs fast at its defaults)
    l.setdefault("exaggeration", 0.45)
    l.setdefault("cfg", 0.3)
    out.append(l)
(V / "narration").mkdir(exist_ok=True)
(V / "narration/lines.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(out), "lines;", sum(len(l["caption"].split()) for l in out), "words")
