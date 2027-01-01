# Backsight images. Build from the repo root:
#   docker build -f image/Dockerfile --target probe   -t REGISTRY/backsight-probe:0.1   .
#   docker build -f image/Dockerfile --target hostsvc -t REGISTRY/backsight-hostsvc:0.1 .
#
# Both are one static x86_64-unknown-linux-musl program each, as the virtax docs recommend:
# "A host service's program loads its libraries from the worker, and a guest service's from
# the machine. A static program runs on both." (https://docs.virtax.dev/setup/services.md#build-the-image)
#
# Wiring in cluster.toml (https://docs.virtax.dev/setup/services.md#add-a-guest-service and
# #add-a-host-service). The guest service uses the same probe image; init starts it from
# /virtax/services/backsight/ and appends the socket path, which `guest-service` takes as its
# last argument:
#
#   [[cluster.guest_services]]
#   name = "backsight"
#   image = "REGISTRY/backsight-probe:0.1"
#   command = ["/backsight-probe", "guest-service"]
#   hooks = ["before-capture", "after-start-from-point", "after-wake"]
#
#   [[cluster.host_services]]
#   name = "backsight"
#   at = "10.64.255.201"
#   image = "REGISTRY/backsight-hostsvc:0.1"
#   config = { recorder = "RECORDER_HOST:9000", port = 7070 }
#   # liar self-test clusters only (dup-heartbeat): trust_worker_claim = true
#
# scripts/services.toml is this wiring as the trial workflow uses it (matrix/install.sh CLUSTER_EXTRA).
#
# The probe is the machine's own command (the image's entrypoint and command). It reaches the host
# service over the machine's network, so the machine needs a net device ("A machine without a net
# device reaches nothing", docs.virtax.dev/concepts/networks). HOSTSVC below must equal the host
# service's `at` and `port`:
#   vx machine create DISK --net eth0=NET --service backsight --config 'backsight={"lineage":"L1"}' \
#     --env BACKSIGHT_LINEAGE=L1 [-- run --disk /dev/vdb]
# (BACKSIGHT_LINEAGE / BACKSIGHT_HOSTSVC / BACKSIGHT_DISK work as variables; --to/--disk as flags.)

FROM rust:1-alpine AS build
RUN apk add --no-cache musl-dev
WORKDIR /src
COPY probe/Cargo.toml probe/Cargo.lock probe/
COPY probe/src probe/src
COPY hostsvc/Cargo.toml hostsvc/Cargo.lock hostsvc/
COPY hostsvc/src hostsvc/src
RUN cd probe && cargo build --release --locked \
 && cd ../hostsvc && cargo build --release --locked

# busybox, not scratch: row workloads run `sh -c`, `dd` and `nohup` inside the probe machine
# (driver/workloads exec_before). The musl build is static, like the probe.
FROM busybox:1.37-musl AS probe
ARG HOSTSVC=10.64.255.201:7070
ENV BACKSIGHT_HOSTSVC=$HOSTSVC
# The disk log's disk: the machine's block named `backsight` (found by its serial), given unmounted.
# A machine without one runs without a disk log.
ENV BACKSIGHT_DISK=backsight
COPY --from=build /src/probe/target/release/backsight-probe /backsight-probe
ENTRYPOINT ["/backsight-probe"]
CMD ["run"]

FROM scratch AS hostsvc
COPY --from=build /src/hostsvc/target/release/backsight-hostsvc /backsight-hostsvc
ENTRYPOINT ["/backsight-hostsvc"]
