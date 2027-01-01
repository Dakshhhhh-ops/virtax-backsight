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
# The probe is the machine's own command, given its lineage and the host service's address:
#   vx machine create DISK --service backsight --config 'backsight={"lineage":"L1"}' \
#     -- /backsight-probe run --to 10.64.255.201:7070 --disk /dev/vdb
# (BACKSIGHT_LINEAGE / BACKSIGHT_HOSTSVC / BACKSIGHT_DISK work as variables too.)

FROM rust:1-alpine AS build
WORKDIR /src
COPY probe/Cargo.toml probe/Cargo.lock probe/
COPY probe/src probe/src
COPY hostsvc/Cargo.toml hostsvc/Cargo.lock hostsvc/
COPY hostsvc/src hostsvc/src
RUN cd probe && cargo build --release --locked \
 && cd ../hostsvc && cargo build --release --locked

FROM scratch AS probe
COPY --from=build /src/probe/target/release/backsight-probe /backsight-probe
ENTRYPOINT ["/backsight-probe"]
CMD ["run"]

FROM scratch AS hostsvc
COPY --from=build /src/hostsvc/target/release/backsight-hostsvc /backsight-hostsvc
ENTRYPOINT ["/backsight-hostsvc"]
