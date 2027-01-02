"""#2099 (EXPLORATORY row, prereg/exploratory.yaml, never counted in Stage 1; P 0.1.21 / F 0.1.22, I6a): a machine
paused, then plugged with a block device, then hibernated, stays in `paused -> hibernated` for good ("a change made
while it was paused has not taken effect: resume it first", and resume is refused because it is on its way to
hibernated). The 0.1.22 notes: "A paused machine's hibernation saves it as its vmm holds it; its wake makes the change."
Trigger from the issue's reproducer: create, pause (waited), plug a 1 GiB block device, hibernate, then wake. Through
the SDK the hibernate is a hang: the driver gives up at B and I6a fires. On F the wake makes the change, so the wake is
judged too. The issue's stop escape is the trial's own cleanup (a forced stop), on both arms."""

ROW, CLAUSE, P, F = "2099", "I6a", "0.1.21", "0.1.22"


def build(rng, pm):
    pm.apply("create", cpus=1, memory=256 << 20)
    pm.apply("pause", "m0", after_s=round(rng.uniform(1, 3), 3))
    pm.apply("plug", "m0", after_s=round(rng.uniform(0.5, 2), 3), disk_size=1 << 30)
    pm.apply("hibernate", "m0", after_s=round(rng.uniform(0.5, 2), 3))
    pm.apply("wake", "m0", after_s=round(rng.uniform(2, 5), 3))
    return []
