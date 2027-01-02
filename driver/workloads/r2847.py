"""#2847 (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.25 / F 0.1.26, I6b size): a disk
grown while it is still being made from its image is answered with the new size, and once the image is made it has the
image's size again, with no error and no event. On 0.1.25 `grow_disk` (cluster/src/apply.rs) takes a disk that is not
ready and sets its size, and `ready` (cluster/src/apply/images.rs line 302 at v0.1.25) then puts the image's size over
the disk and its volume. 0.1.26 (a rules 14 line; a new cluster is raised to its build's newest rules at once,
cluster/src/rules.rs) refuses such a grow with `NotReady` until the disk is ready.
The disk grown is the probe's own (`backsight`), since the probe's `size` record is BLKGETSIZE64 of that disk only
(as r2821). The driver makes it from the trial image, not waited for, and grows it at once, before the machine is made
(driver arg probe_grow_early, report.md): a disk still being made cannot be a machine's block yet. The create's
args.disk_bytes is then the size the grow was answered with (P: PROBE_GROW), or the made disk's size when the grow was
refused (F); I6b compares it with the guest's size at settled instants. On P the guest sees the image's size: I6b fires.
On F the grow is refused, disk_bytes is the made size, the guest sees the same: clean.
A grow that lands after the disk is ready is not the bug, on either arm: it is kept, and the guest sees it. The record's
args.probe_grow keeps the from_image and grow answers' `ready`, so a trial whose grow came too late is visible as such."""

ROW, CLAUSE, P, F = "2847", "I6b", "0.1.25", "0.1.26"
MiB = 1 << 20
GiB = 1 << 30


def build(rng, pm):
    # more than the disk a small probe image makes (1 GiB in the issue's alpine test), well inside the 64 GiB pool
    pm.apply("create", cpus=1, memory=256 << 20, probe_grow_early=2 * GiB + rng.choice((0, 256, 512)) * MiB)
    return []
