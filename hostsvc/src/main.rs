//! backsight-hostsvc: a virtax host service (https://docs.virtax.dev/setup/services.md#add-a-host-service).
//!
//! The worker runs it once per worker and adds `--listen=<at>`, `--config=<json file>` and
//! `--worker=<socket>`; the environment holds VIRTAX_NODE (the worker's name) and VIRTAX_DATA
//! (https://docs.virtax.dev/setup/services.md#what-a-worker-gives-a-host-service).
//! Probes connect over TCP to <at>:<port> and send JSON lines. We ask the worker
//! `virtax.cluster.Hosted/WhoIs` with the peer's IPv4 address ("A machine's packets reach the
//! service with the machine's own address as their source") before a connection's first line and
//! again before any line that follows a silence of `whois_after_idle_ms` on it, then tag every record with
//! `machine`, `worker`, `host_rt` (this host's receive time; the recorder stamps `rt` on its own
//! clock) and `id`, answer "<seq>\n", and stream the line to the recorder. A probe's
//! `worker_claim` replaces `worker` only under `trust_worker_claim` (liar self-test clusters).
//! While the recorder is unreachable, lines wait in memory.
//!
//! Asking again after a silence is what keeps the tag right when an address changes hands: a copy
//! started from a point of a removed machine can get its address and carry on the removed
//! machine's TCP connection, and the hand-over always leaves the connection silent (the old holder
//! is removed before the copy is given the address and starts).
//!
//! Config (JSON): {"recorder": "host:port", "port": 7070, "trust_worker_claim": false, "buffer_max": 1000000,
//! "whois_after_idle_ms": 50}

#[allow(dead_code)]
#[path = "../../probe/src/h2.rs"]
mod h2;

use serde_json::{json, Value};
use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Write};
use std::net::{IpAddr, TcpListener, TcpStream, ToSocketAddrs};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

struct Cfg {
    listen: String,
    worker_sock: String,
    recorder: String,
    port: u16,
    trust_worker_claim: bool,
    buffer_max: usize,
    whois_after_idle: Duration,
}

fn parse(args: &[String]) -> Result<Cfg, String> {
    let get = |k: &str| args.iter().rev().find_map(|a| a.strip_prefix(k).map(|v| v.to_string()));
    let listen = get("--listen=").ok_or("missing --listen= (the worker adds it)")?;
    let worker_sock = get("--worker=").unwrap_or_default();
    let cfg: Value = match get("--config=") {
        Some(p) => serde_json::from_str(&std::fs::read_to_string(&p).map_err(|e| format!("{p}: {e}"))?).map_err(|e| format!("{p}: {e}"))?,
        None => Value::Null,
    };
    Ok(Cfg {
        listen,
        worker_sock,
        recorder: cfg["recorder"].as_str().ok_or("config needs \"recorder\": \"host:port\"")?.to_string(),
        port: cfg["port"].as_u64().unwrap_or(7070) as u16,
        trust_worker_claim: cfg["trust_worker_claim"].as_bool().unwrap_or(false),
        buffer_max: cfg["buffer_max"].as_u64().unwrap_or(1_000_000) as usize,
        whois_after_idle: Duration::from_millis(cfg["whois_after_idle_ms"].as_u64().unwrap_or(50)),
    })
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let cfg = match parse(&args) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("backsight-hostsvc: {e}");
            std::process::exit(2);
        }
    };
    let worker = std::env::var("VIRTAX_NODE").unwrap_or_default();
    let (tx, rx) = channel::<String>();
    let (rec, cap) = (cfg.recorder.clone(), cfg.buffer_max);
    thread::spawn(move || forward(rx, &rec, cap));
    let l = match TcpListener::bind((cfg.listen.as_str(), cfg.port)) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("backsight-hostsvc: listen {}:{}: {e}", cfg.listen, cfg.port);
            std::process::exit(1);
        }
    };
    eprintln!("backsight-hostsvc: worker {worker}, listening on {}:{}, recorder {}", cfg.listen, cfg.port, cfg.recorder);
    let ids = Ids::new();
    let ids: &'static Ids = Box::leak(Box::new(ids));
    for c in l.incoming() {
        let Ok(c) = c else { continue };
        let (tx, worker, sock, trust, idle) = (tx.clone(), worker.clone(), cfg.worker_sock.clone(), cfg.trust_worker_claim, cfg.whois_after_idle);
        thread::spawn(move || {
            let peer = c.peer_addr().map(|a| a.ip()).ok();
            let who = move || peer.and_then(|ip| who_is(&sock, ip));
            if let Err(e) = serve_probe(c, who, idle, &worker, trust, ids, &tx) {
                eprintln!("backsight-hostsvc: probe conn: {e}");
            }
        });
    }
}

/// Unique record ids: this process's start time plus a counter.
struct Ids {
    start: u128,
    n: AtomicU64,
}

impl Ids {
    fn new() -> Self {
        Ids { start: SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0), n: AtomicU64::new(0) }
    }
    fn next(&self, worker: &str) -> String {
        format!("probe:{worker}:{}:{}", self.start, self.n.fetch_add(1, Ordering::SeqCst))
    }
}

fn now_s() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

/// Trust boundary: a probe may not set who it is. Returns the tagged line and its seq.
fn tag(line: &str, machine: Option<&str>, worker: &str, trust_claim: bool, rt: f64, id: String) -> Option<(String, u64)> {
    let mut v: Value = serde_json::from_str(line).ok()?;
    let m = v.as_object_mut()?;
    if m.get("src").and_then(|s| s.as_str()) != Some("probe") {
        return None;
    }
    let seq = m.get("seq")?.as_u64()?;
    for k in ["machine", "worker", "rt", "host_rt", "id"] {
        m.remove(k);
    }
    let claim = m.remove("worker_claim").and_then(|c| c.as_str().map(String::from));
    let w = match claim {
        Some(c) if trust_claim => c,
        _ => worker.to_string(),
    };
    m.insert("machine".into(), json!(machine));
    m.insert("worker".into(), json!(w));
    m.insert("host_rt".into(), json!(rt));
    m.insert("id".into(), json!(id));
    Some((v.to_string(), seq))
}

/// Tags each line with `who()`'s answer, asked before the first line and again before a line the
/// connection was silent for `idle` or longer before sending.
fn serve_probe(
    c: TcpStream,
    mut who: impl FnMut() -> Option<String>,
    idle: Duration,
    worker: &str,
    trust: bool,
    ids: &Ids,
    tx: &Sender<String>,
) -> std::io::Result<()> {
    let mut w = c.try_clone()?;
    let mut r = BufReader::new(c);
    let mut machine: Option<Option<String>> = None; // None until first asked
    let mut buf = String::new();
    loop {
        buf.clear();
        let waited = Instant::now();
        if r.read_line(&mut buf)? == 0 {
            return Ok(());
        }
        let rt = now_s(); // the line's arrival, not the end of a WhoIs asked for it
        if machine.is_none() || waited.elapsed() >= idle {
            machine = Some(who());
        }
        let line = buf.strip_suffix('\n').unwrap_or(&buf);
        let line = line.strip_suffix('\r').unwrap_or(line);
        match tag(line, machine.as_ref().and_then(|m| m.as_deref()), worker, trust, rt, ids.next(worker)) {
            Some((t, seq)) => {
                let _ = tx.send(t);
                writeln!(w, "{seq}")?;
            }
            None => eprintln!("backsight-hostsvc: dropped a line that is not a probe record"),
        }
    }
}

/// WhoIsRequest { string address = 1; } -> Placed { string id = 1; ... }
/// (github.com/boxd-sh/virtax cluster/proto/virtax/cluster/hosted.proto, cluster.proto)
fn who_is_request(ip: &str) -> Vec<u8> {
    let mut m = Vec::new();
    h2::pb_string(&mut m, 1, ip);
    m
}

fn placed_id(answer: &[u8]) -> Option<String> {
    h2::pb_fields(answer)?.into_iter().find(|f| f.0 == 1).map(|f| String::from_utf8_lossy(&f.2).into_owned())
}

#[cfg(unix)]
fn who_is(sock: &str, ip: IpAddr) -> Option<String> {
    let ip = match ip {
        IpAddr::V6(v6) => v6.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(IpAddr::V6(v6)),
        v4 => v4,
    };
    let mut s = std::os::unix::net::UnixStream::connect(sock).ok()?;
    let _ = s.set_read_timeout(Some(Duration::from_secs(5)));
    match h2::unary_call(&mut s, "/virtax.cluster.Hosted/WhoIs", &who_is_request(&ip.to_string())) {
        Ok(a) => placed_id(&a),
        Err(e) => {
            eprintln!("backsight-hostsvc: WhoIs {ip}: {e}");
            None
        }
    }
}

#[cfg(not(unix))]
fn who_is(_sock: &str, _ip: IpAddr) -> Option<String> {
    None
}

/// Stream lines to the recorder, holding them while it is unreachable.
fn forward(rx: Receiver<String>, recorder: &str, cap: usize) {
    let mut q: VecDeque<String> = VecDeque::new();
    let mut conn: Option<TcpStream> = None;
    let mut next_try = Instant::now();
    let mut dropped = 0u64;
    loop {
        match rx.recv_timeout(Duration::from_millis(20)) {
            Ok(l) => {
                push_capped(&mut q, l, cap, &mut dropped);
                while let Ok(l) = rx.try_recv() {
                    push_capped(&mut q, l, cap, &mut dropped);
                }
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) if q.is_empty() => return,
            Err(RecvTimeoutError::Disconnected) => {}
        }
        if conn.is_none() && Instant::now() >= next_try {
            conn = recorder
                .to_socket_addrs()
                .ok()
                .and_then(|mut a| a.next())
                .and_then(|a| TcpStream::connect_timeout(&a, Duration::from_millis(500)).ok());
            if conn.is_none() {
                next_try = Instant::now() + Duration::from_millis(500);
            }
        }
        if let Some(c) = &mut conn {
            while let Some(l) = q.front() {
                // shortcut: a line is dropped from the queue once the kernel takes it; a recorder
                // that dies with unread socket data loses those lines. Upgrade to recorder acks if
                // the recorder ever restarts mid-trial.
                if c.write_all(l.as_bytes()).and_then(|_| c.write_all(b"\n")).is_err() {
                    conn = None;
                    break;
                }
                q.pop_front();
            }
        }
    }
}

fn push_capped(q: &mut VecDeque<String>, l: String, cap: usize, dropped: &mut u64) {
    if q.len() >= cap {
        q.pop_front();
        *dropped += 1;
        eprintln!("backsight-hostsvc: recorder away, {dropped} lines dropped at the buffer cap");
    }
    q.push_back(l);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tag_sets_identity_and_strips_forged_fields() {
        let line = r#"{"src":"probe","lineage":"L1","seq":7,"kind":"heartbeat","machine":"evil","worker":"evil","rt":1,"host_rt":2,"id":"x"}"#;
        let (t, seq) = tag(line, Some("mch_1"), "worker-2", false, 12.5, "id-1".into()).unwrap();
        let v: Value = serde_json::from_str(&t).unwrap();
        assert_eq!(seq, 7);
        assert_eq!(v["machine"], "mch_1");
        assert_eq!(v["worker"], "worker-2");
        assert_eq!(v["host_rt"], 12.5);
        assert!(v.get("rt").is_none()); // rt is the recorder's to stamp
        assert_eq!(v["id"], "id-1");
        assert_eq!(v["lineage"], "L1");
    }

    #[test]
    fn worker_claim_only_when_trusted() {
        let line = r#"{"src":"probe","lineage":"L","seq":3,"kind":"heartbeat","worker_claim":"forged"}"#;
        let v = |trust| -> Value { serde_json::from_str(&tag(line, None, "w1", trust, 0.0, "i".into()).unwrap().0).unwrap() };
        assert_eq!(v(false)["worker"], "w1");
        assert!(v(false).get("worker_claim").is_none());
        assert_eq!(v(true)["worker"], "forged");
        assert!(v(true)["machine"].is_null());
    }

    #[test]
    fn rejects_non_probe_lines() {
        assert!(tag(r#"{"src":"driver","seq":1}"#, None, "w", false, 0.0, "i".into()).is_none());
        assert!(tag("not json", None, "w", false, 0.0, "i".into()).is_none());
        assert!(tag(r#"{"src":"probe"}"#, None, "w", false, 0.0, "i".into()).is_none());
    }

    #[test]
    fn whois_wire_forms() {
        assert_eq!(who_is_request("10.64.0.2"), b"\x0a\x0910.64.0.2");
        let mut placed = Vec::new();
        h2::pb_string(&mut placed, 1, "mch_4e2d");
        h2::pb_string(&mut placed, 10, "web-1");
        assert_eq!(placed_id(&placed).as_deref(), Some("mch_4e2d"));
    }

    #[test]
    fn ids_are_unique() {
        let i = Ids::new();
        assert_ne!(i.next("w"), i.next("w"));
    }

    #[test]
    fn probe_conn_acks_seq_and_forwards_tagged() {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let a = l.local_addr().unwrap();
        let (tx, rx) = channel();
        let ids: &'static Ids = Box::leak(Box::new(Ids::new()));
        let t = thread::spawn(move || {
            let (c, _) = l.accept().unwrap();
            serve_probe(c, || Some("mch_9".into()), Duration::from_secs(60), "w9", false, ids, &tx).unwrap();
        });
        let mut c = TcpStream::connect(a).unwrap();
        c.write_all(b"{\"src\":\"probe\",\"lineage\":\"L\",\"seq\":5,\"kind\":\"heartbeat\"}\n").unwrap();
        let mut ack = String::new();
        BufReader::new(c.try_clone().unwrap()).read_line(&mut ack).unwrap();
        assert_eq!(ack, "5\n");
        drop(c);
        t.join().unwrap();
        let v: Value = serde_json::from_str(&rx.recv().unwrap()).unwrap();
        assert_eq!((v["machine"].as_str(), v["worker"].as_str()), (Some("mch_9"), Some("w9")));
    }

    /// A copy that gets a removed machine's address and carries on its connection: the silence
    /// of the hand-over makes the host service ask WhoIs again, and lines sent without a pause do not.
    #[test]
    fn whois_asked_again_after_a_silence() {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let a = l.local_addr().unwrap();
        let (tx, rx) = channel();
        let ids: &'static Ids = Box::leak(Box::new(Ids::new()));
        let asked = std::sync::Arc::new(AtomicU64::new(0));
        let n = asked.clone();
        let idle = Duration::from_millis(200);
        let t = thread::spawn(move || {
            let (c, _) = l.accept().unwrap();
            let holders = ["mch_parent", "mch_copy"];
            let who = move || Some(holders[(n.fetch_add(1, Ordering::SeqCst) as usize).min(1)].to_string());
            serve_probe(c, who, idle, "w", false, ids, &tx).unwrap();
        });
        let mut c = TcpStream::connect(a).unwrap();
        let mut acks = BufReader::new(c.try_clone().unwrap());
        let mut send = |c: &mut TcpStream, seqs: &[u64]| {
            let lines: String = seqs.iter().map(|s| format!("{{\"src\":\"probe\",\"seq\":{s}}}\r\n")).collect();
            c.write_all(lines.as_bytes()).unwrap();
            for _ in seqs {
                let mut ack = String::new();
                acks.read_line(&mut ack).unwrap();
            }
        };
        send(&mut c, &[1]);
        thread::sleep(idle * 3); // the parent is removed, the copy starts on its address
        send(&mut c, &[2]);
        send(&mut c, &[3, 4]);
        c.shutdown(std::net::Shutdown::Write).unwrap(); // `acks` still holds a clone of the stream
        t.join().unwrap();
        let tags: Vec<(u64, String)> = rx
            .try_iter()
            .map(|l| serde_json::from_str::<Value>(&l).unwrap())
            .map(|v| (v["seq"].as_u64().unwrap(), v["machine"].as_str().unwrap().to_string()))
            .collect();
        let want: Vec<(u64, String)> =
            [(1, "mch_parent"), (2, "mch_copy"), (3, "mch_copy"), (4, "mch_copy")].iter().map(|(s, m)| (*s, m.to_string())).collect();
        assert_eq!(tags, want);
        assert_eq!(asked.load(Ordering::SeqCst), 2);
    }

    #[test]
    fn forward_buffers_until_recorder_appears() {
        let port = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let (tx, rx) = channel();
        let rec = format!("127.0.0.1:{port}");
        let f = thread::spawn(move || forward(rx, &rec, 100));
        tx.send("a".into()).unwrap();
        tx.send("b".into()).unwrap();
        thread::sleep(Duration::from_millis(300)); // recorder is away
        let l = TcpListener::bind(("127.0.0.1", port)).unwrap();
        let (c, _) = l.accept().unwrap();
        let mut r = BufReader::new(c);
        let mut got = vec![];
        for _ in 0..2 {
            let mut s = String::new();
            r.read_line(&mut s).unwrap();
            got.push(s);
        }
        assert_eq!(got, vec!["a\n", "b\n"]);
        drop(tx);
        f.join().unwrap();
    }

    #[test]
    fn buffer_cap_drops_oldest() {
        let mut q = VecDeque::new();
        let mut d = 0;
        for s in ["1", "2", "3"] {
            push_capped(&mut q, s.into(), 2, &mut d);
        }
        assert_eq!((q.len(), d, q[0].as_str()), (2, 1, "2"));
    }

    #[test]
    fn args_as_the_worker_gives_them() {
        let p = std::env::temp_dir().join(format!("bks-cfg-{}.json", std::process::id()));
        std::fs::write(&p, r#"{"recorder":"10.0.0.9:9000","trust_worker_claim":true}"#).unwrap();
        let a = vec!["--listen=10.64.255.201".to_string(), format!("--config={}", p.display()), "--worker=/run/w.sock".into()];
        let c = parse(&a).unwrap();
        assert_eq!((c.listen.as_str(), c.port, c.trust_worker_claim, c.recorder.as_str()), ("10.64.255.201", 7070, true, "10.0.0.9:9000"));
        assert_eq!(c.worker_sock, "/run/w.sock");
        assert_eq!(c.whois_after_idle, Duration::from_millis(50));
        let _ = std::fs::remove_file(p);
    }
}
