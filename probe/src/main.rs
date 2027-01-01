//! backsight-probe: the in-guest side of Backsight. Records follow docs/history-schema.md (src=probe).
//!
//!   backsight-probe run [--to ADDR:PORT] [--disk PATH] [--state DIR] [--echo HOST:PORT] [--lie NAME]...
//!                       [--pi-ms N] [--clock-ms N] [--draw-ms N] ...
//!   backsight-probe guest-service [--state DIR] <socket>     (init adds the socket path last)
//!   backsight-probe hook <before-capture|after-start-from-point|after-wake> [--state DIR]
//!
//! `run` is the machine's command. Env: BACKSIGHT_LINEAGE (set by the driver), BACKSIGHT_HOSTSVC
//! (the host service's `at` address and port), BACKSIGHT_DISK, BACKSIGHT_ECHO (the echo peer, I6b;
//! no echo client without it).
//!
//! `--disk` / BACKSIGHT_DISK is a device path (/dev/vdc) or the virtax name of a block device
//! (the BlockDevice `name` the machine was given, e.g. `backsight`), which virtax sets as the
//! device's serial: init finds a block the same way (guest/init/src/disks.rs at v0.1.20). The
//! disk log writes raw blocks, so the disk must be the probe's own, never one that is mounted.

mod canary;
#[cfg_attr(not(target_os = "linux"), allow(dead_code))] // the disk thread is Linux-only
mod disklog;
#[cfg_attr(not(target_os = "linux"), allow(dead_code))] // the echo thread is Linux-only
mod echo;
mod guest;
#[allow(dead_code)] // the WhoIs client half is used by hostsvc, which includes this file
mod h2;
mod lie;
mod report;
mod sys;

use lie::{Lie, Lies};
use report::{pending, Outbox, Pending};
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

/// prereg/prereg.yaml `pi`, in ms (tests/test_config.py holds the two equal).
const PI_MS: u64 = 20;

struct Opts {
    to: String,
    disk: Option<String>,
    state: PathBuf,
    lies: Vec<Lie>,
    /// Heartbeat period and clock period: prereg/prereg.yaml `pi` (20 ms).
    pi_ms: u64,
    /// Clock sample period; None = every pi, as I1c assumes (it allows pi + epsilon_t across a suspension).
    clock_ms: Option<u64>,
    /// Entropy drawer period; None = every pi (I5's first draw after a copy starts comes within it).
    draw_ms: Option<u64>,
    timer_ms: u64,
    disk_ms: u64,
    batch_us: u64,
    read_ms: u64,
    fresh_blocks: u64,
    buffer_max: usize,
    size_ms: u64,
    echo: Option<String>,
    echo_port: u64,
}

fn parse_opts(args: &[String]) -> Result<(Opts, Vec<String>), String> {
    let env = |k: &str| std::env::var(k).ok();
    let mut o = Opts {
        to: env("BACKSIGHT_HOSTSVC").unwrap_or_default(),
        disk: env("BACKSIGHT_DISK"),
        state: PathBuf::from("/run/backsight"),
        lies: vec![],
        pi_ms: PI_MS,
        clock_ms: None,
        draw_ms: None,
        timer_ms: 50,
        disk_ms: 50,
        batch_us: 1000,
        read_ms: 1000,
        fresh_blocks: 1024,
        buffer_max: 1_000_000,
        size_ms: 5000,
        echo: env("BACKSIGHT_ECHO").filter(|e| !e.is_empty()),
        echo_port: echo::DEFAULT_PORT as u64,
    };
    let mut rest = vec![];
    let mut it = args.iter();
    while let Some(a) = it.next() {
        let (k, inline) = match a.split_once('=') {
            Some((k, v)) if k.starts_with("--") => (k.to_string(), Some(v.to_string())),
            _ => (a.clone(), None),
        };
        if !k.starts_with("--") {
            rest.push(a.clone());
            continue;
        }
        let v = match inline {
            Some(v) => v,
            None => it.next().cloned().ok_or_else(|| format!("{k} needs a value"))?,
        };
        let num = |v: &str| v.parse::<u64>().map_err(|_| format!("{k}: not a number: {v}"));
        match k.as_str() {
            "--to" => o.to = v,
            "--disk" => o.disk = Some(v),
            "--state" => o.state = PathBuf::from(v),
            "--lie" => {
                for l in v.split(',') {
                    o.lies.push(lie::parse(l)?);
                }
            }
            "--pi-ms" => o.pi_ms = num(&v)?,
            "--clock-ms" => o.clock_ms = Some(num(&v)?),
            "--draw-ms" => o.draw_ms = Some(num(&v)?),
            "--timer-ms" => o.timer_ms = num(&v)?,
            "--disk-ms" => o.disk_ms = num(&v)?,
            "--batch-us" => o.batch_us = num(&v)?,
            "--read-ms" => o.read_ms = num(&v)?,
            "--fresh-blocks" => o.fresh_blocks = num(&v)?,
            "--buffer-max" => o.buffer_max = num(&v)? as usize,
            "--size-ms" => o.size_ms = num(&v)?,
            "--echo" => o.echo = Some(v),
            "--echo-port" => o.echo_port = num(&v)?.min(u16::MAX as u64),
            _ => return Err(format!("unknown flag {k}")),
        }
    }
    Ok((o, rest))
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (cmd, tail) = match args.split_first() {
        Some((c, t)) => (c.as_str(), t.to_vec()),
        None => ("run", vec![]),
    };
    let (o, rest) = match parse_opts(&tail) {
        Ok(x) => x,
        Err(e) => {
            eprintln!("backsight-probe: {e}");
            std::process::exit(2);
        }
    };
    let r = match cmd {
        "run" => run(o),
        "hook" => match rest.first().map(|s| s.as_str()) {
            Some(m) if guest::HOOKS.contains(&m) => guest::do_hook(&o.state, m),
            _ => Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "hook needs a moment")),
        },
        #[cfg(unix)]
        "guest-service" => match rest.last() {
            Some(sock) => guest::serve(sock, &o.state),
            None => Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "guest-service needs the socket path")),
        },
        _ => Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, format!("unknown command {cmd}"))),
    };
    if let Err(e) = r {
        eprintln!("backsight-probe {cmd}: {e}");
        std::process::exit(1);
    }
}

/// What every thread shares.
struct Shared {
    /// This probe process's id (hex ns of its start): seq restarts with it after a reboot.
    boot: String,
    lineage: Mutex<String>,
    /// Bumped once per new copy (a start from a point, a wake): disk readback, size, reconnect.
    epoch: AtomicU64,
    lies: Lies,
    last_hb_seq: Arc<AtomicU64>,
    /// Last measured probe -> host service round trip (write of a line to its ack), ns; 0 = none yet
    /// on this connection.
    rtt_ns: AtomicU64,
    tx: Mutex<Sender<Pending>>,
}

impl Shared {
    fn lineage(&self) -> String {
        self.lineage.lock().unwrap().clone()
    }
    fn emit(&self, kind: &'static str, fields: Value) {
        let p = pending(&self.lineage(), kind, fields);
        let _ = self.tx.lock().unwrap().send(p);
    }
}

fn run(mut o: Opts) -> std::io::Result<()> {
    std::fs::create_dir_all(&o.state)?;
    if let Some(d) = o.disk.take() {
        o.disk = resolve_disk(std::path::Path::new("/sys/block"), &d);
        if o.disk.is_none() {
            eprintln!("backsight-probe: no block device {d}; running without a disk log");
        }
    }
    let lineage = std::fs::read_to_string(o.state.join("lineage"))
        .ok()
        .or_else(|| std::env::var("BACKSIGHT_LINEAGE").ok())
        .unwrap_or_else(|| "L0".into());
    let (tx, rx) = channel();
    let boot = format!("{:x}", std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0));
    let sh = Arc::new(Shared {
        boot,
        lineage: Mutex::new(lineage.trim().to_string()),
        epoch: AtomicU64::new(0),
        lies: Lies::new(o.lies.clone()),
        last_hb_seq: Arc::new(AtomicU64::new(0)),
        rtt_ns: AtomicU64::new(0),
        tx: Mutex::new(tx),
    });
    let o = Arc::new(o);

    spawn("reporter", { let (sh, o) = (sh.clone(), o.clone()); move || reporter(rx, &sh, &o) });
    spawn("ticker", { let (sh, o) = (sh.clone(), o.clone()); move || ticker(&sh, &o) });
    #[cfg(target_os = "linux")]
    spawn("timer", { let (sh, o) = (sh.clone(), o.clone()); move || timer(&sh, &o) });
    #[cfg(target_os = "linux")]
    spawn("drawer", { let (sh, o) = (sh.clone(), o.clone()); move || drawer(&sh, &o) });
    #[cfg(target_os = "linux")]
    if o.disk.is_some() {
        spawn("disk", { let (sh, o) = (sh.clone(), o.clone()); move || disk(&sh, &o) });
    }
    #[cfg(target_os = "linux")]
    if let Some(peer) = o.echo.clone() {
        spawn("echo", { let (sh, port) = (sh.clone(), o.echo_port as u16); move || {
            let nonce = || sys::entropy32().map(|b| u64::from_le_bytes(b[..8].try_into().unwrap())).unwrap_or(0);
            echo::run(&peer, port, &sh.epoch, &sh.lies, nonce, |k, v| sh.emit(k, v))
        } });
    }
    writer(&sh, &o);
    Ok(())
}

/// A path is taken as it is; a name is looked up as a block's serial under `sys_block`. Blocks
/// given at create are there before init runs the command, so there is no waiting.
fn resolve_disk(sys_block: &std::path::Path, disk: &str) -> Option<String> {
    if disk.starts_with('/') {
        return Some(disk.to_string());
    }
    std::fs::read_dir(sys_block).ok()?.flatten().find_map(|e| {
        let serial = std::fs::read_to_string(e.path().join("serial")).unwrap_or_default();
        (serial.trim() == disk).then(|| format!("/dev/{}", e.file_name().to_string_lossy()))
    })
}

fn spawn(name: &str, f: impl FnOnce() + Send + 'static) {
    thread::Builder::new().name(name.into()).spawn(f).expect("spawn");
}

/// Canary writer, full-region reader and hook intake, in one thread so a read never races a write.
fn writer(sh: &Shared, o: &Opts) {
    let mut c = canary::Canary::default();
    let hooks = o.state.join("hooks.jsonl");
    // Hooks written before this process started belong to earlier boots, not to this copy.
    let mut hook_off = std::fs::metadata(&hooks).map(|m| m.len()).unwrap_or(0);
    let mut last_read = Instant::now();
    let mut batch = 0u64;
    loop {
        for _ in 0..canary::REPORT_EVERY {
            if let Some(g) = c.step(&sh.lineage()) {
                sh.emit("canary_g", json!({"g": g}));
            }
        }
        batch += 1;
        if batch % 64 == 0 {
            refresh_lineage(sh, o);
        }
        let len = std::fs::metadata(&hooks).map(|m| m.len()).unwrap_or(0);
        if len > hook_off {
            for h in read_hooks(&hooks, &mut hook_off) {
                on_hook(sh, o, &mut c, &h);
            }
        }
        if last_read.elapsed() >= Duration::from_millis(o.read_ms) {
            lie::torn_region(&sh.lies, &mut c);
            sh.emit("canary_read", read_record(&c, false));
            last_read = Instant::now();
        }
        if o.batch_us > 0 {
            thread::sleep(Duration::from_micros(o.batch_us));
        }
    }
}

fn refresh_lineage(sh: &Shared, o: &Opts) {
    if let Ok(l) = std::fs::read_to_string(o.state.join("lineage")) {
        let l = l.trim();
        if !l.is_empty() && *sh.lineage.lock().unwrap() != l {
            *sh.lineage.lock().unwrap() = l.to_string();
        }
    }
}

fn read_hooks(path: &std::path::Path, off: &mut u64) -> Vec<Value> {
    let mut out = vec![];
    let Ok(mut f) = std::fs::File::open(path) else { return out };
    if f.seek(SeekFrom::Start(*off)).is_err() {
        return out;
    }
    let mut s = String::new();
    let _ = f.read_to_string(&mut s);
    // Only whole lines; a half-written one is read next time.
    let whole = s.rfind('\n').map(|i| i + 1).unwrap_or(0);
    *off += whole as u64;
    for l in s[..whole].lines() {
        if let Ok(v) = serde_json::from_str(l) {
            out.push(v);
        }
    }
    out
}

fn on_hook(sh: &Shared, o: &Opts, c: &mut canary::Canary, h: &Value) {
    sh.lies.arm();
    if sh.lies.take(Lie::FakeExit) {
        std::process::exit(0);
    }
    if sh.lies.take(Lie::DupHeartbeat) {
        let (to, boot, lineage, pi, real) = (o.to.clone(), sh.boot.clone(), sh.lineage(), o.pi_ms, sh.last_hb_seq.clone());
        // The forged stream repeats the real stream's heartbeat seqs (and boot) on a second connection.
        spawn("liar-heartbeat", move || dup_heartbeat(&to, &boot, &lineage, pi, &real));
    }
    let moment = h["moment"].as_str().unwrap_or("");
    if moment == "before-capture" {
        return;
    }
    refresh_lineage(sh, o);
    if let Some(s) = h["sample"].as_str() {
        let mut real = [0u8; 32];
        for (i, b) in real.iter_mut().enumerate() {
            *b = s.get(i * 2..i * 2 + 2).and_then(|x| u8::from_str_radix(x, 16).ok()).unwrap_or(0);
        }
        let sample = lie::entropy(&sh.lies, real);
        sh.emit("entropy", json!({"sample": sys::hex(&sample)}));
    }
    lie::torn_cut(&sh.lies, c);
    lie::foreign_tag(&sh.lies, c);
    // First read of this copy. Writes between the copy's start and this hook are the parent's
    // writer carrying on with the same lineage, so they extend the cut rather than tear it.
    sh.emit("canary_read", read_record(c, true));
    sh.epoch.fetch_add(1, Ordering::SeqCst);
}

fn read_record(c: &canary::Canary, before_first_write: bool) -> Value {
    let pages: Vec<Value> = c
        .read_all()
        .into_iter()
        .enumerate()
        .map(|(i, t)| match t {
            Some((l, g)) => json!([i, l, g]),
            None => json!([i, null, 0]),
        })
        .collect();
    json!({"pages": pages, "before_first_write": before_first_write})
}

/// Heartbeat every pi, clock every clock_ms (every pi by default), size every size_ms and on each
/// new copy. Ticks are kept on absolute deadlines, so the loop's own work does not stretch the
/// period: consecutive clock samples of a running guest are one period apart plus its wake-up
/// jitter, which is what I1c compares against pi + epsilon_t.
fn ticker(sh: &Shared, o: &Opts) {
    let period = Duration::from_millis(o.pi_ms.max(1));
    let clock_every = clock_every(o);
    let mut prev_mono = None;
    let mut tick = 0u64;
    let mut last_size = Instant::now() - Duration::from_secs(3600);
    let mut seen_epoch = u64::MAX;
    let mut fast_from = None;
    let mut next = Instant::now();
    loop {
        sh.emit("heartbeat", lie::heartbeat_fields(&sh.lies));
        if tick % clock_every == 0 {
            let mut s = sys::sample();
            s.real = lie::real(&sh.lies, s.real);
            let mono = lie::clock(&sh.lies, prev_mono, s.mono, &mut fast_from);
            prev_mono = Some(s.mono.max(mono));
            sh.emit("clock", clock_record(mono, &s, sh.rtt_ns.load(Ordering::SeqCst)));
        }
        tick += 1;
        let e = sh.epoch.load(Ordering::SeqCst);
        if e != seen_epoch || last_size.elapsed() >= Duration::from_millis(o.size_ms) {
            seen_epoch = e;
            let disk = disk_bytes(o);
            sh.emit("size", json!({"mem_bytes": sys::mem_bytes(), "disk_bytes": lie::disk_size(&sh.lies, disk)}));
            last_size = Instant::now();
        }
        next = next_deadline(next, period, Instant::now());
        thread::sleep(next.saturating_duration_since(Instant::now()));
    }
}

/// Ticks per clock sample: clock_ms rounded to a whole number of pi, at least 1.
fn clock_every(o: &Opts) -> u64 {
    let pi = o.pi_ms.max(1);
    ((o.clock_ms.unwrap_or(pi) + pi / 2) / pi).max(1)
}

/// The next tick: one period after the last deadline, or one period from now when the loop fell
/// behind by a period or more (a stalled vCPU, or a clock that ran on through a suspension), so
/// missed ticks are not made up in a burst.
fn next_deadline(last: Instant, period: Duration, now: Instant) -> Instant {
    let n = last + period;
    if n + period <= now { now + period } else { n }
}

/// `tsc` is raw cycles (no trusted frequency in the guest); `rtt` is ns and only present once measured.
fn clock_record(mono: i64, s: &sys::Clocks, rtt_ns: u64) -> Value {
    let mut v = json!({"mono": mono, "mono_raw": s.mono_raw, "real": s.real, "tsc": s.tsc});
    if rtt_ns > 0 {
        v["rtt"] = json!(rtt_ns);
    }
    v
}

fn disk_bytes(o: &Opts) -> u64 {
    #[cfg(target_os = "linux")]
    if let Some(p) = &o.disk {
        // BLKGETSIZE64 needs only an open fd; O_DIRECT is not needed for the ioctl.
        return disklog::direct::Direct::open(p).and_then(|d| d.size_bytes()).unwrap_or(0);
    }
    let _ = o;
    0
}

#[cfg(target_os = "linux")]
fn timer(sh: &Shared, o: &Opts) {
    let d = o.timer_ms as i64 * 1_000_000;
    loop {
        match sys::timer_once(d) {
            Ok((t0, t1)) => sh.emit("timer", json!({"t0": t0, "d": d, "t1": lie::timer_t1(&sh.lies, t1)})),
            Err(e) => eprintln!("backsight timer: {e}"),
        }
        thread::sleep(Duration::from_secs(1));
    }
}

/// I5's continuous drawer: 32 bytes of getrandom() at start and then every draw_ms on fixed
/// deadlines, each with the guest's CLOCK_MONOTONIC at the draw. A copy started or woken from a
/// point carries this thread asleep in its memory; it wakes within one period of the copy
/// running again (at once if the guest clock ran on through the suspension), so the copy's first
/// draw comes before its guest service hook and before anything else in the guest reseeds. The
/// hook's own sample (`entropy`) comes after both. Records a copy resends from its parent's queue
/// keep the parent's seq and mono, which is how the checker tells them from the copy's own draws.
#[cfg(target_os = "linux")]
fn drawer(sh: &Shared, o: &Opts) {
    let period = Duration::from_millis(o.draw_ms.unwrap_or(o.pi_ms).max(1));
    let mut next = Instant::now();
    loop {
        match sys::entropy32() {
            Ok(b) => {
                let mono = sys::mono();
                sh.emit("entropy_draw", json!({"sample": sys::hex(&lie::entropy(&sh.lies, b)), "mono": mono}));
            }
            Err(e) => {
                eprintln!("backsight drawer: {e}");
                return;
            }
        }
        next = next_deadline(next, period, Instant::now());
        thread::sleep(next.saturating_duration_since(Instant::now()));
    }
}

#[cfg(target_os = "linux")]
fn disk(sh: &Shared, o: &Opts) {
    use disklog::{Dev, HeaderBlock, Opened};
    let path = o.disk.as_deref().unwrap();
    let mut d = match disklog::direct::Direct::open(path) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("backsight disk {path}: {e}");
            return;
        }
    };
    let mut buf = vec![0u8; disklog::BLOCK];
    let mut s = 0u64; // last flushed seq, kept in this copy's memory
    let mut h: Option<disklog::Header> = None; // the header as this copy last read or wrote it
    let mut seen_epoch = u64::MAX;
    let mut last_blocks = d.blocks().unwrap_or(0);
    loop {
        let e = sh.epoch.load(Ordering::SeqCst);
        if e != seen_epoch {
            seen_epoch = e;
            // This boot's first look at the disk may format it; a new copy (start from a point,
            // wake) only reads the header it must have carried.
            let opened = match &h {
                None => {
                    let id = sys::entropy32().map(|r| sys::hex(&r[..16])).unwrap_or_default();
                    disklog::open(&mut d, &sh.lineage(), &sh.boot, o.fresh_blocks, &id)
                }
                Some(_) => d.read(0, &mut buf).map(|_| match disklog::decode_header(&buf) {
                    HeaderBlock::Ours(x) => Opened::Existing(x),
                    _ => Opened::HeaderLost,
                }),
            };
            let opened = match opened {
                Ok(x) => x,
                Err(e) => {
                    eprintln!("backsight disk open: {e}");
                    return;
                }
            };
            sh.emit("disk_format", disk_format_record(&opened));
            let Some(head) = opened.header().cloned() else {
                // Never format over a log: report what is left and stop writing.
                if let Ok(r) = disklog::readback(&mut d, &sh.lineage(), s, 0, o.fresh_blocks, None) {
                    sh.emit("disk_read", json!({"prefix_end": r.prefix_end, "valid": false, "fresh_nonzero": r.fresh_nonzero, "m_s": s}));
                }
                return;
            };
            h = Some(head);
            if let Ok(true) = lie::drop_flushed(&sh.lies, &mut d, s) {
                eprintln!("backsight liar: dropped flushed records up to {s}");
            }
            if let Ok(true) = lie::dirty_fresh(&sh.lies, &mut d, s, h.as_ref().map_or(0, |x| x.zeroed_to)) {
                eprintln!("backsight liar: foreign record in fresh block {}", s + 2);
            }
            let now = d.blocks().unwrap_or(0);
            let grown = (now > last_blocks).then_some(last_blocks);
            last_blocks = now;
            // I3c: the last flushed seq this copy's memory holds, against what its disk holds.
            let m_s = lie::memory_seq(&sh.lies, s);
            let zeroed_to = h.as_ref().map_or(0, |x| x.zeroed_to);
            match disklog::readback(&mut d, &sh.lineage(), s, zeroed_to, o.fresh_blocks, grown) {
                Ok(r) => {
                    if s == 0 {
                        s = r.prefix_end; // first start on this disk: carry on after what is there
                    }
                    sh.emit("disk_read", json!({"prefix_end": r.prefix_end, "valid": r.valid, "fresh_nonzero": r.fresh_nonzero, "m_s": m_s}));
                }
                Err(e) => eprintln!("backsight disk readback: {e}"),
            }
        }
        if s + 1 >= last_blocks {
            thread::sleep(Duration::from_millis(o.disk_ms));
            last_blocks = d.blocks().unwrap_or(last_blocks);
            continue;
        }
        let head = h.as_mut().expect("set at the first epoch");
        if let Err(e) = disklog::ensure_zeroed(&mut d, head, s + 1, o.fresh_blocks) {
            eprintln!("backsight disk zeroing: {e}");
            thread::sleep(Duration::from_millis(o.disk_ms));
            continue;
        }
        disklog::encode(&sh.lineage(), s + 1, &mut buf);
        let r = d.write(s + 1, &buf).and_then(|_| d.sync());
        match r {
            Ok(()) => {
                s += 1;
                sh.emit("disk_flushed", json!({"s": s}));
            }
            Err(e) => eprintln!("backsight disk write {}: {e}", s + 1),
        }
        thread::sleep(Duration::from_millis(o.disk_ms));
    }
}

/// `disk_format` (docs/history-schema.md): what this copy found on its disk, with the header.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn disk_format_record(o: &disklog::Opened) -> Value {
    let mut v = json!({"result": o.result()});
    if let Some(h) = o.header() {
        v["version"] = json!(h.version);
        v["disk_id"] = json!(h.disk_id);
        v["created_lineage"] = json!(h.lineage);
        v["created_boot"] = json!(h.boot);
        v["zeroed_to"] = json!(h.zeroed_to);
    }
    v
}

fn connect(to: &str) -> Option<TcpStream> {
    let addr = to.to_socket_addrs().ok()?.next()?;
    let c = TcpStream::connect_timeout(&addr, Duration::from_millis(500)).ok()?;
    let _ = c.set_nodelay(true);
    Some(c)
}

/// Owns the outbox: gives each record its seq, sends, resends after a reconnect.
fn reporter(rx: Receiver<Pending>, sh: &Shared, o: &Opts) {
    let mut out = Outbox::new(o.buffer_max, &sh.boot);
    let mut conn: Option<(TcpStream, Arc<AtomicU64>, Arc<AtomicU64>)> = None; // stream, acked, alive
    let base = Instant::now();
    let ack_at = Arc::new(AtomicU64::new(0)); // ns since base of the latest ack
    let mut timing: Option<(u64, u64)> = None; // (seq, ns since base it was written at)
    let mut seen_epoch = 0;
    let mut next_try = Instant::now();
    let mut warned_drop = 0;
    loop {
        match rx.recv_timeout(Duration::from_millis(5)) {
            Ok(p) => {
                let hb = p.kind == "heartbeat";
                let s = out.push(p);
                if hb {
                    sh.last_hb_seq.store(s, Ordering::SeqCst);
                }
                while let Ok(p) = rx.try_recv() {
                    let hb = p.kind == "heartbeat";
                    let s = out.push(p);
                    if hb {
                        sh.last_hb_seq.store(s, Ordering::SeqCst);
                    }
                }
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => return,
        }
        if out.dropped > warned_drop {
            eprintln!("backsight reporter: {} records dropped at the buffer cap", out.dropped);
            warned_drop = out.dropped;
        }
        let e = sh.epoch.load(Ordering::SeqCst);
        if e != seen_epoch {
            // A new copy: its TCP state is the parent's, and its host service may differ.
            seen_epoch = e;
            conn = None;
            out.reconnect();
        }
        if let Some((_, acked, alive)) = &conn {
            let a = acked.load(Ordering::SeqCst);
            out.ack(a);
            if let Some((s, t)) = timing {
                if a >= s {
                    // ack_at is stored before acked, so it is this ack's time or a later one's
                    sh.rtt_ns.store(ack_at.load(Ordering::SeqCst).saturating_sub(t).max(1), Ordering::SeqCst);
                    timing = None;
                }
            }
            if alive.load(Ordering::SeqCst) == 0 {
                conn = None;
                out.reconnect();
            }
        }
        if conn.is_none() {
            timing = None;
            sh.rtt_ns.store(0, Ordering::SeqCst); // a new link (a move, a new copy) is measured afresh
        }
        if conn.is_none() && Instant::now() >= next_try && !o.to.is_empty() {
            match connect(&o.to) {
                Some(c) => {
                    let acked = Arc::new(AtomicU64::new(0));
                    let alive = Arc::new(AtomicU64::new(1));
                    if let Ok(r) = c.try_clone() {
                        let (a, l, at) = (acked.clone(), alive.clone(), ack_at.clone());
                        spawn("acks", move || read_acks(r, &a, &l, &at, base));
                    }
                    conn = Some((c, acked, alive));
                }
                None => next_try = Instant::now() + Duration::from_millis(200),
            }
        }
        if let Some((c, _, _)) = &mut conn {
            let lines = out.take_unsent();
            if !lines.is_empty() {
                if c.write_all(lines.as_bytes()).is_err() {
                    conn = None;
                    out.reconnect();
                } else if timing.is_none() {
                    timing = Some((out.last_seq(), base.elapsed().as_nanos() as u64));
                }
            }
        }
    }
}

fn read_acks(r: TcpStream, acked: &AtomicU64, alive: &AtomicU64, ack_at: &AtomicU64, base: Instant) {
    for l in BufReader::new(r).lines() {
        match l.ok().and_then(|l| l.trim().parse::<u64>().ok()) {
            Some(s) => {
                ack_at.store(base.elapsed().as_nanos() as u64, Ordering::SeqCst);
                acked.fetch_max(s, Ordering::SeqCst);
            }
            None => break,
        }
    }
    alive.store(0, Ordering::SeqCst);
}

fn dup_heartbeat(to: &str, boot: &str, lineage: &str, pi_ms: u64, real: &AtomicU64) {
    loop {
        if let Some(mut c) = connect(to) {
            if let Ok(r) = c.try_clone() {
                spawn("liar-acks", move || for _ in BufReader::new(r).lines() {});
            }
            loop {
                let line = lie::forged_heartbeat(boot, lineage, real.load(Ordering::SeqCst));
                if c.write_all(line.as_bytes()).is_err() {
                    break;
                }
                thread::sleep(Duration::from_millis(pi_ms));
            }
        }
        thread::sleep(Duration::from_millis(200));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opts_parse_lies_and_numbers() {
        let a: Vec<String> = ["--lie", "clock-back,fake-size", "--pi-ms=7", "sock"].iter().map(|s| s.to_string()).collect();
        let (o, rest) = parse_opts(&a).unwrap();
        assert_eq!(o.lies, vec![Lie::ClockBack, Lie::FakeSize]);
        assert_eq!(o.pi_ms, 7);
        assert_eq!(rest, vec!["sock".to_string()]);
        assert!(parse_opts(&["--lie".into(), "bogus".into()]).is_err());
    }

    #[test]
    fn clock_every_pi_by_default() {
        let (o, _) = parse_opts(&[]).unwrap();
        assert_eq!((o.pi_ms, o.clock_ms, clock_every(&o)), (20, None, 1));
        let (o, _) = parse_opts(&["--clock-ms".into(), "100".into()]).unwrap();
        assert_eq!(clock_every(&o), 5);
        let (o, _) = parse_opts(&["--clock-ms=20".into(), "--pi-ms=10".into()]).unwrap();
        assert_eq!(clock_every(&o), 2);
        let (o, _) = parse_opts(&["--draw-ms=5".into()]).unwrap();
        assert_eq!(o.draw_ms, Some(5));
    }

    #[test]
    fn deadlines_keep_the_period_and_never_burst() {
        let p = Duration::from_millis(20);
        let t0 = Instant::now();
        // the loop's own work (3 ms here) does not move the next deadline
        assert_eq!(next_deadline(t0, p, t0 + Duration::from_millis(3)), t0 + p);
        // late by less than a period: keep the grid
        assert_eq!(next_deadline(t0, p, t0 + Duration::from_millis(30)), t0 + p);
        // behind by a period or more: one period from now
        let now = t0 + Duration::from_millis(500);
        assert_eq!(next_deadline(t0, p, now), now + p);
    }

    #[test]
    fn hooks_file_reads_whole_lines_only() {
        let d = std::env::temp_dir().join(format!("bks-hooks-{}", std::process::id()));
        std::fs::create_dir_all(&d).unwrap();
        let p = d.join("hooks.jsonl");
        std::fs::write(&p, "{\"moment\":\"after-wake\"}\n{\"moment\":\"af").unwrap();
        let mut off = 0;
        let v = read_hooks(&p, &mut off);
        assert_eq!(v.len(), 1);
        assert_eq!(off, 24);
        let _ = std::fs::remove_dir_all(d);
    }

    #[test]
    fn clock_record_rtt_only_when_measured() {
        let s = sys::Clocks { mono: 5, mono_raw: 4, real: 3, tsc: 2 };
        assert!(clock_record(5, &s, 0).get("rtt").is_none());
        let v = clock_record(5, &s, 1_500_000);
        assert_eq!((v["rtt"].as_u64(), v["tsc"].as_i64(), v["real"].as_i64()), (Some(1_500_000), Some(2), Some(3)));
    }

    #[test]
    fn disk_format_record_shape() {
        let h = disklog::Header { version: 1, disk_id: "ab".into(), lineage: "L1".into(), boot: "b".into(), zeroed_to: 9 };
        let v = disk_format_record(&disklog::Opened::Fresh(h));
        assert_eq!((v["result"].as_str(), v["disk_id"].as_str(), v["zeroed_to"].as_u64()), (Some("fresh"), Some("ab"), Some(9)));
        assert_eq!(v["created_lineage"], "L1");
        assert_eq!(disk_format_record(&disklog::Opened::HeaderLost), json!({"result": "header_lost"}));
    }

    #[test]
    fn disk_by_path_or_serial() {
        let d = std::env::temp_dir().join(format!("bks-sysblock-{}", std::process::id()));
        for (dev, serial) in [("vda", "boot\n"), ("vdb", "data\n"), ("vdc", "backsight\n")] {
            std::fs::create_dir_all(d.join(dev)).unwrap();
            std::fs::write(d.join(dev).join("serial"), serial).unwrap();
        }
        assert_eq!(resolve_disk(&d, "backsight").as_deref(), Some("/dev/vdc"));
        assert_eq!(resolve_disk(&d, "/dev/vdz").as_deref(), Some("/dev/vdz"));
        assert_eq!(resolve_disk(&d, "nope"), None);
        let _ = std::fs::remove_dir_all(d);
    }

    #[test]
    fn read_record_shape() {
        let mut c = canary::Canary::default();
        c.step("L");
        let v = read_record(&c, true);
        assert_eq!(v["pages"].as_array().unwrap().len(), canary::M);
        assert_eq!(v["pages"][1], json!([1, "L", 1]));
        assert_eq!(v["pages"][0], json!([0, null, 0]));
        assert_eq!(v["before_first_write"], true);
    }
}
