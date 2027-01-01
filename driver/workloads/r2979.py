"""#2979 (P 0.1.26 / F 0.1.27, I6b echo): a new machine given a removed machine's address receives the UDP the
outside still sends to the old one (the host's conntrack entry stays). Trigger from the issue: A talks UDP to an
echo peer outside the cluster, A is stopped and removed, B is made on another network with A's old address and
egress none, and listens. Both are created with `echo`, so their probes run the echo client against the driver's
echo peer (driver/echo_peer.py), which keeps answering A's flow for 30 s. I6b: a reply reaches only the machine
that issued its token, so B reporting a reply to A's token is the bug, though B now holds the address."""

ROW, CLAUSE, P, F = "2979", "I6b", "0.1.26", "0.1.27"


def build(rng, pm):
    pm.apply("create", net="n0", echo=True)
    pm.apply("stop", "m0", force=True, after_s=round(rng.uniform(3, 6), 3))
    pm.apply("remove", "m0")
    pm.apply("create", net="n1", address_of="m0", egress=False, echo=True)
    pm.apply("stop", "m1", force=True, after_s=round(rng.uniform(8, 12), 3))
    return []
