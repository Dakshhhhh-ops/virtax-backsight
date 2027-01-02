"""youtube.md (title, description, chapters) from the built timeline and the repo's numbers.

python video/kit.py      (after the timeline is built; chapters are the scene starts in narration/timeline.json)
"""
import json, pathlib

V = pathlib.Path(__file__).resolve().parent
F = json.loads((V / "data/facts.json").read_text())
TL = json.loads((V / "narration/timeline.json").read_text())
SITE = "https://dakshhhhh-ops.github.io/virtax-backsight/"
REPO = "https://github.com/Dakshhhhh-ops/virtax-backsight"
NAMES = {"S1": "A fixed release, read back from the guest's clock", "S2": "How a history is made",
         "S3": "The checker is tested first", "S4": "Stage 1, the API baseline, one verdict opened",
         "S5": "#2980: copies that draw the same random numbers", "S6": "Recheck it yourself"}
mmss = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"
S, B, M, L = F["s1_sentence"], F["baseline"], F["mutation"], F["changelog"]
rows = "\n".join(f"- {r['bug']} ({r['clause'].split()[0]}): flagged {r['p']} on the release with the bug, {r['f']} on "
                 f"the fixed one, Holm p {r['holm_p']}" for r in F["s1"]["rows"])
chap = "\n".join(f"{mmss(s['start'] if i else 0)} {NAMES[s['id']]}" for i, s in enumerate(TL["scenes"]))
md = f"""# YouTube kit

## Title
Backsight: a test oracle that reads virtax from inside the guest

## Description
Backsight checks what virtax says against what the guest machine itself saw. A probe inside the guest records its
clocks, memory, disk writes, heartbeats and random draws; one recorder puts them beside the driver's operations,
virtax's events and every injected fault on a single clock; a checker reads that history offline and never calls
virtax.

The checker was tested before it was trusted: {M['killing_caught']} of {M['killing_applied']} killing mutants caught
under their own clause ({M['killing_classes']} classes), {M['equiv_flagged']} false alarms in {M['equiv_applied']}
legal variants ({M['equiv_classes']} classes).

Stage 1, preregistered: each bug runs 50 times on the release that has it and 50 times on the release that fixed it,
one-sided Fisher exact, Holm over the rows. {S['k']} of {S['n']} bugs detected.
{rows}

Why not just check the API? On the releases that have the bug, {B['silent']} of {B['flagged']} flagged trials had
every virtax API answer ok ({B['wo_silent']} of {B['wo_flagged']} without {B['wo_row']}, whose fixed release fires
too). {B['hero']['row']}: flagged in {B['hero']['flagged']} of {B['hero']['valid']} Stage 1 trials, with {B['hero']['api_error']} API errors.

The recheck workflow (run {L['recheck_run']}) read all {L['recheck_histories']} published histories again; every one
gave its committed verdict. It runs from a fork with no secrets and no KVM.

The opening is a replay of a recorded history (run {F['replay']['run']}), labelled as such on screen. Every other
screen is the live site or the public repository. No footage is sped up; the one cut in the mutation-test take is
labelled with the seconds it skips.

Site: {SITE}
Repository: {REPO}
Results: {SITE}results.html

## Chapters
{chap}
"""
import re
while True:  # join the template's hard-wrapped lines (all over 100 chars): one paragraph per line, as YouTube shows it
    j = re.sub(r"(?m)^(.{40,})\n(?=[a-z(])", r"\1 ", md)
    if j == md:
        break
    md = j
(V / "youtube.md").write_text(md, encoding="utf-8")
print(md)
