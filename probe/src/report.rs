//! Buffered reporting to the host service: JSON lines over TCP, one global seq per copy.
//!
//! The host service is reached over IPv4 at its `at` address on the machine's own worker
//! (https://docs.virtax.dev/setup/services.md#reach-a-host-service-from-a-machine); there is no
//! vsock. It answers each line with "<seq>\n" once it holds the record. Unacked records are sent
//! again on the next connection (after a move, a fork, or a host-service restart) and marked
//! `resent: true`, so a checker can tell a resend from a second running copy.
//!
//! Every line carries `boot`, the id of this probe process: seq restarts at 1 when the machine
//! boots again (a stop and start), so a record's identity is (machine, lineage, boot, seq).

use serde_json::{json, Map, Value};
use std::collections::VecDeque;

/// A record before the reporter gives it a seq.
pub struct Pending {
    pub lineage: String,
    pub kind: &'static str,
    pub fields: Map<String, Value>,
}

pub fn pending(lineage: &str, kind: &'static str, fields: Value) -> Pending {
    let fields = match fields {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    Pending { lineage: lineage.to_string(), kind, fields }
}

/// One line of the contract in docs/history-schema.md (src=probe), minus what the host service
/// adds (machine, worker, rt, id).
pub fn encode(boot: &str, seq: u64, p: &Pending, resent: bool) -> String {
    let mut m = Map::new();
    m.insert("src".into(), json!("probe"));
    m.insert("boot".into(), json!(boot));
    m.insert("lineage".into(), json!(p.lineage));
    m.insert("seq".into(), json!(seq));
    m.insert("kind".into(), json!(p.kind));
    for (k, v) in &p.fields {
        m.insert(k.clone(), v.clone());
    }
    if resent {
        m.insert("resent".into(), json!(true));
    }
    let mut s = Value::Object(m).to_string();
    s.push('\n');
    s
}

pub struct Outbox {
    boot: String,
    next_seq: u64,
    /// (seq, record, sent on an earlier connection)
    q: VecDeque<(u64, Pending, bool)>,
    /// How many of q went out on the current connection.
    sent: usize,
    pub cap: usize,
    pub dropped: u64,
}

impl Outbox {
    pub fn new(cap: usize, boot: &str) -> Self {
        Outbox { boot: boot.to_string(), next_seq: 1, q: VecDeque::new(), sent: 0, cap, dropped: 0 }
    }

    /// Give the record the next seq. Seq is strictly increasing in the order records reach here.
    pub fn push(&mut self, p: Pending) -> u64 {
        let s = self.next_seq;
        self.next_seq += 1;
        if self.q.len() >= self.cap {
            // shortcut: drops the oldest unacked record (counted, logged to stderr) when the host
            // service stays away past `cap` records; upgrade to a spill file if real runs hit it.
            self.q.pop_front();
            self.sent = self.sent.saturating_sub(1);
            self.dropped += 1;
        }
        self.q.push_back((s, p, false));
        s
    }

    /// The last seq given out (after take_unsent: the last one sent).
    pub fn last_seq(&self) -> u64 {
        self.next_seq - 1
    }

    /// Lines not yet sent on this connection; marks them sent.
    pub fn take_unsent(&mut self) -> String {
        let mut out = String::new();
        for (s, p, before) in self.q.iter().skip(self.sent) {
            out.push_str(&encode(&self.boot, *s, p, *before));
        }
        self.sent = self.q.len();
        out
    }

    pub fn ack(&mut self, upto: u64) {
        while let Some((s, _, _)) = self.q.front() {
            if *s > upto {
                break;
            }
            self.q.pop_front();
            self.sent = self.sent.saturating_sub(1);
        }
    }

    /// The connection is gone: what went out on it and was not acked goes again, marked resent.
    pub fn reconnect(&mut self) {
        for e in self.q.iter_mut().take(self.sent) {
            e.2 = true;
        }
        self.sent = 0;
    }

    #[cfg(test)]
    pub fn len(&self) -> usize {
        self.q.len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn line(s: &str) -> Value {
        serde_json::from_str(s.trim()).unwrap()
    }

    #[test]
    fn encodes_schema_fields() {
        let p = pending("L2", "clock", json!({"mono": 5, "mono_raw": 4, "real": 3, "tsc": 2}));
        let v = line(&encode("b1", 9, &p, false));
        assert_eq!(v["src"], "probe");
        assert_eq!(v["lineage"], "L2");
        assert_eq!(v["seq"], 9);
        assert_eq!(v["kind"], "clock");
        assert_eq!(v["mono"], 5);
        assert_eq!(v["boot"], "b1");
        assert!(v.get("resent").is_none());
    }

    /// The exact bytes tests/test_contract_e2e.py builds its probe lines to (serde_json sorts keys).
    #[test]
    fn wire_form_is_the_contract_fixture() {
        let p = pending("L1", "disk_read", json!({"prefix_end": 3, "valid": true, "fresh_nonzero": [], "m_s": 0}));
        assert_eq!(
            encode("b1", 7, &p, true),
            "{\"boot\":\"b1\",\"fresh_nonzero\":[],\"kind\":\"disk_read\",\"lineage\":\"L1\",\"m_s\":0,\"prefix_end\":3,\"resent\":true,\"seq\":7,\"src\":\"probe\",\"valid\":true}\n"
        );
    }

    /// The echo kinds (probe/src/echo.rs) in the form checker/i6_settle.py reads: only `token`.
    #[test]
    fn echo_kinds_wire_form() {
        for k in ["echo_req", "echo"] {
            let p = pending("L1", k, json!({"token": "00000000000000ab-10.64.0.7"}));
            assert_eq!(
                encode("b1", 3, &p, false),
                format!("{{\"boot\":\"b1\",\"kind\":\"{k}\",\"lineage\":\"L1\",\"seq\":3,\"src\":\"probe\",\"token\":\"00000000000000ab-10.64.0.7\"}}\n")
            );
        }
    }

    #[test]
    fn seq_strictly_increases_and_acks_drop() {
        let mut o = Outbox::new(100, "b");
        for _ in 0..5 {
            o.push(pending("L", "heartbeat", json!({})));
        }
        let out = o.take_unsent();
        let seqs: Vec<u64> = out.lines().map(|l| line(l)["seq"].as_u64().unwrap()).collect();
        assert_eq!(seqs, vec![1, 2, 3, 4, 5]);
        assert_eq!(o.take_unsent(), "");
        o.ack(3);
        assert_eq!(o.len(), 2);
    }

    #[test]
    fn reconnect_resends_unacked_marked_resent() {
        let mut o = Outbox::new(100, "b");
        o.push(pending("L", "heartbeat", json!({})));
        o.push(pending("L", "heartbeat", json!({})));
        o.take_unsent();
        o.ack(1);
        o.push(pending("L", "heartbeat", json!({})));
        o.reconnect();
        let out: Vec<Value> = o.take_unsent().lines().map(line).collect();
        assert_eq!(out.len(), 2);
        assert_eq!((out[0]["seq"].as_u64(), out[0].get("resent").is_some()), (Some(2), true));
        assert_eq!((out[1]["seq"].as_u64(), out[1].get("resent").is_some()), (Some(3), false));
    }

    #[test]
    fn cap_drops_oldest() {
        let mut o = Outbox::new(2, "b");
        for _ in 0..3 {
            o.push(pending("L", "heartbeat", json!({})));
        }
        assert_eq!(o.dropped, 1);
        assert_eq!(o.last_seq(), 3);
    }
}
