//! Liar modes for end-to-end self-tests: each makes the probe break exactly one invariant, so
//! the checker must flag it under that clause. Every lie is armed by the first hook the probe
//! processes (capture, start from a point, wake), so a shrunk schedule ends at the op that set
//! it off.

use crate::canary::{Canary, M};
use std::sync::atomic::{AtomicBool, Ordering};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Lie {
    ClockBack,     // I1a
    ForeignTag,    // I2a
    TornCut,       // I2b
    DropFlushed,   // I3a
    DupHeartbeat,  // I4a
    FixedEntropy,  // I5
    FakeExit,      // I6a'
    FakeSize,      // I6b
}

pub const ALL: [(&str, Lie); 8] = [
    ("clock-back", Lie::ClockBack),
    ("foreign-tag", Lie::ForeignTag),
    ("torn-cut", Lie::TornCut),
    ("drop-flushed", Lie::DropFlushed),
    ("dup-heartbeat", Lie::DupHeartbeat),
    ("fixed-entropy", Lie::FixedEntropy),
    ("fake-exit", Lie::FakeExit),
    ("fake-size", Lie::FakeSize),
];

pub fn parse(s: &str) -> Result<Lie, String> {
    ALL.iter().find(|(n, _)| *n == s).map(|(_, l)| *l).ok_or_else(|| format!("unknown --lie {s}"))
}

pub const FORGED_WORKER: &str = "backsight-forged-worker";
pub const FAKE_SIZE_EXTRA: u64 = 1 << 20;
pub const FIXED_ENTROPY: [u8; 32] = [0x42; 32];

#[derive(Default)]
pub struct Lies {
    set: Vec<Lie>,
    armed: AtomicBool,
    fired: [AtomicBool; 8],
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
pub fn clock(lies: &Lies, prev_mono: Option<i64>, mono: i64) -> i64 {
    match prev_mono {
        Some(p) if lies.take(Lie::ClockBack) => p - 1,
        _ => mono,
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
    let m = M as u64;
    if c.g >= 2 * m && lies.take(Lie::TornCut) {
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

/// I3a: after flushed(s) went out, zero record s on the disk, as a lost fsync would.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
pub fn drop_flushed<D: crate::disklog::Dev>(lies: &Lies, d: &mut D, last_flushed: u64) -> std::io::Result<bool> {
    if last_flushed == 0 || !lies.take(Lie::DropFlushed) {
        return Ok(false);
    }
    d.write(last_flushed, &vec![0u8; crate::disklog::BLOCK])?; // record s lives in block s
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
        assert_eq!(clock(&x, Some(10), 20), 20);
        assert_eq!(disk_size(&x, 5), 5);
        let mut c = Canary::default();
        c.step("L");
        foreign_tag(&x, &mut c);
        assert_eq!(c.read_tag(1), Some(("L".into(), 1)));
    }

    #[test]
    fn clock_back_is_one_ns_back_once() {
        let x = armed(Lie::ClockBack);
        assert_eq!(clock(&x, Some(100), 200), 99);
        assert_eq!(clock(&x, Some(200), 300), 300);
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
        // Mirrors what the disk thread does on DropFlushed: zero the last flushed record's block.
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
        assert_eq!(r.prefix_end, 7);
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
