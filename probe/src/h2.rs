//! Just enough HTTP/2 (prior knowledge, h2c) and protobuf to make unary gRPC calls.
//!
//! Virtax talks gRPC on two unix sockets we need:
//! - a guest service serves `virtax.init.Guest` (Configure, Hook) on the socket init passes as
//!   its last argument (https://docs.virtax.dev/setup/services.md#write-a-guest-service);
//! - a host service calls `virtax.cluster.Hosted/WhoIs` on the socket named by `--worker=`
//!   (https://docs.virtax.dev/setup/services.md#what-a-worker-gives-a-host-service).
//!
//! We never decode HPACK: the client finds its answer in DATA frames, and the server picks the
//! operation from the request body (see guest.rs). We only *encode* headers, as literals without
//! indexing and without Huffman, which needs no table state (RFC 7541 section 6.2.2).
//! This file is shared with hostsvc through `#[path]`.

use std::collections::HashMap;
use std::io::{self, Read, Write};

pub const PREFACE: &[u8] = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n";
const DATA: u8 = 0;
const HEADERS: u8 = 1;
const RST_STREAM: u8 = 3;
const SETTINGS: u8 = 4;
const PING: u8 = 6;
const GOAWAY: u8 = 7;
const WINDOW_UPDATE: u8 = 8;
const END_STREAM: u8 = 0x1;
const ACK: u8 = 0x1;
const END_HEADERS: u8 = 0x4;
const PADDED: u8 = 0x8;
const PRIORITY: u8 = 0x20;

pub struct Frame {
    pub kind: u8,
    pub flags: u8,
    pub stream: u32,
    pub payload: Vec<u8>,
}

pub fn write_frame<W: Write>(w: &mut W, kind: u8, flags: u8, stream: u32, payload: &[u8]) -> io::Result<()> {
    let n = payload.len();
    let mut head = [0u8; 9];
    head[0] = (n >> 16) as u8;
    head[1] = (n >> 8) as u8;
    head[2] = n as u8;
    head[3] = kind;
    head[4] = flags;
    head[5..9].copy_from_slice(&(stream & 0x7fff_ffff).to_be_bytes());
    w.write_all(&head)?;
    w.write_all(payload)
}

pub fn read_frame<R: Read>(r: &mut R) -> io::Result<Frame> {
    let mut head = [0u8; 9];
    r.read_exact(&mut head)?;
    let n = ((head[0] as usize) << 16) | ((head[1] as usize) << 8) | head[2] as usize;
    if n > 1 << 20 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "h2 frame too large"));
    }
    let mut payload = vec![0u8; n];
    r.read_exact(&mut payload)?;
    let stream = u32::from_be_bytes([head[5], head[6], head[7], head[8]]) & 0x7fff_ffff;
    Ok(Frame { kind: head[3], flags: head[4], stream, payload })
}

/// HPACK integer with an N-bit prefix (RFC 7541 section 5.1); the high bits of `first` are kept.
pub fn hpack_int(out: &mut Vec<u8>, first: u8, prefix_bits: u32, mut v: usize) {
    let max = (1usize << prefix_bits) - 1;
    if v < max {
        out.push(first | v as u8);
        return;
    }
    out.push(first | max as u8);
    v -= max;
    while v >= 128 {
        out.push((v % 128 + 128) as u8);
        v /= 128;
    }
    out.push(v as u8);
}

/// Literal header field without indexing, new name, no Huffman (RFC 7541 section 6.2.2).
pub fn hpack_literal(out: &mut Vec<u8>, name: &str, value: &str) {
    out.push(0x00);
    hpack_int(out, 0, 7, name.len());
    out.extend_from_slice(name.as_bytes());
    hpack_int(out, 0, 7, value.len());
    out.extend_from_slice(value.as_bytes());
}

/// gRPC length-prefixed message: 1 byte compressed flag (0), 4 bytes big-endian length.
pub fn grpc_frame(msg: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(msg.len() + 5);
    out.push(0);
    out.extend_from_slice(&(msg.len() as u32).to_be_bytes());
    out.extend_from_slice(msg);
    out
}

pub fn grpc_unframe(body: &[u8]) -> io::Result<Vec<u8>> {
    if body.len() < 5 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "short gRPC message"));
    }
    if body[0] != 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "compressed gRPC message"));
    }
    let n = u32::from_be_bytes([body[1], body[2], body[3], body[4]]) as usize;
    body.get(5..5 + n)
        .map(|s| s.to_vec())
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "truncated gRPC message"))
}

/// Strip padding / priority from a DATA or HEADERS payload.
fn frame_body(f: &Frame) -> &[u8] {
    let mut p = &f.payload[..];
    let mut pad = 0usize;
    if f.flags & PADDED != 0 && !p.is_empty() {
        pad = p[0] as usize;
        p = &p[1..];
    }
    if f.kind == HEADERS && f.flags & PRIORITY != 0 && p.len() >= 5 {
        p = &p[5..];
    }
    &p[..p.len().saturating_sub(pad)]
}

/// One unary gRPC call on a fresh connection. Returns the answer message, or an error when the
/// server answered with no message (a non-OK grpc-status, which we do not decode).
pub fn unary_call<S: Read + Write>(s: &mut S, path: &str, msg: &[u8]) -> io::Result<Vec<u8>> {
    s.write_all(PREFACE)?;
    write_frame(s, SETTINGS, 0, 0, &[])?;
    let mut h = Vec::new();
    hpack_literal(&mut h, ":method", "POST");
    hpack_literal(&mut h, ":scheme", "http");
    hpack_literal(&mut h, ":path", path);
    hpack_literal(&mut h, ":authority", "localhost");
    hpack_literal(&mut h, "content-type", "application/grpc");
    hpack_literal(&mut h, "te", "trailers");
    write_frame(s, HEADERS, END_HEADERS, 1, &h)?;
    write_frame(s, DATA, END_STREAM, 1, &grpc_frame(msg))?;
    s.flush()?;
    let mut body = Vec::new();
    loop {
        let f = read_frame(s)?;
        match f.kind {
            SETTINGS if f.flags & ACK == 0 => write_frame(s, SETTINGS, ACK, 0, &[])?,
            PING if f.flags & ACK == 0 => write_frame(s, PING, ACK, 0, &f.payload)?,
            GOAWAY => return Err(io::Error::new(io::ErrorKind::ConnectionAborted, "h2 GOAWAY")),
            RST_STREAM if f.stream == 1 => return Err(io::Error::new(io::ErrorKind::ConnectionReset, "h2 RST_STREAM")),
            DATA if f.stream == 1 => body.extend_from_slice(frame_body(&f)),
            _ => {}
        }
        if f.stream == 1 && (f.kind == DATA || f.kind == HEADERS) && f.flags & END_STREAM != 0 {
            break;
        }
    }
    if body.is_empty() {
        return Err(io::Error::new(io::ErrorKind::NotFound, "gRPC call answered with no message"));
    }
    grpc_unframe(&body)
}

/// Serve unary gRPC calls on one connection until it closes. `handle` gets each request message
/// (empty when the call had none) and returns the answer message.
pub fn serve_conn<S: Read + Write>(s: &mut S, mut handle: impl FnMut(&[u8]) -> Vec<u8>) -> io::Result<()> {
    let mut pre = [0u8; 24];
    s.read_exact(&mut pre)?;
    if pre != PREFACE {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "not an h2 prior-knowledge client"));
    }
    write_frame(s, SETTINGS, 0, 0, &[])?;
    s.flush()?;
    let mut open: HashMap<u32, Vec<u8>> = HashMap::new();
    loop {
        let f = match read_frame(s) {
            Ok(f) => f,
            Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(e) => return Err(e),
        };
        match f.kind {
            SETTINGS if f.flags & ACK == 0 => write_frame(s, SETTINGS, ACK, 0, &[])?,
            PING if f.flags & ACK == 0 => write_frame(s, PING, ACK, 0, &f.payload)?,
            GOAWAY => return Ok(()),
            HEADERS => {
                open.entry(f.stream).or_default();
            }
            DATA => {
                let body = frame_body(&f).to_vec();
                if !f.payload.is_empty() {
                    // Give the window back so large configs keep flowing.
                    let inc = (f.payload.len() as u32).to_be_bytes();
                    write_frame(s, WINDOW_UPDATE, 0, 0, &inc)?;
                    write_frame(s, WINDOW_UPDATE, 0, f.stream, &inc)?;
                }
                open.entry(f.stream).or_default().extend_from_slice(&body);
            }
            RST_STREAM => {
                open.remove(&f.stream);
            }
            _ => {}
        }
        if (f.kind == DATA || f.kind == HEADERS) && f.flags & END_STREAM != 0 {
            let body = open.remove(&f.stream).unwrap_or_default();
            let req = if body.is_empty() { Vec::new() } else { grpc_unframe(&body)? };
            let answer = handle(&req);
            let mut h = Vec::new();
            hpack_literal(&mut h, ":status", "200");
            hpack_literal(&mut h, "content-type", "application/grpc");
            write_frame(s, HEADERS, END_HEADERS, f.stream, &h)?;
            write_frame(s, DATA, 0, f.stream, &grpc_frame(&answer))?;
            let mut t = Vec::new();
            hpack_literal(&mut t, "grpc-status", "0");
            write_frame(s, HEADERS, END_HEADERS | END_STREAM, f.stream, &t)?;
            s.flush()?;
        }
    }
}

// ---- protobuf, the few wire forms we need ----

pub fn pb_varint(out: &mut Vec<u8>, mut v: u64) {
    while v >= 0x80 {
        out.push((v as u8) | 0x80);
        v >>= 7;
    }
    out.push(v as u8);
}

pub fn pb_string(out: &mut Vec<u8>, field: u32, s: &str) {
    pb_varint(out, ((field as u64) << 3) | 2);
    pb_varint(out, s.len() as u64);
    out.extend_from_slice(s.as_bytes());
}

fn read_varint(b: &[u8], at: &mut usize) -> Option<u64> {
    let mut v = 0u64;
    for shift in (0..64).step_by(7) {
        let byte = *b.get(*at)?;
        *at += 1;
        v |= ((byte & 0x7f) as u64) << shift;
        if byte < 0x80 {
            return Some(v);
        }
    }
    None
}

/// Walk top-level fields: (field number, wire type, varint value or bytes).
pub fn pb_fields(b: &[u8]) -> Option<Vec<(u32, u64, Vec<u8>)>> {
    let mut at = 0;
    let mut out = Vec::new();
    while at < b.len() {
        let key = read_varint(b, &mut at)?;
        let (field, wire) = ((key >> 3) as u32, key & 7);
        match wire {
            0 => out.push((field, read_varint(b, &mut at)?, Vec::new())),
            1 => {
                at += 8;
                out.push((field, 0, Vec::new()))
            }
            2 => {
                let n = read_varint(b, &mut at)? as usize;
                out.push((field, 0, b.get(at..at + n)?.to_vec()));
                at += n;
            }
            5 => {
                at += 4;
                out.push((field, 0, Vec::new()))
            }
            _ => return None,
        }
        if at > b.len() {
            return None;
        }
    }
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::{TcpListener, TcpStream};

    #[test]
    fn hpack_int_rfc_examples() {
        // RFC 7541 C.1.1 and C.1.2
        let mut a = Vec::new();
        hpack_int(&mut a, 0, 5, 10);
        assert_eq!(a, [10]);
        let mut b = Vec::new();
        hpack_int(&mut b, 0, 5, 1337);
        assert_eq!(b, [31, 154, 10]);
    }

    #[test]
    fn grpc_framing_roundtrip() {
        let m = b"\x0a\x03abc";
        assert_eq!(grpc_unframe(&grpc_frame(m)).unwrap(), m);
        assert!(grpc_unframe(&[0, 0, 0, 0, 9, 1]).is_err());
    }

    #[test]
    fn pb_fields_reads_strings_and_varints() {
        let mut m = Vec::new();
        pb_string(&mut m, 1, "mch_1");
        m.extend_from_slice(&[0x40, 0x02]); // field 8 varint 2
        let f = pb_fields(&m).unwrap();
        assert_eq!(f[0], (1, 0, b"mch_1".to_vec()));
        assert_eq!(f[1], (8, 2, vec![]));
    }

    #[test]
    fn unary_call_against_serve_conn() {
        let l = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = l.local_addr().unwrap();
        let t = std::thread::spawn(move || {
            let (mut c, _) = l.accept().unwrap();
            serve_conn(&mut c, |req| {
                let mut a = req.to_vec();
                a.push(0x99);
                a
            })
            .unwrap();
        });
        let mut c = TcpStream::connect(addr).unwrap();
        let got = unary_call(&mut c, "/x.Y/Z", b"\x08\x01").unwrap();
        assert_eq!(got, b"\x08\x01\x99");
        drop(c);
        t.join().unwrap();
    }
}
