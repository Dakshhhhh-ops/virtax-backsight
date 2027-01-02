"""#2847b (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.25 / F 0.1.26, I6b size): row #2847
with the grow's size fixed. #2847 grew the probe's disk to 2 to 2.5 GiB, taken from the issue's test, where the image
makes a 1 GiB disk; the trial image makes a 10 GiB disk (made size on 0.1.26 in all 30 #2847 trials), so each of its
grows asked less than the image and the row tested a shrink (docs/findings.md, #2847). Here the grow asks 12 to 12.5 GiB,
more than the image, as in the issue (1 GiB image, grown to 20 GiB). Everything else is #2847's: the probe's disk is
made from the trial image, not waited for, grown at once (driver arg probe_grow_early), then waited for and given to a
new machine. On 0.1.25 `ready` puts the image's size over the grown disk, so the guest sees 10 GiB where the create's
args.disk_bytes (the grow's answer) says 12 or more: I6b fires. On 0.1.26 the grow is refused with `NotReady`: clean."""

from driver.workloads.r2847 import GiB, MiB

ROW, CLAUSE, P, F = "2847b", "I6b", "0.1.25", "0.1.26"
IMAGE_MADE = 10 * GiB  # the trial image's made disk, read from #2847's 0.1.26 trials


def build(rng, pm):
    # above the image's 10 GiB, well inside the 64 GiB pool
    pm.apply("create", cpus=1, memory=256 << 20, probe_grow_early=12 * GiB + rng.choice((0, 256, 512)) * MiB)
    return []
