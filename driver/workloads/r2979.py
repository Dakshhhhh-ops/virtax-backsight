"""#2979 (P 0.1.26 / F 0.1.27, I6b address): a new machine given a removed machine's address receives the UDP the
outside still sends to the old one (the host's conntrack entry stays). Trigger from the issue: A talks UDP to an
echo peer outside the cluster (the probe does this when BACKSIGHT_ECHO is set), A is stopped and removed, B is made
on another network with A's old address and egress none, and listens. I6b: only the holder of X is answered."""

ROW, CLAUSE, P, F = "2979", "I6b", "0.1.26", "0.1.27"


def build(rng, pm):
    pm.apply("create", net="n0", echo=True)
    pm.apply("stop", "m0", force=True, after_s=round(rng.uniform(3, 6), 3))
    pm.apply("remove", "m0")
    pm.apply("create", net="n1", address_of="m0", egress=False, echo=True)
    pm.apply("stop", "m1", force=True, after_s=round(rng.uniform(8, 12), 3))
    return []
