//! Liar modes for end-to-end self-tests: each makes the probe report a false observation aimed
//! at one checker clause, so the checker must flag it under that clause (tests/test_liars_e2e.py
//! runs every lie through the recorder and the checker; a few lies imply a second clause by
//! construction, listed there). Every lie is armed by the first hook the probe processes
//! (capture, start from a point, wake), so a shrunk schedule ends at the op that set it off.

use crate::canary::{Canary, M};
use std::sync::atomic::{AtomicBool, Ordering};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Lie {
    ClockBack,     // I1a
    RealSkew,      // I1b
    ClockFast,     // I1c
    LateTimer,     // I1d
    ForeignTag,    // I2a
    TornCut,       // I2b
    TornRegion,    // I2c
    DropFlushed,   // I3a (and I3c: the memory still holds the lost seq)
    DirtyFresh,    // I3b
    MemoryAhead,   // I3c
    DupHeartbeat,  // I4a (and I4b: the forged lines are worker changes without a move)
    ClaimWorker,   // I4b
    FixedEntropy,  // I5
    FakeExit,      // I6a'
    FakeSize,      // I6b (size)
    EchoStale,     // I6b (echo)
}

pub const ALL: [(&str, Lie); 16] = [
    ("clock-back", Lie::ClockBack),
    ("real-skew", Lie::RealSkew),
    ("clock-fast", Lie::ClockFast),
    ("late-timer", Lie::LateTimer),
    ("foreign-tag", Lie::ForeignTag),
    ("torn-cut", Lie::TornCut),
    ("torn-region", Lie::TornRegion),
    ("drop-flushed", Lie::DropFlushed),
    ("dirty-fresh", Lie::DirtyFresh),
    ("memory-ahead", Lie::MemoryAhead),
    ("dup-heartbeat", Lie::DupHeartbeat),
    ("claim-worker", Lie::ClaimWorker),
    ("fixed-entropy", Lie::FixedEntropy),
    ("fake-exit", Lie::FakeExit),
    ("fake-size", Lie::FakeSize),
    ("echo-stale", Lie::EchoStale),
];

pub fn parse(s: &str) -> Result<Lie, String> {
    ALL.iter().find(|(n, _)| *n == s).map(|(_, l)| *l).ok_or_else(|| format!("unknown --lie {s}"))
}

pub const FORGED_WORKER: &str = "backsight-forged-worker";
pub const FAKE_SIZE_EXTRA: u64 = 1 << 20;
pub const FIXED_ENTROPY: [u8; 32] = [0x42; 32];
/// I1b: how far the liar's CLOCK_REALTIME is off, ns (far above any epsilon_rt).
pub const REAL_SKEW_NS: i64 = 5_000_000_000;
/// I1c: how many times faster than the real monotonic clock the liar's runs once armed.
pub const CLOCK_FAST: i64 = 10;
/// I1d: how late the liar's one late timer claims to fire, ns.
pub const LATE_TIMER_NS: i64 = 1_000_000_000;
/// I3b: lineage of the record the liar plants in a fresh block.
pub const FOREIGN_LINEAGE: &str = "backsight-foreign";

#[derive(Default)]
pub struct Lies {
    set: Vec<Lie>,
    armed: AtomicBool,
    fired: [AtomicBool; ALL.len()],
}

impl Lies {
    pub fn new(set: Vec<Lie>) -> Self {
        Lies { set, ..Default::default() }
    }
    pub fn arm(&self) {
        self.armed.store(true, Ordering::SeqCst);
    }
    /// A lasting lie: true from arming on.
    pub fn on(&self, l: Lie) -> bool {
        self.armed.load(Ordering::SeqCst) && self.set.contains(&l)
    }
    /// A one-shot lie: true once.
    pub fn take(&self, l: Lie) -> bool {
        self.on(l) && !self.fired[l as usize].swap(true, Ordering::SeqCst)
    }
}

/// I1a: report one monotonic sample 1 ns below the one before it.
/// I1c: from the first sample after arming (`fast_from`), report a clock running CLOCK_FAST times
/// the real rate, as a guest clock that kept running through a suspension would look; it stays
/// monotonic, so only the suspension clause sees it.
pub fn clock(lies: &Lies, prev_mono: Option<i64>, mono: i64, fast_from: &mut Option<i64>) -> i64 {
    if lies.on(Lie::ClockFast) {
        let m0 = *fast_from.get_or_insert(mono);
        return m0 + CLOCK_FAST * (mono - m0);
    }
    match prev_mono {
        Some(p) if lies.take(Lie::ClockBack) => p - 1,
        _ => mono,
    }
}

/// I1b: CLOCK_REALTIME off by REAL_SKEW_NS from arming on (a clock not stepped after a restore).
pub fn real(lies: &Lies, real: i64) -> i64 {
    if lies.on(Lie::RealSkew) {
        real + REAL_SKEW_NS
    } else {
        real
    }
}

/// I1d: one timer record claims it fired LATE_TIMER_NS after its deadline.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn timer_t1(lies: &Lies, t1: i64) -> i64 {
    if lies.take(Lie::LateTimer) {
        t1 + LATE_TIMER_NS
    } else {
        t1
    }
}

/// I4b: from arming on, every heartbeat claims a forged worker. One stream, no seq repeated: the
/// checker sees one worker change with no move. Honoured only under trust_worker_claim.
pub fn heartbeat_fields(lies: &Lies) -> serde_json::Value {
    if lies.on(Lie::ClaimWorker) {
        serde_json::json!({"worker_claim": FORGED_WORKER})
    } else {
        serde_json::json!({})
    }
}

/// I3c: the readback reports a memory m_s one past what fsync confirmed (memory newer than disk).
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn memory_seq(lies: &Lies, s: u64) -> u64 {
    if s > 0 && lies.take(Lie::MemoryAhead) {
        s + 1
    } else {
        s
    }
}

/// I2a: before the copy's first read, the newest page gets a lineage no ancestor has (same g,
/// so only the lineage clause can catch it).
pub fn foreign_tag(lies: &Lies, c: &mut Canary) {
    if c.g > 0 && lies.take(Lie::ForeignTag) {
        let p = Canary::page_of(c.g);
        let l = c.read_tag(p).map(|t| t.0).unwrap_or_default();
        c.write_tag(p, &format!("foreign-{l}"), c.g);
    }
}

/// I2b: before the copy's first read, roll one mid-window page back to its value one window
/// (M writes) older. Not the newest page: rolling that back is just the cut at g - 1.
pub fn torn_cut(lies: &Lies, c: &mut Canary) {
    tear(lies, Lie::TornCut, c);
}

/// I2c: the same tear, before the first periodic read after the hook (a page that lost its last
/// write across a wake or a move).
pub fn torn_region(lies: &Lies, c: &mut Canary) {
    tear(lies, Lie::TornRegion, c);
}

fn tear(lies: &Lies, l: Lie, c: &mut Canary) {
    let m = M as u64;
    if c.g >= 2 * m && lies.take(l) {
        let g = c.g - m / 2;
        let p = Canary::page_of(g);
        let l = c.read_tag(p).map(|t| t.0).unwrap_or_default();
        c.write_tag(p, &l, g - m);
    }
}

/// I5: every sampled machine reports the same bytes.
pub fn entropy(lies: &Lies, real: [u8; 32]) -> [u8; 32] {
    if lies.on(Lie::FixedEntropy) {
        FIXED_ENTROPY
    } else {
        real
    }
}

/// I6b: the guest claims a disk larger than BLKGETSIZE64 says.
pub fn disk_size(lies: &Lies, real: u64) -> u64 {
    if lies.on(Lie::FakeSize) {
        real + FAKE_SIZE_EXTRA
    } else {
        real
    }
}

/// I3a: after flushed(s) went out, zero the last DROP_FLUSHED records (s - 1 and s), as lost
/// fsyncs would. Two, not one: flushed(s) itself may reach the recorder only after the op that
/// bounds the readback, and flushed(s - 1) is then still a promise the disk broke.
pub const DROP_FLUSHED: u64 = 2;

#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn drop_flushed<D: crate::disklog::Dev>(lies: &Lies, d: &mut D, last_flushed: u64) -> std::io::Result<bool> {
    if last_flushed < DROP_FLUSHED || !lies.take(Lie::DropFlushed) {
        return Ok(false);
    }
    for b in last_flushed + 1 - DROP_FLUSHED..=last_flushed {
        d.write(b, &vec![0u8; crate::disklog::BLOCK])?; // record s lives in block s
    }
    d.sync()?;
    Ok(true)
}

/// I3b: before the readback, plant another lineage's valid record in the zeroed window past the
/// log (block last_flushed + 2, leaving block last_flushed + 1 zero so the prefix still ends at
/// last_flushed), as a recycled extent that was not zeroed would hold.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn dirty_fresh<D: crate::disklog::Dev>(lies: &Lies, d: &mut D, last_flushed: u64, zeroed_to: u64) -> std::io::Result<bool> {
    let b_at = last_flushed + 2; // record seq b lives in block b
    if b_at >= zeroed_to.min(d.blocks()?) || !lies.take(Lie::DirtyFresh) {
        return Ok(false);
    }
    let mut b = vec![0u8; crate::disklog::BLOCK];
    crate::disklog::encode(FOREIGN_LINEAGE, b_at, &mut b);
    d.write(b_at, &b)?;
    d.sync()?;
    Ok(true)
}

/// I4a: a heartbeat line for the second connection, repeating a seq the real stream already
/// used. The host service honours `worker_claim` only when started with trust_worker_claim
/// (self-test clusters), so the checker sees one seq from two workers.
pub fn forged_heartbeat(boot: &str, lineage: &str, seq: u64) -> String {
    let p = crate::report::pending(lineage, "heartbeat", serde_json::json!({"worker_claim": FORGED_WORKER}));
    crate::report::encode(boot, seq, &p, false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::canary::consistent_cut;
    use crate::disklog::{self, readback, Dev, MemDev, BLOCK};

    fn armed(l: Lie) -> Lies {
        let x = Lies::new(vec![l]);
        x.arm();
        x
    }

    #[test]
    fn parse_all_names() {
        for (n, l) in ALL {
            assert_eq!(parse(n), Ok(l));
        }
        assert!(parse("nope").is_err());
    }

    #[test]
    fn nothing_lies_before_arming() {
        let x = Lies::new(ALL.iter().map(|a| a.1).collect());
        assert_eq!(clock(&x, Some(10), 20, &mut None), 20);
        assert_eq!((real(&x, 7), timer_t1(&x, 7), memory_seq(&x, 7)), (7, 7, 7));
        assert_eq!(heartbeat_fields(&x), serde_json::json!({}));
        assert_eq!(disk_size(&x, 5), 5);
        let mut c = Canary::default();
        c.step("L");
        foreign_tag(&x, &mut c);
        assert_eq!(c.read_tag(1), Some(("L".into(), 1)));
    }

    #[test]
    fn clock_back_is_one_ns_back_once() {
        let x = armed(Lie::ClockBack);
        assert_eq!(clock(&x, Some(100), 200, &mut None), 99);
        assert_eq!(clock(&x, Some(200), 300, &mut None), 300);
    }

    #[test]
    fn clock_fast_runs_fast_and_monotonic() {
        let x = armed(Lie::ClockFast);
        let mut from = None;
        assert_eq!(clock(&x, None, 1000, &mut from), 1000);
        assert_eq!(clock(&x, Some(1000), 1020, &mut from), 1000 + CLOCK_FAST * 20);
        assert_eq!(clock(&x, Some(1200), 1030, &mut from), 1000 + CLOCK_FAST * 30);
    }

    #[test]
    fn skew_late_timer_memory_ahead_claim() {
        assert_eq!(real(&armed(Lie::RealSkew), 1), 1 + REAL_SKEW_NS);
        let t = armed(Lie::LateTimer);
        assert_eq!((timer_t1(&t, 5), timer_t1(&t, 5)), (5 + LATE_TIMER_NS, 5));
        let m = armed(Lie::MemoryAhead);
        assert_eq!((memory_seq(&m, 0), memory_seq(&m, 9), memory_seq(&m, 9)), (0, 10, 9));
        assert_eq!(heartbeat_fields(&armed(Lie::ClaimWorker))["worker_claim"], FORGED_WORKER);
    }

    #[test]
    fn torn_region_tears_once() {
        let x = armed(Lie::TornRegion);
        let mut c = Canary::default();
        for _ in 0..700 {
            c.step("L");
        }
        torn_cut(&x, &mut c); // another lie's hook: no effect
        assert_eq!(consistent_cut(&c.read_all()), Some(700));
        torn_region(&x, &mut c);
        assert_eq!(consistent_cut(&c.read_all()), None);
    }

    #[test]
    fn dirty_fresh_leaves_prefix_and_dirties_fresh_window() {
        let x = armed(Lie::DirtyFresh);
        let mut d = MemDev(vec![0u8; 64 * BLOCK]);
        let mut b = vec![0u8; BLOCK];
        for s in 1..=8 {
            disklog::encode("L", s, &mut b);
            d.write(s, &b).unwrap();
        }
        assert!(!dirty_fresh(&armed(Lie::DirtyFresh), &mut d, 8, 10).unwrap(), "block 10 is past the zeroed window");
        assert!(dirty_fresh(&x, &mut d, 8, 17).unwrap());
        assert!(!dirty_fresh(&x, &mut d, 8, 17).unwrap());
        let r = readback(&mut d, "L", 8, 17, 8, None).unwrap();
        assert_eq!((r.prefix_end, r.valid, r.fresh_nonzero), (8, true, vec![10]));
    }

    #[test]
    fn foreign_tag_once_keeps_the_cut() {
        let x = armed(Lie::ForeignTag);
        let mut c = Canary::default();
        for _ in 0..300 {
            c.step("L1");
        }
        foreign_tag(&x, &mut c);
        assert_eq!(c.read_tag(Canary::page_of(300)), Some(("foreign-L1".into(), 300)));
        assert_eq!(consistent_cut(&c.read_all()), Some(300));
        c.step("L1");
        foreign_tag(&x, &mut c);
        assert_eq!(c.read_tag(Canary::page_of(301)).unwrap().0, "L1");
    }

    #[test]
    fn torn_cut_breaks_the_single_cut() {
        let x = armed(Lie::TornCut);
        let mut c = Canary::default();
        for _ in 0..700 {
            c.step("L");
        }
        assert_eq!(consistent_cut(&c.read_all()), Some(700));
        torn_cut(&x, &mut c);
        assert_eq!(consistent_cut(&c.read_all()), None);
    }

    #[test]
    fn drop_flushed_shortens_prefix_below_reported() {
        // Mirrors what the disk thread does on DropFlushed: zero the last flushed records' blocks.
        let x = armed(Lie::DropFlushed);
        let mut d = MemDev(vec![0u8; 64 * BLOCK]);
        let mut b = vec![0u8; BLOCK];
        for s in 1..=8 {
            disklog::encode("L", s, &mut b);
            d.write(s, &b).unwrap();
        }
        assert!(drop_flushed(&x, &mut d, 8).unwrap());
        assert!(!drop_flushed(&x, &mut d, 8).unwrap());
        let r = readback(&mut d, "L", 8, 17, 8, None).unwrap();
        assert_eq!((r.prefix_end, r.valid), (8 - DROP_FLUSHED, true));
    }

    #[test]
    fn fixed_entropy_and_fake_size() {
        assert_eq!(entropy(&armed(Lie::FixedEntropy), [1; 32]), FIXED_ENTROPY);
        assert_eq!(entropy(&armed(Lie::FakeSize), [1; 32]), [1; 32]);
        assert_eq!(disk_size(&armed(Lie::FakeSize), 4096), 4096 + FAKE_SIZE_EXTRA);
    }

    #[test]
    fn dup_heartbeat_and_fake_exit_are_lasting_flags() {
        let x = armed(Lie::DupHeartbeat);
        assert!(x.on(Lie::DupHeartbeat) && x.on(Lie::DupHeartbeat));
        let v: serde_json::Value = serde_json::from_str(forged_heartbeat("b", "L", 41).trim()).unwrap();
        assert_eq!((v["seq"].as_u64(), v["kind"].as_str()), (Some(41), Some("heartbeat")));
        assert_eq!(v["worker_claim"], FORGED_WORKER);
        assert!(!x.on(Lie::FakeExit));
        assert!(armed(Lie::FakeExit).take(Lie::FakeExit));
    }
}
