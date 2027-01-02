# YouTube kit

## Title
Backsight: a test oracle that reads virtax from inside the guest

## Description
Backsight checks what virtax says against what the guest machine itself saw. A probe inside the guest records its clocks, memory, disk writes, heartbeats and random draws; one recorder puts them beside the driver's operations, virtax's events and every injected fault on a single clock; a checker reads that history offline and never calls virtax.

The checker was tested before it was trusted: 1440 of 1440 killing mutants caught under their own clause (24 classes), 0 false alarms in 927 legal variants (16 classes).

Stage 1, preregistered: each bug runs 50 times on the release that has it and 50 times on the release that fixed it, one-sided Fisher exact, Holm over the rows. 3 of 4 bugs detected.
- #2051 (I6a): flagged 50/50 on the release with the bug, 0/50 on the fixed one, Holm p 4e-29
- #2980 (I5): flagged 47/50 on the release with the bug, 45/50 on the fixed one, Holm p 0.36
- #2447 (I1c): flagged 50/50 on the release with the bug, 0/50 on the fixed one, Holm p 4e-29
- #1987 (I3c): flagged 31/50 on the release with the bug, 0/50 on the fixed one, Holm p 9.2e-13

Why not just check the API? On the releases that have the bug, 167 of 244 flagged trials had every virtax API answer ok (110 of 187 without #2980, whose fixed release fires too). #2447: flagged in 50 of 50 Stage 1 trials, with 0 API errors.

The recheck workflow (run 53200103093) read all 500 published histories again; every one gave its committed verdict. It runs from a fork with no secrets and no KVM.

The opening is a replay of a recorded history (run 53165732850), labelled as such on screen. Every other screen is the live site or the public repository. No footage is sped up; the one cut in the mutation-test take is labelled with the seconds it skips.

Site: https://dakshhhhh-ops.github.io/virtax-backsight/
Repository: https://github.com/Dakshhhhh-ops/virtax-backsight
Results: https://dakshhhhh-ops.github.io/virtax-backsight/results.html

## Chapters
0:00 A fixed release, read back from the guest's clock
0:14 How a history is made
0:46 The checker is tested first
1:15 Stage 1, the API baseline, one verdict opened
2:04 #2980: copies that draw the same random numbers
2:35 Recheck it yourself
