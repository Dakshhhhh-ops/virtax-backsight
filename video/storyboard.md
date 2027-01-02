# Storyboard: Backsight (target 2:57, hard limit 3:00, never over 2:59)

Style: documentary of a real measurement. Real recorded records and the live site only; 2D motion, camera moves and
kinetic type. No 3D. Direction: `direction.md`. Numbers: `facts.py` → `data/facts.json` (repo values at build time).
Narration text (caption spelling): `narration.json`. ~375 words at ~135 wpm.

## First line (three written, one picked)
1. Moment: "Eight copies of one virtax machine, started from the same captured point." ← picked: it is the real
   product on screen at frame one, concrete, and sets up the false "fixed" three seconds later.
2. Question: "When virtax restores a machine, does the machine know what time it is?"
3. Contrarian: "virtax says this bug is fixed. The guest's own clock disagrees."

## Story spine
Once upon a time virtax fixed its restore bugs. Every day its users start copies from points. But one day a restored
copy's clock came up 0.3 s behind on the fixing release. Because of that we built an oracle from the guest's side;
because of that we tested the oracle first; because of that we ran a preregistered P-vs-F test. Until finally:
the Stage 1 verdict, and two fixes shown incomplete. And ever since then anyone can rerun it on free runners.

## Beats

| # | Time | Narration (caption spelling) | Picture | Motion / camera | Caption emphasis | Sound | Number source |
|---|---|---|---|---|---|---|---|
| S1 | 0:00–0:15 | "Eight copies of one virtax machine, started from the same captured point. This one's wall clock is three tenths of a second behind, and it stays there. virtax says this bug is fixed." | Terminal replay (dark): history header, the capture and 8 `start_from_point` acks type on at their real relative times; then the copy's `clock` records, each `−0.2999… s`; the checker's I1b line lands in red. Right: a sight-line gauge, host at 0, the guest marker settles at −0.302748 s. Chip `[ REPLAY OF RUN 53165732850 · RECORDED HISTORY, NOT A LIVE SHELL ]` from frame 0. Still: `stills/s1_terminal.jpg` | Locked-off, 3 % slow push over 15 s; lines type at record cadence; gauge marker eases in on "behind" | "three tenths of a second behind"; kinetic line "virtax says this bug is fixed." on the last words | Piano single low note at 0:00; soft sub pulse from 0:04; silence 0.4 s before "virtax says" | `facts.replay`: ops t_ack − capture t_req, `clock_after_settle`, `worst_offset_s` (results/raw/3073/CAL/0.1.27/17599992050975176093.*) |
| ↳ | 0:15 | | **Sight line #1**: the gauge's hairline extends across the frame, palette flips dark → paper, frame slides up along it | 0.6 s OUT | | Detent | |
| S2 | 0:15–0:46 | "Backsight is a test oracle for virtax. A probe inside the guest reports what the machine itself saw: its clocks, memory, disk writes, heartbeats and random draws. One recorder lays those beside the driver's operations, virtax's events and every injected fault, on a single clock. Then the checker reads that history offline. It never calls virtax. It only asks whether what virtax said matches what the guest saw." | (a) Live site, Overview, FIG. 2 "How a history is made" at 1.55×; each source row lights in its site colour as named (probe, driver, event, nemesis). Still `s2a_pipeline.jpg`. (b) at "history": the same trial's real records stream by, each with its source colour bar; a dark panel slides in from the right: "Reads the history offline. / Never calls virtax." Still `s2b_records.jpg` | (a) **Lateral track** left → right along the figure, following the data flow, sources → recorder → checker; (b) records scroll vertically at constant speed, no push | "what the machine itself saw"; "offline"; "never calls virtax" | Music: piano figure enters | Site FIG. 2 (live page); record fields from the same history |
| ↳ | 0:46 | | Hard **cut on action**: the records' scroll stops dead, cut to the run page | | | Dry tick | |
| S3 | 0:46–1:20 | "Why trust the checker? Because it was tested first. Twenty kinds of corrupted history, where it must name the right clause. Twelve kinds of behaviour that look wrong but are legal, where it must stay quiet. This is that test, running in a browser tab on the repository's own Python. Every killing mutant caught: 1200 of 1200. Not one false alarm in 687. The same score that is committed in the repository." | (a) Live site, Run it yourself, "Reproduce the mutation score": the cursor clicks "Run the mutation test"; status "Running tests/test_mutation.py". Chip `[ SITE · RUN IT YOURSELF · REAL TIME ]`. Kinetic "Tested before trusted." Still `s3a_run.jpg`. (b) The real result line "Passed. 1200/1200 … 0/687 …"; below it, the two counts read off a sight line. Still `s3b_score.jpg` | (a) Static frame, cursor-led; the run plays in **real time** (measured 20.4 s; the in-page timer shows the real value), no speed-up; (b) **punch-in** crop 1.9× on the result line the moment it appears, then hold with 2 px drift; counts count up 0 → 1200 and hold 0/687 | "tested first"; "1200 of 1200"; "687" | Click SFX on the button; music thins to piano only during the wait; one soft hit when "Passed." appears | `facts.mutation` (results/tables/mutation_score.json); the page's own "identical to the committed" line |
| ↳ | 1:20 | | **Sight line #2**: the count's hairline extends, frame slides up into the results page | 0.6 s OUT | | Detent | |
| S4 | 1:20–2:09 | "Then the real question, fixed in advance. Calibration picked four real virtax bugs, each fixed upstream. Each runs fifty times on the release that has it and fifty on the release that fixed it, on a fresh runner every ten trials. Its own clause has to fire more often before the fix: one-sided Fisher exact, Holm-corrected. {S1_RESULT}. Every verdict points at its records. Open one, and the viewer lands on the operation that broke the rule, the events around it, and what the guest was doing at that moment. One row was expected not to separate. Its fix was incomplete." | (a) Live results.html "Stage 1: P vs F": **PLACEHOLDER** now (page reads "Stage 1 has not started"); at build, the real table with each row's P and F trial squares, Fisher p, Holm p. Still `s4a_stage1.jpg`. (b) Cursor clicks a violation in that table / the viewer link; the live History viewer opens on it, the verdict card and the cited record outlined in crit red. **PLACEHOLDER sample**: smoke trial #2058 (the live site's only real violation today); at build, a Stage 1 P-arm violation. Still `s4b_viewer.jpg` | (a) **Pull-back reveal**: starts on one row's P squares, pulls back to the full table as the voice lists the design; (b) cursor-led, the camera follows capture events to the verdict card, then to the cited record on the timeline | "fixed in advance"; "fifty … fifty"; the S1 result number | Music holds one note under the S1 result line (no riser, no drop: calm); click SFX on the viewer open | `results/tables/s1.md`, `headline.md` at build; prereg/s1.yaml; viewer sample id |
| ↳ | 2:09 | | **Match cut**: the viewer's orange `entropy_draw` lane becomes the first of the nine lanes | 0.3 s | | none (voice carries) | |
| S5 | 2:09–2:43 | "That row is #2980: copies started from one point drawing the same random numbers. On the fixing release, 30 of 58 copies still did, in 8 of 10 trials. Two to six draws in a row, each equal to the source machine's. 108 of the 111 arrived after virtax reported the copy running. The clock from the opening is the second incomplete fix. Both are with the virtax maintainers, privately." | (a) **Memorable shot**: nine lanes (source + the 8 copies of the opening trial), each its own draws as hex in seq order; at "the same random numbers", lanes slide so `e0fa1b4d…` aligns in one column on a vertical sight line; all nine light accent blue. Chip `[ RUN 53165732850 · ENTROPY_DRAW RECORDS · THE SOURCE AND ITS COPIES ]`. Still `s5a_lanes.jpg`. (b) Ledger of the four calibration numbers, each counting into place as spoken; right: the viewer's table view of one shared draw pair (**PLACEHOLDER** until the #3073 calibration sample is on the live viewer). Still `s5b_ledger.jpg` | (a) **Lane slide / align**, horizontal only, no zoom; (b) ledger builds top-down, camera still, numbers count up; the clock gets the spoken clause only, no picture | "the same random numbers"; "30 of 58"; "108 of the 111"; "privately" | Piano figure returns; one low held note under "privately" | `facts.replay.i5_lanes` (real samples); `facts.changelog` (prereg/CHANGELOG.md top entry) |
| ↳ | 2:43 | | **Sight line #3**: the vertical alignment line falls flat and becomes the end card's rule | 0.6 s OUT | | Detent | |
| S6 | 2:43–2:57 | "None of this needs a lab. It runs on free GitHub runners with nested KVM. Fork the repository, run the campaign, and read the histories yourself." | 2:43–2:50: the real GitHub repo page, Actions → campaign workflow "Run workflow" (live capture, no login needed to view; the fork button shown, not clicked). 2:50–2:57: end card "Backsight" / "Fork it. Run it free on GitHub runners." / repo URL / site URL on the sight line. Still `s6_end.jpg` | Slow **settle**: end-card type rises 12 px and stops; graticule keeps drifting | repo URL | Music opens once (piano + low strings pad), resolves on the wordmark; end card held 7 s | README, repo URL |

Length: 2:57 planned, voice ~2:47 + transitions and holds. If the voice runs long, cut words in S4 (s4c, s4g) first;
never speed the voice more than 5 %.

## No-repeat check

| Scene | Picture | Device / camera | Transition out | Numbers shown (only here) |
|---|---|---|---|---|
| S1 | Terminal replay of recorded records (dark) | Locked-off slow push, type-on, gauge | Sight line #1 | 8 copies, −0.302748 s, the `−0.2999…` clock readings, run 53165732850, release 0.1.27 |
| S2 | Site FIG. 2 pipeline; record stream; dark text panel | Lateral track; vertical scroll | Cut on action | none |
| S3 | Live run page, the mutation test running | Static cursor-led, then punch-in crop | Sight line #2 | killing / equivalent classes and counts from results/tables/mutation_score.json (1440/1440, 0/927 on 2 Jan), run seconds (page value) |
| S4 | Live results table (Stage 1); API-baseline tiles; live viewer on a Stage 1 violation (#2051 I6a) | Pull-back reveal; tiles fill (camera still); cursor-led follow | Match cut (lane) | 4 bugs, 50 + 50 trials, Stage 1 result 3 of 4 (s1.md), 167 of 244 silent, 110 of 187 without #2980, #2447 50/50 with 0 API errors |
| S5 | Bespoke lane visual of real draws; ledger beside the live viewer on a #3073 I5 violation | Horizontal lane slide/align; still ledger with count-ups while the viewer panel pans then punches in | Sight line #3 | #2980, 30 of 58, 8 of 10, 2 to 6, 108 of 111 |
| S6 | Live GitHub repo page; recheck workflow runs; end card | Push to Fork, cut to recheck, settle | end | 500 published histories rechecked (CHANGELOG) |

Checks: no screen appears twice (run page, results page, viewer, FIG. 2, repo page each once); no number appears in
two scenes (the 0.3 s clock is S1 only, S5 names it in words with no number; the copy count appears in S1 only, S5's
chip says "the source and its copies" and the picture shows the nine lanes without a number; no two adjacent scenes share a camera move; the sight line is the only repeated transition (three times,
by design); sentence shapes vary: statement (S1), definition (S2), question + answer (S3), procedure (S4),
evidence list (S5), instruction (S6).

## Proof and trust beats used
- The refusal: S1, a "fixed" release caught by the guest's own clock.
- One artefact carried through: the opening trial (seed 17599992050975176093) is also S5's nine lanes.
- Provenance on every take: replay chip (S1), "real time" and the labelled cut (S3), live-site / live-viewer chips naming
  the sample (S4, S5), the recheck run id (S6). No placeholders remain (2 Jan: Stage 1 complete, real samples live).
- "Why not just check the API?": S4's baseline tiles (results/tables/baseline.md).
- Misses in the same layout as wins: S4 keeps non-separating rows in the table with their reason.
- "Why not just ask the model?" does not apply (no model in the product).

## Shots
- Automated (`shots.json`, `capture.mjs`): run page click and wait (S3), results table (S4a), viewer open (S4b),
  viewer table view of the #3073 draw pair (S5b), FIG. 2 (S2a), GitHub Actions page (S6).
- Human: none. No KVM locally, so S1 is a rendered replay of the recorded history (labelled).
- The voice: see the report (library files not on this machine).
