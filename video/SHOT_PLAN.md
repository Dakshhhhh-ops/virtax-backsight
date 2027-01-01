# Shot plan

Nothing needs a human camera: every take is the live site or the public GitHub repo, recorded by `capture.mjs`
(`node capture.mjs shots.json`, needs `npm i -D playwright` in video/), and scene 1 is a rendered replay of
recorded records (no KVM locally).

Before the capture run (after the user approves the stills):
1. Stage 1 finished and the site rebuilt, so results.html shows the real S1 table (S4a).
2. Pick the S4b violation: a Stage 1 P-arm trial on the live viewer; replace the #2058 smoke-trial hash in shots.json.
3. The #3073 calibration sample (seed 17599992050975176093 or 11812570524597564807) on the live viewer for S5b's
   table view; add its viewer id to shots.json as shot S5b.
4. Re-run `python video/facts.py` so every number matches the repo at capture time.
