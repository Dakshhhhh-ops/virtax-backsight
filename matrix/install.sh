#!/usr/bin/env bash
# Installs one pinned single-node virtax release on THIS host (a throwaway GitHub runner: virtax has no uninstall).
# Adapted from maziazi-labs/virtax-restore-drill scripts/virtax-up.sh (runs 0.1.20 on ubuntu-26.04) and
# devprashant19/TwinCut live/install.sh (runs 0.1.27). Release files come from the bucket both scripts use.
#
#   VIRTAX_VERSION=0.1.20 matrix/install.sh && source .virtax/env
#
# Writes results/matrix/<version>/install.json (kernel, module family, vx --version, seconds).
# CLUSTER_EXTRA=FILE appends FILE to cluster.toml (@ADDRESS@ becomes this host's outside address):
# the trial workflow wires Backsight's guest and host service in this way (scripts/services.toml).
# When the release ships the Python SDK wheel (matrix/runner.py drives virtax through it), the
# wheel is checked against SHA256SUMS and installed for this user.
set -euo pipefail

VERSION=${VIRTAX_VERSION:?set VIRTAX_VERSION, e.g. 0.1.20}
VERSION=${VERSION#v}
POOL_SIZE=${POOL_SIZE:-64GiB}
releases=https://storage.googleapis.com/virtax-releases
dir=$PWD/.virtax
out=$PWD/results/matrix/$VERSION
extra=${CLUSTER_EXTRA:+$(realpath "$CLUSTER_EXTRA")}
started=$(date +%s)

fail() {
    echo "install.sh: $*" >&2
    # one line on the run's page, not only deep in the log
    if [ "${GITHUB_ACTIONS:-}" = true ]; then echo "::error title=virtax $VERSION install failed::$*"; fi
    exit 1
}

[[ $VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "VIRTAX_VERSION must be a release such as 0.1.20, not '$VERSION'"
[ "$(uname -sm)" = "Linux x86_64" ] || fail "needs x86-64 Linux, this is $(uname -sm)"
[ -e /dev/kvm ] || fail "/dev/kvm is missing: this runner has no nested KVM"
sudo -n true || fail "needs sudo without a password"
# virtax-up.sh: "Needs x86-64, /dev/kvm, kernel 6.17 or later".
[ "$(printf '%s\n' 6.17 "$(uname -r)" | sort -V | head -n 1)" = 6.17 ] || fail "kernel $(uname -r) is older than 6.17"
# GitHub runners ship /dev/kvm as root:kvm 0660; the runner user is not in kvm.
sudo chmod 666 /dev/kvm

mkdir -p "$out"

# Idempotent: a cluster this script already brought up at this version is left alone.
if [ -f "$dir/env" ] && [ -f "$dir/version" ] && [ "$(cat "$dir/version")" = "$VERSION" ]; then
    # shellcheck disable=SC1091
    source "$dir/env"
    if vx node list >/dev/null 2>&1; then
        echo "install.sh: virtax $VERSION already up"
        exit 0
    fi
fi

umask 077
mkdir -p "$dir/bin"
cd "$dir"

for file in virtax-install-linux-x86_64 vx-linux-x86_64.tar.gz SHA256SUMS; do
    curl -fsSL --retry 3 -o "$file" "$releases/releases/$VERSION/$file" \
        || fail "cannot download $releases/releases/$VERSION/$file"
done
grep -E ' \*?(virtax-install-linux-x86_64|vx-linux-x86_64\.tar\.gz)$' SHA256SUMS >wanted.sums
[ "$(wc -l <wanted.sums)" -eq 2 ] || fail "SHA256SUMS of $VERSION does not name both programs"
sha256sum -c wanted.sums
install -m 755 virtax-install-linux-x86_64 bin/virtax-install
tar -xzf vx-linux-x86_64.tar.gz -C bin vx

wheel=virtax-$VERSION-py3-none-any.whl
if grep -qE " \*?$wheel\$" SHA256SUMS; then
    curl -fsSL --retry 3 -o "$wheel" "$releases/releases/$VERSION/$wheel" || fail "cannot download $wheel"
    grep -E " \*?$wheel\$" SHA256SUMS | sha256sum -c
    python3 -m pip install --user --quiet "./$wheel" || fail "cannot install $wheel"
else
    echo "install.sh: $VERSION ships no Python SDK wheel; matrix/runner.py cannot drive it"
fi

read -r card address < <(ip -4 -json route get 1.1.1.1 | jq -r '.[0] | "\(.dev) \(.prefsrc)"')
[ -n "$card" ] && [ -n "$address" ] || fail "cannot tell which card leads outside"

# virtax-up.sh: "The installer reaches every node over SSH, this host included."
mkdir -p ~/.ssh
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519
grep -qxFf ~/.ssh/id_ed25519.pub ~/.ssh/authorized_keys 2>/dev/null || cat ~/.ssh/id_ed25519.pub >>~/.ssh/authorized_keys
chmod go-w ~
sudo systemctl start ssh
ssh-keyscan -H "$address" >>~/.ssh/known_hosts 2>/dev/null
ssh -o BatchMode=yes "$USER@$address" 'sudo -n true' || fail "cannot SSH to $USER@$address"

# virtax-up.sh: "With rp_filter at 1, or Docker's FORWARD policy of DROP, machines reach nothing outside".
echo 'net.ipv4.conf.all.rp_filter = 2' | sudo tee /etc/sysctl.d/99-virtax-rp-filter.conf >/dev/null
sudo sysctl -qp /etc/sysctl.d/99-virtax-rp-filter.conf
sudo iptables -C FORWARD -s 10.64.0.0/10 -j ACCEPT 2>/dev/null || sudo iptables -I FORWARD -s 10.64.0.0/10 -j ACCEPT
sudo iptables -C FORWARD -d 10.64.0.0/10 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null \
    || sudo iptables -I FORWARD -d 10.64.0.0/10 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT

# One-server cluster, copied from virtax-up.sh (proven on 0.1.20). Older/newer releases may want other keys:
# if virtax-install rejects this file, its error names the key, and install.json is never written.
# Releases before 0.1.14 (no installer/src/cluster_part.rs) have no cluster-level ssh/at or
# [cluster.worker]: each node names its own ssh/at and the worker its outside card
# (installer/src/spec.rs at v0.1.12, deny_unknown_fields).
# These releases parse this file but cannot run control and worker on one host: both bind
# telemetry :7402 on the same address (gate run 53133080867). One-host support arrived in 0.1.14
# (installer/src/one_host.rs). No preregistered row uses a release before 0.1.19.
patch=${VERSION##*.}
if [ "${VERSION%.*}" = "0.1" ] && [ "$patch" -lt 14 ]; then
cat >cluster.toml <<TOML
[release]
url = "$releases"
version = "$VERSION"

[cluster]
name_servers = ["1.1.1.1", "8.8.8.8"]

[[cluster.ranges]]
name = "ports"
use = "ports"
blocks = ["$address/32"]
only = [{ from = 30000, to = 32767 }]

[[cluster.ranges]]
name = "hosts"
use = "hosts"
blocks = ["$address/32"]

[[control]]
name = "ctl-0"
ssh = "$USER@$address"
at = "$address"

[[worker]]
name = "worker-0"
ssh = "$USER@$address"
at = "$address"
outside = "$card"

[worker.storage.pools.local]
file = "/var/lib/virtax/pool.img"
size = "$POOL_SIZE"

[[ingress]]
name = "ingress-0"
ssh = "$USER@$address"
at = "$address"
addresses = ["$address"]
TOML
else
cat >cluster.toml <<TOML
[release]
url = "$releases"
version = "$VERSION"

[cluster]
ssh = "$USER@$address"
at = "$address"
name_servers = ["1.1.1.1", "8.8.8.8"]

[[cluster.ranges]]
name = "ports"
use = "ports"
blocks = ["$address/32"]
only = [{ from = 30000, to = 32767 }]

[[cluster.ranges]]
name = "hosts"
use = "hosts"
blocks = ["$address/32"]

[cluster.worker]
outside = "$card"

[[control]]
name = "ctl-0"

[[worker]]
name = "worker-0"

[worker.storage.pools.local]
file = "/var/lib/virtax/pool.img"
size = "$POOL_SIZE"

[[ingress]]
name = "ingress-0"
addresses = ["$address"]
TOML
fi

if [ -n "$extra" ]; then
    [ -f "$extra" ] || fail "CLUSTER_EXTRA names $extra, which does not exist"
    { echo; sed "s|@ADDRESS@|$address|g" "$extra"; } >>cluster.toml
    if grep -n '@[A-Z_]*@' cluster.toml; then fail "cluster.toml still holds a placeholder (above)"; fi
fi

# The installer builds and loads virtax_host.ko from the release's virtax-host-dkms package
# (docs.virtax.dev/internals/host-module); we do not install the .deb by hand.
bin/virtax-install up cluster.toml || fail "virtax-install up failed for $VERSION (see its output above)"
[ -f .virtax-state/api-key ] || fail "virtax-install finished but wrote no .virtax-state/api-key"

cat >"$dir/env" <<ENV
export VIRTAX_API=$address
export VIRTAX_API_KEY="\$(cat "$dir/.virtax-state/api-key")"
export PATH="$dir/bin:\$PATH"
ENV
echo "$VERSION" >"$dir/version"
# shellcheck disable=SC1091
source ./env
if [ -n "${GITHUB_ENV:-}" ]; then echo "::add-mask::$VIRTAX_API_KEY"; fi
vx node list

# vx has no --version flag (run 53131698216). The binaries were checked against this
# release's SHA256SUMS above, so record the control build hash from `vx node list` instead.
vx_version=$(vx node list 2>/dev/null | awk '$2=="control"{print $(NF-1); exit}')
[ -n "$vx_version" ] || vx_version="unknown"
module=$(sudo modinfo -F version virtax_host 2>/dev/null || echo unknown)
dkms=$(sudo dkms status 2>/dev/null | grep -i virtax || echo none)
kernel=$(uname -r)
echo "install.sh: kernel $kernel, virtax_host module $module, dkms: $dkms"

jq -n --arg release "$VERSION" --arg kernel "$kernel" --arg module "$module" --arg dkms "$dkms" \
    --arg vx "$vx_version" --argjson seconds "$(($(date +%s) - started))" \
    '{release: $release, kernel: $kernel, module_version: $module, dkms: $dkms, vx_version: $vx, install_s: $seconds}' \
    >"$out/install.json"
echo "install.sh: virtax $VERSION is ready. Run: source $dir/env"
