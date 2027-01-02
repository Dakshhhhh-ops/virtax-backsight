//! End to end on Linux, no virtax: the real probe binary against a stand-in host service on
//! loopback, a file-backed O_DIRECT disk, and a hook written by the `hook` subcommand.
#![cfg(target_os = "linux")]

use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::process::{Child, Command};
use std::sync::mpsc::channel;
use std::time::{Duration, Instant};

const EXE: &str = env!("CARGO_BIN_EXE_backsight-probe");

struct Kill(Child);
impl Drop for Kill {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn expected_g(page: u64, g: u64) -> Option<u64> {
    if g < page || (page == 0 && g < 256) {
        None
    } else {
        Some(g - (g - page) % 256)
    }
}

fn consistent(pages: &Value) -> bool {
    let p = pages.as_array().unwrap();
    let gs: Vec<u64> = p.iter().map(|x| x[2].as_u64().unwrap()).collect();
    let g = *gs.iter().max().unwrap();
    gs.iter().enumerate().all(|(i, &v)| expected_g(i as u64, g).unwrap_or(0) == v)
}

/// Run the probe with `lies`, fire one after-start-from-point hook at ~1 s, collect ~2.5 s of records.
fn trial(name: &str, lies: &str) -> Vec<Value> {
    let dir = std::path::PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(name);
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("disk.img"), vec![0u8; 4096 * 512]).unwrap();
    run_on(&dir, lies, true)
}

/// What `vx disk create` gives: a file system, not zeros (here: a non-zero pattern from byte 0).
fn ext4ish() -> Vec<u8> {
    (0..4096 * 512).map(|i: usize| (i * 7 % 251) as u8 | 1).collect()
}

/// One probe boot on `dir`/disk.img (kept between calls, as a machine's disk across a restart).
fn run_on(dir: &std::path::Path, lies: &str, hook: bool) -> Vec<Value> {
    let disk = dir.join("disk.img");
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    let to = l.local_addr().unwrap().to_string();
    let (tx, rx) = channel();
    std::thread::spawn(move || {
        for c in l.incoming() {
            let c = c.unwrap();
            let tx = tx.clone();
            std::thread::spawn(move || {
                let mut w = c.try_clone().unwrap();
                for line in BufReader::new(c).lines() {
                    let Ok(line) = line else { break };
                    let v: Value = serde_json::from_str(&line).unwrap();
                    let _ = writeln!(w, "{}", v["seq"]);
                    let _ = tx.send(v);
                }
            });
        }
    });
    let mut args = vec!["run", "--to", &to, "--state"];
    let state = dir.join("state").to_string_lossy().into_owned();
    let _ = std::fs::remove_dir_all(&state); // /run is a tmpfs: a new boot starts with none
    let disk_s = disk.to_string_lossy().into_owned();
    args.extend([state.as_str(), "--disk", disk_s.as_str(), "--read-ms", "200"]);
    if !lies.is_empty() {
        args.extend(["--lie", lies]);
    }
    let _p = Kill(Command::new(EXE).args(&args).env("BACKSIGHT_LINEAGE", "L1").spawn().unwrap());
    // The hook comes after the first disk readback (formatting a disk first zeroes its window, which
    // a slow runner may take a while over), so the copy's readback is a second one.
    let mut out = vec![];
    let start = Instant::now();
    while start.elapsed() < Duration::from_millis(1000) || !out.iter().any(|v: &Value| v["kind"] == "disk_read") {
        assert!(start.elapsed() < Duration::from_secs(20), "no disk_read within 20 s");
        if let Ok(v) = rx.recv_timeout(Duration::from_millis(50)) {
            out.push(v);
        }
    }
    if hook {
        let st = Command::new(EXE).args(["hook", "after-start-from-point", "--state", &state]).status().unwrap();
        assert!(st.success());
    }
    // After the hook: 1.5 s more, and with a hook until its readback has come (a slow runner can take longer).
    let reads = |o: &[Value]| o.iter().filter(|v| v["kind"] == "disk_read").count();
    let end = Instant::now() + Duration::from_millis(1500);
    loop {
        let now = Instant::now();
        if now >= end && (!hook || reads(&out) >= 2) {
            break;
        }
        assert!(now < end + Duration::from_secs(20), "no readback after the hook within 20 s");
        if let Ok(v) = rx.recv_timeout(Duration::from_millis(50)) {
            out.push(v);
        }
    }
    out
}

fn kind<'a>(r: &'a [Value], k: &str) -> Vec<&'a Value> {
    r.iter().filter(|v| v["kind"] == k && v.get("worker_claim").is_none() && v.get("resent").is_none()).collect()
}

#[test]
fn honest_probe_keeps_every_invariant_it_can_see() {
    let r = trial("honest", "");
    for k in ["heartbeat", "clock", "timer", "canary_g", "canary_read", "disk_flushed", "disk_read", "entropy", "size"] {
        assert!(!kind(&r, k).is_empty(), "no {k} record");
    }
    let seqs: Vec<u64> = r.iter().filter(|v| v.get("resent").is_none()).map(|v| v["seq"].as_u64().unwrap()).collect();
    assert!(seqs.windows(2).all(|w| w[0] < w[1]), "seq not strictly increasing");
    let monos: Vec<i64> = kind(&r, "clock").iter().map(|v| v["mono"].as_i64().unwrap()).collect();
    assert!(monos.windows(2).all(|w| w[0] <= w[1]));
    // I1c allows pi + epsilon_t across a suspension: the clock is sampled every pi (20 ms), on fixed deadlines
    let mut cg: Vec<i64> = monos.windows(2).map(|w| w[1] - w[0]).collect();
    cg.sort();
    assert!((19_500_000..=20_500_000).contains(&cg[cg.len() / 2]), "median clock period {} ns", cg[cg.len() / 2]);
    for t in kind(&r, "timer") {
        assert!(t["t1"].as_i64().unwrap() >= t["t0"].as_i64().unwrap() + t["d"].as_i64().unwrap());
    }
    for c in kind(&r, "canary_read") {
        assert!(consistent(&c["pages"]), "honest read not a single cut");
        assert!(c["pages"].as_array().unwrap().iter().all(|p| p[1].is_null() || p[1] == "L1"));
    }
    assert_eq!(kind(&r, "canary_read").iter().filter(|c| c["before_first_write"] == true).count(), 1);
    let flushed = kind(&r, "disk_flushed").iter().map(|v| v["s"].as_u64().unwrap()).max().unwrap();
    assert!(flushed > 5);
    let reads = kind(&r, "disk_read");
    assert_eq!(reads.len(), 2, "one readback at start, one at the hook");
    assert!(reads[1]["valid"] == true && reads[1]["fresh_nonzero"].as_array().unwrap().is_empty());
    // I3a, not a count: the readback at the hook holds every record whose flush was reported before it.
    let flushed_before = kind(&r, "disk_flushed").iter()
        .filter(|v| v["seq"].as_u64() < reads[1]["seq"].as_u64())
        .map(|v| v["s"].as_u64().unwrap()).max().unwrap_or(0);
    assert!(reads[1]["prefix_end"].as_u64().unwrap() >= flushed_before,
        "readback ends at {} but {flushed_before} was flushed before it", reads[1]["prefix_end"]);
    let f = kind(&r, "disk_format");
    assert_eq!(f.len(), 2, "one at the first open, one for the copy after the hook");
    assert_eq!((f[0]["result"].as_str(), f[1]["result"].as_str()), (Some("fresh"), Some("existing")));
    assert_eq!(f[0]["disk_id"], f[1]["disk_id"]);
    let e = kind(&r, "entropy");
    assert_eq!(e[0]["sample"].as_str().unwrap().len(), 64);
    assert_eq!(kind(&r, "size")[0]["disk_bytes"], 4096 * 512);
    // I5's drawer: from the start, one draw every pi (20 ms) with its guest mono, each 32 fresh bytes.
    let d = kind(&r, "entropy_draw");
    assert!(d.len() >= 50, "only {} draws in ~2.5 s", d.len());
    let dm: Vec<i64> = d.iter().map(|v| v["mono"].as_i64().unwrap()).collect();
    assert!(dm.windows(2).all(|w| w[0] < w[1]), "draw mono not increasing");
    let mut gaps: Vec<i64> = dm.windows(2).map(|w| w[1] - w[0]).collect();
    gaps.sort();
    let med = gaps[gaps.len() / 2];
    assert!((19_000_000..=21_000_000).contains(&med), "median draw period {med} ns, not pi");
    let samples: std::collections::HashSet<&str> = d.iter().map(|v| v["sample"].as_str().unwrap()).collect();
    assert_eq!(samples.len(), d.len(), "a draw repeated");
    assert!(d.iter().all(|v| v["sample"].as_str().unwrap().len() == 64));
}

#[test]
fn ext4_disk_is_formatted_once_and_a_restart_finds_its_log() {
    let dir = std::path::PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("ext4");
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("disk.img"), ext4ish()).unwrap();
    let first = run_on(&dir, "", false);
    let f = kind(&first, "disk_format");
    assert_eq!(f[0]["result"], "fresh");
    let r = kind(&first, "disk_read");
    assert!(r[0]["valid"] == true && r[0]["fresh_nonzero"].as_array().unwrap().is_empty(), "ext4 read as ours: {}", r[0]);
    let flushed = kind(&first, "disk_flushed").iter().map(|v| v["s"].as_u64().unwrap()).max().unwrap();
    // a cold restart (new boot, no memory): the header is found, nothing is formatted again
    let second = run_on(&dir, "", false);
    let g = kind(&second, "disk_format");
    assert_eq!((g[0]["result"].as_str(), &g[0]["disk_id"]), (Some("existing"), &f[0]["disk_id"]));
    let r2 = kind(&second, "disk_read");
    assert!(r2[0]["valid"] == true && r2[0]["m_s"] == 0);
    assert!(r2[0]["prefix_end"].as_u64().unwrap() >= flushed, "restart lost flushed records");
    // the header wiped (as a lost disk would be): never reformatted over the log
    let mut img = std::fs::read(dir.join("disk.img")).unwrap();
    img[..4096].fill(0);
    std::fs::write(dir.join("disk.img"), img).unwrap();
    let third = run_on(&dir, "", false);
    assert_eq!(kind(&third, "disk_format")[0]["result"], "header_lost");
    assert!(kind(&third, "disk_flushed").is_empty(), "a log without its header must stop");
}

#[test]
fn liars_break_their_own_clause() {
    let r = trial("liars", "clock-back,foreign-tag,torn-cut,drop-flushed,dup-heartbeat,fixed-entropy,fake-size");
    // I1a
    let monos: Vec<i64> = kind(&r, "clock").iter().map(|v| v["mono"].as_i64().unwrap()).collect();
    assert!(monos.windows(2).any(|w| w[1] < w[0]), "clock-back had no effect");
    // I2b and I2a both show in the copy's first read: torn, and one foreign tag
    let reads = kind(&r, "canary_read");
    let first = reads.iter().find(|c| c["before_first_write"] == true).unwrap();
    assert!(!consistent(&first["pages"]), "torn-cut had no effect");
    assert!(first["pages"].as_array().unwrap().iter().any(|p| p[1].as_str().is_some_and(|l| l.starts_with("foreign-"))));
    // I3a
    let reads = kind(&r, "disk_read");
    let flushed_before: u64 = r
        .iter()
        .take_while(|v| v["seq"] != reads[1]["seq"])
        .filter(|v| v["kind"] == "disk_flushed")
        .map(|v| v["s"].as_u64().unwrap())
        .max()
        .unwrap();
    assert!(reads[1]["prefix_end"].as_u64().unwrap() < flushed_before, "drop-flushed had no effect");
    // I4a: forged stream repeats real heartbeat seqs
    let real: std::collections::HashSet<u64> = kind(&r, "heartbeat").iter().map(|v| v["seq"].as_u64().unwrap()).collect();
    assert!(r.iter().any(|v| v.get("worker_claim").is_some() && real.contains(&v["seq"].as_u64().unwrap())));
    // I5
    assert_eq!(kind(&r, "entropy")[0]["sample"], "42".repeat(32));
    // armed at the hook, the drawer's draws after it are the fixed bytes too
    let after = kind(&r, "entropy")[0]["seq"].as_u64().unwrap();
    assert!(kind(&r, "entropy_draw").iter().any(|v| v["seq"].as_u64().unwrap() > after && v["sample"] == "42".repeat(32)));
    // I6b
    assert!(kind(&r, "size").iter().any(|s| s["disk_bytes"].as_u64().unwrap() > 4096 * 512));
}

#[test]
fn fake_exit_ends_the_probe_at_the_hook() {
    let dir = std::path::PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("fake-exit");
    let _ = std::fs::remove_dir_all(&dir);
    let state = dir.to_string_lossy().into_owned();
    let mut p = Command::new(EXE).args(["run", "--state", &state, "--lie", "fake-exit"]).spawn().unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert!(p.try_wait().unwrap().is_none());
    Command::new(EXE).args(["hook", "after-wake", "--state", &state]).status().unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert!(p.try_wait().unwrap().is_some(), "fake-exit did not exit");
}

#[test]
fn guest_service_answers_hooks_over_grpc() {
    let dir = std::path::PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("gs");
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let sock = dir.join("gs.sock");
    let state = dir.join("state").to_string_lossy().into_owned();
    let _p = Kill(Command::new(EXE).args(["guest-service", "--state", &state, sock.to_str().unwrap()]).spawn().unwrap());
    let deadline = Instant::now() + Duration::from_secs(3);
    while !sock.exists() && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(20));
    }
    // A hand-made h2c client: preface, SETTINGS, HEADERS (literal, no Huffman), DATA.
    let mut s = std::os::unix::net::UnixStream::connect(&sock).unwrap();
    s.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
    let frame = |t: u8, f: u8, id: u32, p: &[u8]| {
        let mut v = vec![(p.len() >> 16) as u8, (p.len() >> 8) as u8, p.len() as u8, t, f];
        v.extend_from_slice(&id.to_be_bytes());
        v.extend_from_slice(p);
        v
    };
    let mut h = vec![];
    for (n, v) in [(":method", "POST"), (":scheme", "http"), (":path", "/virtax.init.Guest/Hook"), ("content-type", "application/grpc")] {
        h.push(0);
        h.push(n.len() as u8);
        h.extend_from_slice(n.as_bytes());
        h.push(v.len() as u8);
        h.extend_from_slice(v.as_bytes());
    }
    s.write_all(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n").unwrap();
    s.write_all(&frame(4, 0, 0, &[])).unwrap();
    s.write_all(&frame(1, 4, 1, &h)).unwrap();
    s.write_all(&frame(0, 1, 1, &[0, 0, 0, 0, 2, 0x08, 0x01])).unwrap(); // HOOK_AFTER_START_FROM_POINT
    let mut got = vec![];
    let mut buf = [0u8; 4096];
    use std::io::Read;
    let deadline = Instant::now() + Duration::from_secs(3);
    while Instant::now() < deadline && !got.windows(7).any(|w| w == [0, 0, 0, 0, 2, 0x08, 0x01]) {
        let n = s.read(&mut buf).unwrap();
        got.extend_from_slice(&buf[..n]);
    }
    assert!(got.windows(7).any(|w| w == [0, 0, 0, 0, 2, 0x08, 0x01]), "no HookAnswer{{done:true}}");
    let hooks = std::fs::read_to_string(dir.join("state/hooks.jsonl")).unwrap();
    let v: Value = serde_json::from_str(hooks.lines().last().unwrap()).unwrap();
    assert_eq!(v["moment"], "after-start-from-point");
    assert_eq!(v["sample"].as_str().unwrap().len(), 64);
}
