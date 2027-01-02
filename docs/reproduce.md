# Reproduce

Everything runs on GitHub Actions: hosted `ubuntu-26.04` runners have nested KVM and a kernel new enough for virtax, and virtax has no uninstall, so a throwaway runner is the right place to install it. Nothing needs to be installed on your own machine; the only tool used below is the [GitHub CLI](https://cli.github.com/) to start workflows and fetch their artifacts, and the Actions tab in the browser does the same.

Fork or clone `Dakshhhhh-ops/virtax-backsight`, then run the steps in order. Commands are given for the `gh` CLI; replace `-R Dakshhhhh-ops/virtax-backsight` with your fork.

## 1. Unit, property and mutation tests (`ci.yml`)

Runs on every push and pull request, and by hand:

```sh
gh workflow run ci.yml -R Dakshhhhh-ops/virtax-backsight
sleep 5; RUN_ID=$(gh run list -R Dakshhhhh-ops/virtax-backsight --workflow ci.yml -L1 --json databaseId -q '.[0].databaseId')
gh run watch $RUN_ID -R Dakshhhhh-ops/virtax-backsight
```

Job `python`: `matrix/gate.py --self-test`, then `pytest` over the whole repository, which includes the checker unit tests, the Hypothesis property test, the mutation test (it rewrites `results/tables/mutation_score.json`), the stats tests, the shrink tests (ddmin on a synthetic stand-in, and `tests/test_shrink_real.py`: the legality check, the fault filter and the keep rule with a fake trial runner) and `report/test_tables.py`. Job `rust`: `cargo test` in `probe/` and `hostsvc/`, which on Linux includes the probe's end-to-end liar-mode test (`probe/tests/e2e_linux.rs`). No KVM and no virtax are needed for this step.

To run the same locally, if you prefer (off Linux, the 38 probe tests skip): Python 3 with `pytest`, `pyyaml` and `hypothesis` (`scipy` optional, for the cross-check in `tests/test_stats.py`), then from the repository root:

```sh
python -m pytest -q
python -m stats.power
```

`python -m stats.power` prints the S1 design numbers used in [method.md](method.md) section 5:

```
S1 m=4 n=50 Holm bars: [7, 6, 6, 5]
q for 80% power: 0.176  95%: 0.223
x_F=1 first bar: 9  x_F=2: 11
p99 needs n >= 299
```

## 2. Release gate (`gate.yml`)

Installs each virtax release on its own fresh runner and runs the lifecycle smoke (`matrix/smoke.py`: create an OCI machine, capture, start from the point, hibernate, wake, remove). A release is `usable` only if it installed and every smoke step passed.

```sh
gh workflow run gate.yml -R Dakshhhhh-ops/virtax-backsight
# or a subset:
gh workflow run gate.yml -R Dakshhhhh-ops/virtax-backsight -f releases='["0.1.19","0.1.20","0.1.21"]'
sleep 5; RUN_ID=$(gh run list -R Dakshhhhh-ops/virtax-backsight --workflow gate.yml -L1 --json databaseId -q '.[0].databaseId')
gh run watch $RUN_ID -R Dakshhhhh-ops/virtax-backsight
gh run download $RUN_ID -R Dakshhhhh-ops/virtax-backsight -n gate -D results/gate
```

The default input is every release from 0.1.11 to 0.1.30. The `gate` job writes `results/gate/gate.json` with each release's status (`usable`, `install_failed`, `smoke_failed` or `missing`), kernel, module version, install time, the failed step and the error. Releases 0.1.11 to 0.1.13 fail here: they cannot run control and worker on one host (both bind telemetry port 7402), so gate coverage is 0.1.14 to 0.1.30, 17 of 20 ([limits.md](limits.md) section 5). No preregistered row uses a release before 0.1.19. Commit `results/gate/gate.json`; `python -m matrix.runner step ...` refuses to plan a queue step without it.

## 3. Trials (`trial.yml`)

`trial.yml` runs campaign trials on fresh runners with `matrix/runner.py`, one block per job. It wraps the repository's own scripts:

```sh
# N trials of one row on one arm and release; seeds are the first N lines of prereg/seeds.txt
# thresholds come from prereg/prereg.yaml, run settings from matrix/run.yaml; IMAGE is the probe image to boot
IMAGE=<probe image> scripts/run-row.sh 2058 CAL 0.1.20 10   # calibration: P release, arm CAL, never counted in S1
IMAGE=<probe image> scripts/run-row.sh 2058 P   0.1.20 10   # S1 block, P arm
IMAGE=<probe image> scripts/run-row.sh 2058 F   0.1.21 10   # S1 block, F arm

# one seed's schedule again, into results/raw/replay/ (never counted)
scripts/replay.sh <SEED> 0.1.20 2058 P
```

Each command installs the release first (`matrix/install.sh`; set `NO_INSTALL=1` to skip when the runner already has it), starts the recorder, runs the seeded schedule with its faults, waits the settle time, cleans up, writes `<seed>.jsonl`, `<seed>.env.json` and `<seed>.verdict.json` under `results/raw/<row>/<arm>/<release>/`, and checks the history. These scripts need `/dev/kvm`, passwordless sudo and x86-64 Linux with kernel 6.17 or later, which is why they run on a runner and not on a laptop.

Order of a campaign, as preregistered in `prereg/s1_selection.yaml`:

1. Calibration: 10 `CAL` trials per single-node candidate row on its P release (rows whose P and F passed the gate).
2. Apply the selection rule: `python -m report.tables` prints the rule's pick in `results/tables/calibration.md`. Commit `prereg/s1.yaml` with those rows and `n: 50` before the first S1 trial.
3. S1: for each committed row, 50 trials per arm in alternating blocks of 10 (P, F, P, F, ...), each block on a fresh runner.

### The whole campaign (`campaign.yml`)

On a fork, enable Actions once (Actions tab > "I understand my workflows"); nothing else is needed: no secrets, images go to the public ttl.sh registry. To see the whole pipeline first, run Actions > campaign > Run workflow with `stage` `quick`: row #2058, 2 seeds on its P release and 2 on its F release, one job each, about 15 minutes; the run page's summary says in plain words how many trials were flagged per arm, and the artifact `campaign-quick-<run id>` holds the histories under `results/quick/raw/` (never read by the tables).

For the experiment, run it with `stage` `cal` (calibration) or `s1` (after `prereg/s1.yaml` is committed) and `max-parallel` (1 to 20). The `plan` job runs `python -m matrix.plan plan <stage>`: for every arm of the queue step in `matrix/run.yaml`, the top-up rule (`matrix/seeds.py:top_up`) reads what `results/raw/` holds and names the seeds still needed, cut into blocks of 10 consecutive seed lines, per row P, F, P, F, ... Each `block` job is `trial.yml` (called as a reusable workflow) for one block: a fresh runner, `row`/`arm`/`release`, `seeds` seeds starting at seeds.txt line `first`. The `collect` job merges every block artifact into `results/raw/` (`scripts/collect.sh`: a file already there is never overwritten), moves any block (the trials one runner ran) with more than `void_fraction` harness errors or missing verdicts to `results/raw/void/`, writes `results/raw/<STEP>-campaign.json` (every arm's valid count, non-valid trials, extra seeds used and state), regenerates the tables and uploads the artifact `campaign-<stage>-<run id>`. It never pushes. Inspect the artifact, then merge it locally and commit:

```sh
gh run download <RUN_ID> -R Dakshhhhh-ops/virtax-backsight -n campaign-cal-<RUN_ID> -D ../campaign
scripts/collect.sh cal ../campaign          # same merge, void pass and tables as the collect job
python -m matrix.plan status cal            # per arm: valid trials, flagged, not valid, extra seeds used
```

Dispatch again to run what is still needed: every non-valid trial (harness error, or in a voided block) uses up its seed and is replaced by the next unused seed line, up to `extra_seeds_max` per arm (`prereg/s1_selection.yaml`); an arm that cannot reach n within that is reported `incomplete` and gets no more jobs. The `seeds` input (the first K seeds per arm) is only for smoke-testing the machinery; like `quick`, it keeps its results in `results/quick/`, which no table reads, and its artifact is named `campaign-<stage>-smoke-<run id>`.

### Shrinking a violation (`shrink.yml`)

Actions > shrink > Run workflow, with the violating trial's `row`, `arm`, `release`, `seed` (the seed value as in `prereg/seeds.txt` and the history's file name, not a line number), the `clause` that fired and `repeats` (trials per candidate, default 3). From the command line:

```sh
gh workflow run shrink.yml -R Dakshhhhh-ops/virtax-backsight -f row=2058 -f arm=P -f release=0.1.20 \
  -f seed=14502255285767560638 -f clause=I6a -f repeats=3
```

It builds the images, installs the release and checks the probe path as `trial.yml` does (no secrets; ttl.sh), then runs `python -m shrink.real` on that one runner: ddmin over the seed's ops, every legal candidate a real trial of `matrix/runner.py`, kept by the rule in [method.md](method.md) section 9, the core then scored in 10 fresh trials. The artifact `shrink-<row>-<arm>-<release>-<seed>` holds `results/shrink/report.json` (rule, original and core op ids, every trial with the clauses it fired, the score), `core.json` (the minimal schedule, runnable as is by `run_trial(..., schedule=)`), and every trial's history, env stamp and verdict under `results/shrink/shrink/` (candidates) and `results/shrink/score/` (the core). The step summary gives ops before and after. A schedule that does not reproduce by the rule in the first place ends the job as failed with `status: not_reproduced`. Shrink trials are never written under `results/raw/`, so no table reads them.

## 4. Tables and the README Results section

```sh
report/report.sh --write   # regenerate results/tables/*.md and the README's Results section
report/report.sh           # check only: fails if what is committed differs from what results/ regenerates
```

`report/tables.py` reads `prereg/ground_truth.yaml`, `prereg/s1.yaml`, `results/gate/gate.json`, every `results/raw/**/<seed>.verdict.json` and `results/tables/mutation_score.json`. Output has no clocks in it, so the check is a plain diff. A missing input becomes an explicit reason in the tables ("not run (gate not yet run)", "S1 rows not committed yet"), never a blank; with no verdicts at all the README says "No campaign results yet".

## 5. Checking one history by hand

The checker is a pure function, so any committed or downloaded history can be rechecked:

```sh
python - <<'PY'
import yaml, checker
from store import history
path = "results/samples/2058-P-0.1.20-14502255285767560638.jsonl.gz"  # any history, .jsonl or .jsonl.gz
params = yaml.safe_load(open("prereg/prereg.yaml"))
for v in checker.check(history.fix_lineage(history.read_history(path)), history.read_env(path), params):
    print(v["clause"], v["detail"], v["record_ids"])
PY
```

`python -m store.history verify <dir or file>...` does the same for every history under a path and compares the result with its committed `<seed>.verdict.json` (thresholds from the env stamp's `params`).

History files are git-ignored (they are large). A trial's raw `<seed>.jsonl` becomes `<seed>.jsonl.gz` when finalized (`python -m store.history finalize`: gzip, with the canary_g reports no clause reads folded into spans, which leaves every verdict as it was; [history-schema.md](history-schema.md)). During a campaign they travel as workflow artifacts; once a stage is committed, `scripts/publish-histories.sh <stage>` puts them on the GitHub Release `campaign-<stage>`, one tar per row and arm, after checking that every one gives its committed verdict again. To recheck a stage:

```sh
gh release download campaign-s1 -R Dakshhhhh-ops/virtax-backsight -p '2051-P.tar' -p SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
tar -xf 2051-P.tar -C results/raw && python -m store.history verify results/raw/2051/P
```

To recheck everything at once with no download on your machine, run the `recheck` workflow (`.github/workflows/recheck.yml`; from a fork it needs no secrets and no KVM): it downloads releases `campaign-cal`, `campaign-s1`, `exploratory` and `heldout`, checks them against SHA256SUMS, verifies every history against its committed verdict (for an exploratory row, its `exploratory` field too), computes the API baseline (`results/tables/baseline.md`) over calibration and Stage 1, runs the linearizability analysis (`results/tables/linearizability.md`) and the mutators on real Stage 1 recordings (`results/tables/mutation_real.md`):

```sh
gh workflow run recheck.yml -R <your fork>    # then: gh run watch, and the run summary lists the counts
```

`results/samples/` (committed) holds a real clean trial and one history per liar mode, finalized, for the site's viewer; each gives its committed verdict again (`tests/test_history_store.py`).
