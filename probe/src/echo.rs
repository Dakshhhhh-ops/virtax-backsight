//! Echo client for I6b (row #2979): does a datagram this copy receives answer a request this copy
//! made?
//!
//! The probe sends a UDP request carrying a token to an echo peer outside the cluster
//! (BACKSIGHT_ECHO = host:port, driver/echo_peer.py) from a fixed local port, announces each new
//! token once as an `echo_req` record, and reports every datagram it receives on that port as an
//! `echo` record with the token it carries. The host service tags both records with the machine
//! virtax says sent them (WhoIs on the peer address), so the checker can match a reply to the
//! copy that issued its token without trusting the probe's idea of who it is.
//!
//! A token is `<nonce>-<local address>`: the nonce is fresh per process and per new copy (the
//! epoch bumps at after-start-from-point and after-wake), and the address is the one this copy
//! sends from now. A fork or start-from-point child that sends before its hook still has its
//! parent's nonce but its own address, so its token is its own. The peer keeps answering a flow
//! for a while after the last request, as a peer with an open flow does, which is what reaches a
//! machine given a removed machine's address when the host keeps the old flow (#2979).

use crate::lie::{Lie, Lies};
use serde_json::{json, Value};
use std::net::{IpAddr, SocketAddr, ToSocketAddrs, UdpSocket};
use std::sync::atomic::{AtomicU64, Ordering};
use std::thread;
use std::time::{Duration, Instant};

/// Local port requests are sent from and replies are received on. Fixed, so a new machine given
/// an old machine's address listens where the old flow's replies still go.
pub const DEFAULT_PORT: u16 = 7075;
pub const MAX_TOKEN: usize = 96;
const SEND_EVERY: Duration = Duration::from_secs(1);

pub fn token(nonce: u64, ip: IpAddr) -> String {
    format!("{nonce:016x}-{ip}")
}

/// The token a reply carries, if it looks like one: 1..=MAX_TOKEN bytes of hex digits, '-', '.'
/// and ':' (what `token` makes from an IPv4 or IPv6 address). Anything else is not reported.
pub fn parse_reply(b: &[u8]) -> Option<&str> {
    let ok = |c: &u8| c.is_ascii_hexdigit() || b"-.:".contains(c);
    if b.is_empty() || b.len() > MAX_TOKEN || !b.iter().all(ok) {
        return None;
    }
    std::str::from_utf8(b).ok()
}

/// The address this copy sends to `peer` from (a connected UDP socket sends nothing).
fn local_ip(peer: SocketAddr) -> Option<IpAddr> {
    let s = UdpSocket::bind(if peer.is_ipv4() { "0.0.0.0:0" } else { "[::]:0" }).ok()?;
    s.connect(peer).ok()?;
    s.local_addr().ok().map(|a| a.ip())
}

/// Runs forever. `nonce` gives a fresh random u64; `emit` queues a record for the reporter.
pub fn run(peer: &str, port: u16, epoch: &AtomicU64, lies: &Lies, nonce: impl Fn() -> u64, emit: impl Fn(&'static str, Value)) {
    let peer = loop {
        match peer.to_socket_addrs().ok().and_then(|mut a| a.next()) {
            Some(p) => break p,
            None => {
                eprintln!("backsight echo: cannot resolve peer {peer}");
                thread::sleep(Duration::from_secs(1));
            }
        }
    };
    let bind_at: SocketAddr = if peer.is_ipv4() { ([0, 0, 0, 0], port).into() } else { (std::net::Ipv6Addr::UNSPECIFIED, port).into() };
    let sock = loop {
        match UdpSocket::bind(bind_at) {
            Ok(s) => break s,
            Err(e) => {
                eprintln!("backsight echo: bind {bind_at}: {e}");
                thread::sleep(Duration::from_secs(1));
            }
        }
    };
    if let Err(e) = sock.set_read_timeout(Some(Duration::from_millis(100))) {
        eprintln!("backsight echo: {e}");
        return;
    }
    let mut seen_epoch = u64::MAX;
    let mut n = 0u64;
    let mut issued: Option<String> = None; // last token announced in an echo_req
    let mut before_copy: Option<String> = None; // the token issued before this copy began
    let mut next_send = Instant::now();
    let mut buf = [0u8; 512];
    loop {
        let e = epoch.load(Ordering::SeqCst);
        if e != seen_epoch {
            seen_epoch = e;
            n = nonce();
            before_copy = issued.clone();
        }
        if let Some(t) = &before_copy {
            if lies.take(Lie::EchoStale) {
                // I6b: claim a reply to the request the copy before this one made.
                emit("echo", json!({"token": t}));
            }
        }
        if Instant::now() >= next_send {
            next_send = Instant::now() + SEND_EVERY;
            if let Some(ip) = local_ip(peer) {
                let t = token(n, ip);
                if issued.as_deref() != Some(t.as_str()) {
                    emit("echo_req", json!({"token": t}));
                    issued = Some(t.clone());
                }
                // A machine without egress cannot reach the peer; it still listens.
                let _ = sock.send_to(t.as_bytes(), peer);
            }
        }
        // Replies are taken from any source: a datagram carrying another copy's token is the
        // finding whoever relayed it.
        if let Ok((k, _from)) = sock.recv_from(&mut buf) {
            if let Some(t) = parse_reply(&buf[..k]) {
                emit("echo", json!({"token": t}));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    #[test]
    fn token_shape_and_reply_filter() {
        let t = token(0xab, "10.64.0.7".parse().unwrap());
        assert_eq!(t, "00000000000000ab-10.64.0.7");
        assert_eq!(parse_reply(t.as_bytes()), Some(t.as_str()));
        assert!(parse_reply(token(1, "fd00::1".parse().unwrap()).as_bytes()).is_some());
        assert_eq!(parse_reply(b""), None);
        assert_eq!(parse_reply(b"hello world"), None);
        assert_eq!(parse_reply(&[b'a'; MAX_TOKEN + 1]), None);
    }

    /// Against a loopback peer that echoes: one echo_req per token, a new token per copy, every
    /// reply reported with the token it carries, and the stale lie claiming the previous copy's.
    #[test]
    fn requests_replies_and_the_stale_lie() {
        let peer = UdpSocket::bind("127.0.0.1:0").unwrap();
        let peer_at = peer.local_addr().unwrap().to_string();
        thread::spawn(move || {
            let mut b = [0u8; 512];
            while let Ok((k, from)) = peer.recv_from(&mut b) {
                let _ = peer.send_to(&b[..k], from);
            }
        });
        let port = UdpSocket::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
        let recs: Arc<Mutex<Vec<(&'static str, String)>>> = Arc::default();
        let epoch = Arc::new(AtomicU64::new(0));
        let lies = Arc::new(Lies::new(vec![Lie::EchoStale]));
        let (r, e, l) = (recs.clone(), epoch.clone(), lies.clone());
        let ctr = AtomicU64::new(1);
        thread::spawn(move || {
            run(&peer_at, port, &e, &l, || ctr.fetch_add(1, Ordering::SeqCst), |k, v| {
                r.lock().unwrap().push((k, v["token"].as_str().unwrap().to_string()))
            })
        });
        let wait_for = |k: &str, t: &str| {
            let end = Instant::now() + Duration::from_secs(5);
            while Instant::now() < end {
                if recs.lock().unwrap().iter().any(|x| x.0 == k && x.1 == t) {
                    return true;
                }
                thread::sleep(Duration::from_millis(20));
            }
            false
        };
        let t1 = token(1, "127.0.0.1".parse().unwrap());
        assert!(wait_for("echo_req", &t1) && wait_for("echo", &t1));
        let before = recs.lock().unwrap().len();
        lies.arm();
        epoch.fetch_add(1, Ordering::SeqCst); // a new copy; the next request is ~1 s away
        let t2 = token(2, "127.0.0.1".parse().unwrap());
        assert!(wait_for("echo_req", &t2) && wait_for("echo", &t2));
        let got = recs.lock().unwrap().clone();
        assert_eq!(got.iter().filter(|x| x.0 == "echo_req").count(), 2, "{got:?}");
        // after the new copy began, t1 shows up exactly once: the lie, not a reply
        assert_eq!(got[before..].iter().filter(|x| x.0 == "echo" && x.1 == t1).count(), 1, "{got:?}");
    }
}
