//! Disk log (invariant I3). Block 0 is the log's header; block b >= 1 holds record seq s = b:
//! magic, lineage, seq, a payload derived from (lineage, seq), and sha256 over all of it. On Linux
//! the device is opened with O_DIRECT, and flushed(s) is reported only after fsync returns.
//!
//! The disk comes from virtax's `disk create`, which makes an ext4 file system, so what is on it
//! before the probe's first use is not the log's and is never read as corruption. On first use
//! (`open`: block 0 holds no header and no record of the log is where the log would be) the probe
//! zeroes a window of blocks, then writes the header; only blocks the log itself zeroed (below the
//! header's `zeroed_to`) and extents virtax adds when the disk grows are held to "fresh reads zero"
//! (I3b). A disk the log was written on is never formatted again: a damaged header, or records
//! without one, is reported as `header_lost` (I3d) and the log stops.

use sha2::{Digest, Sha256};

pub const BLOCK: usize = 4096;
pub const VERSION: u32 = 1;
const MAGIC: &[u8; 8] = b"BKSTDLOG";
const HMAGIC: &[u8; 8] = b"BKSTDHDR";
const LIN: usize = 64;
const HDR: usize = 8 + 1 + LIN + 8; // magic, lineage len, lineage, seq
const BODY: usize = 256;
const SUM_AT: usize = HDR + BODY;
// header: magic, version, disk id, lineage len + lineage, boot len + boot, zeroed_to, sha256
const ID: usize = 16;
const BOOT: usize = 32;
const H_SUM_AT: usize = 8 + 4 + ID + 1 + LIN + 1 + BOOT + 8;

pub fn encode(lineage: &str, seq: u64, out: &mut [u8]) {
    assert_eq!(out.len(), BLOCK);
    out.fill(0);
    let l = lineage.as_bytes();
    let n = l.len().min(LIN);
    out[..8].copy_from_slice(MAGIC);
    out[8] = n as u8;
    out[9..9 + n].copy_from_slice(&l[..n]);
    out[9 + LIN..HDR].copy_from_slice(&seq.to_le_bytes());
    let seed = Sha256::new().chain_update(&l[..n]).chain_update(seq.to_le_bytes()).finalize();
    for (i, b) in out[HDR..SUM_AT].iter_mut().enumerate() {
        *b = seed[i % 32] ^ (i as u8);
    }
    let sum = Sha256::digest(&out[..SUM_AT]);
    out[SUM_AT..SUM_AT + 32].copy_from_slice(&sum);
}

#[derive(Debug, PartialEq)]
pub enum Block {
    Zero,
    Record { lineage: String, seq: u64 },
    Garbage,
}

pub fn decode(b: &[u8]) -> Block {
    if b.iter().all(|&x| x == 0) {
        return Block::Zero;
    }
    if b.len() != BLOCK || &b[..8] != MAGIC || b[8] as usize > LIN {
        return Block::Garbage;
    }
    if Sha256::digest(&b[..SUM_AT])[..] != b[SUM_AT..SUM_AT + 32] {
        return Block::Garbage;
    }
    let n = b[8] as usize;
    Block::Record {
        lineage: String::from_utf8_lossy(&b[9..9 + n]).into_owned(),
        seq: u64::from_le_bytes(b[9 + LIN..HDR].try_into().unwrap()),
    }
}

/// The log's header (block 0), as the probe that formatted the disk wrote it.
#[derive(Debug, Clone, PartialEq)]
pub struct Header {
    pub version: u32,
    /// 16 random bytes, hex: the same on every copy of the disk (a fork's disk is a copy).
    pub disk_id: String,
    /// Lineage and boot of the probe that formatted the disk.
    pub lineage: String,
    pub boot: String,
    /// Blocks [1, zeroed_to) were zeroed by the log; only they are held to "fresh reads zero".
    pub zeroed_to: u64,
}

fn put_str(out: &mut [u8], at: usize, max: usize, s: &str) -> usize {
    let b = s.as_bytes();
    let n = b.len().min(max);
    out[at] = n as u8;
    out[at + 1..at + 1 + n].copy_from_slice(&b[..n]);
    at + 1 + max
}

fn get_str(b: &[u8], at: usize, max: usize) -> Option<(String, usize)> {
    let n = b[at] as usize;
    (n <= max).then(|| (String::from_utf8_lossy(&b[at + 1..at + 1 + n]).into_owned(), at + 1 + max))
}

pub fn encode_header(h: &Header, out: &mut [u8]) {
    assert_eq!(out.len(), BLOCK);
    out.fill(0);
    out[..8].copy_from_slice(HMAGIC);
    out[8..12].copy_from_slice(&h.version.to_le_bytes());
    let id: Vec<u8> = (0..ID).map(|i| h.disk_id.get(i * 2..i * 2 + 2).and_then(|x| u8::from_str_radix(x, 16).ok()).unwrap_or(0)).collect();
    out[12..12 + ID].copy_from_slice(&id);
    let at = put_str(out, 12 + ID, LIN, &h.lineage);
    let at = put_str(out, at, BOOT, &h.boot);
    out[at..at + 8].copy_from_slice(&h.zeroed_to.to_le_bytes());
    let sum = Sha256::digest(&out[..H_SUM_AT]);
    out[H_SUM_AT..H_SUM_AT + 32].copy_from_slice(&sum);
}

#[derive(Debug, PartialEq)]
pub enum HeaderBlock {
    Ours(Header),
    /// The log's magic with a bad checksum or shape: a header that was written and is now damaged.
    Damaged,
    /// Anything else (zeros, ext4, a record): no header was ever here.
    Absent,
}

pub fn decode_header(b: &[u8]) -> HeaderBlock {
    if b.len() != BLOCK || &b[..8] != HMAGIC {
        return HeaderBlock::Absent;
    }
    if Sha256::digest(&b[..H_SUM_AT])[..] != b[H_SUM_AT..H_SUM_AT + 32] {
        return HeaderBlock::Damaged;
    }
    let version = u32::from_le_bytes(b[8..12].try_into().unwrap());
    let disk_id = b[12..12 + ID].iter().map(|x| format!("{x:02x}")).collect();
    let Some((lineage, at)) = get_str(b, 12 + ID, LIN) else { return HeaderBlock::Damaged };
    let Some((boot, at)) = get_str(b, at, BOOT) else { return HeaderBlock::Damaged };
    let zeroed_to = u64::from_le_bytes(b[at..at + 8].try_into().unwrap());
    if version != VERSION {
        return HeaderBlock::Damaged; // a format this probe cannot read is not one it may overwrite
    }
    HeaderBlock::Ours(Header { version, disk_id, lineage, boot, zeroed_to })
}

/// What the probe found on the disk when it first opened it in this boot.
#[derive(Debug, PartialEq)]
pub enum Opened {
    /// No header and no record: the probe zeroed a window and wrote a header.
    Fresh(Header),
    /// A header: this disk was formatted before (by this machine, or by the machine it is a copy of).
    Existing(Header),
    /// A damaged header, or records of the log with no header: the log stops.
    HeaderLost,
}

impl Opened {
    pub fn header(&self) -> Option<&Header> {
        match self {
            Opened::Fresh(h) | Opened::Existing(h) => Some(h),
            Opened::HeaderLost => None,
        }
    }
    pub fn result(&self) -> &'static str {
        match self {
            Opened::Fresh(_) => "fresh",
            Opened::Existing(_) => "existing",
            Opened::HeaderLost => "header_lost",
        }
    }
}

fn zero_range<D: Dev>(d: &mut D, from: u64, to: u64) -> std::io::Result<()> {
    let z = vec![0u8; BLOCK];
    for b in from..to {
        d.write(b, &z)?;
    }
    Ok(())
}

/// Open the log: read the header, or format a disk that never held one. `window` blocks are
/// zeroed at format. `disk_id` is used only when formatting.
pub fn open<D: Dev>(d: &mut D, lineage: &str, boot: &str, window: u64, disk_id: &str) -> std::io::Result<Opened> {
    let total = d.blocks()?;
    if total < 2 {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "disk log needs at least 2 blocks"));
    }
    let mut buf = vec![0u8; BLOCK];
    d.read(0, &mut buf)?;
    match decode_header(&buf) {
        HeaderBlock::Ours(h) => return Ok(Opened::Existing(h)),
        HeaderBlock::Damaged => return Ok(Opened::HeaderLost),
        HeaderBlock::Absent => {}
    }
    // No header. If the log's own records are where the log writes, the header was lost, not
    // never written: formatting now would wipe them and hide it.
    let to = (1 + window).min(total);
    for b in 1..to {
        d.read(b, &mut buf)?;
        if matches!(decode(&buf), Block::Record { .. }) {
            return Ok(Opened::HeaderLost);
        }
    }
    zero_range(d, 1, to)?;
    d.sync()?;
    let h = Header { version: VERSION, disk_id: disk_id.to_string(), lineage: lineage.to_string(), boot: boot.to_string(), zeroed_to: to };
    encode_header(&h, &mut buf);
    d.write(0, &buf)?;
    d.sync()?;
    // as a later open will read it (the id is kept as 16 bytes)
    match decode_header(&buf) {
        HeaderBlock::Ours(h) => Ok(Opened::Fresh(h)),
        _ => unreachable!("a header just encoded decodes"),
    }
}

/// Before record `next` is written: keep the zeroed window at least `window` blocks ahead of it.
/// Zeroes first, then moves `zeroed_to` in the header, so a crash between leaves the header
/// claiming less than was zeroed, never more.
pub fn ensure_zeroed<D: Dev>(d: &mut D, h: &mut Header, next: u64, window: u64) -> std::io::Result<()> {
    let total = d.blocks()?;
    if next < h.zeroed_to || h.zeroed_to >= total {
        return Ok(());
    }
    let to = (h.zeroed_to + window).min(total);
    zero_range(d, h.zeroed_to, to)?;
    d.sync()?;
    h.zeroed_to = to;
    let mut buf = vec![0u8; BLOCK];
    encode_header(h, &mut buf);
    d.write(0, &buf)?;
    d.sync()
}

/// What the disk needs to offer; O_DIRECT device on Linux, memory in tests.
pub trait Dev {
    fn blocks(&mut self) -> std::io::Result<u64>;
    fn read(&mut self, block: u64, buf: &mut [u8]) -> std::io::Result<()>;
    fn write(&mut self, block: u64, buf: &[u8]) -> std::io::Result<()>;
    fn sync(&mut self) -> std::io::Result<()>;
}

#[derive(Debug, PartialEq)]
pub struct Readback {
    /// Last seq of the contiguous run of valid records from block 1 (0 when none).
    pub prefix_end: u64,
    /// No block in the scanned range is garbage (a torn or corrupt record).
    pub valid: bool,
    /// Blocks past the prefix that are neither zero nor a record of this lineage.
    pub fresh_nonzero: Vec<u64>,
}

/// Scan the log [1, max(log_end + 1, zeroed_to)) and, when the disk grew, [grown_from,
/// grown_from + fresh). Past `log_end`, only blocks below `zeroed_to` (zeroed by the log) and the
/// grown extent (new from virtax) must read zero or as a record of this lineage.
pub fn readback<D: Dev>(d: &mut D, lineage: &str, log_end: u64, zeroed_to: u64, fresh: u64, grown_from: Option<u64>) -> std::io::Result<Readback> {
    let total = d.blocks()?;
    let mut buf = vec![0u8; BLOCK];
    let mut prefix_end = 0u64;
    let mut in_prefix = true;
    let mut valid = true;
    let mut fresh_nonzero = Vec::new();
    let mut ranges = vec![(1, (log_end + 1).max(zeroed_to).min(total))];
    if let Some(g) = grown_from {
        ranges.push((g.max(zeroed_to), (g + fresh).min(total)));
    }
    for (from, to) in ranges {
        for b in from..to {
            d.read(b, &mut buf)?;
            let blk = decode(&buf);
            if in_prefix && from == 1 {
                if let Block::Record { seq, .. } = &blk {
                    if *seq == b {
                        prefix_end = *seq;
                        continue;
                    }
                }
                in_prefix = false;
            }
            match blk {
                Block::Zero => {}
                Block::Record { lineage: l, seq } if l == lineage && seq == b => {}
                Block::Garbage => {
                    valid = false;
                    if b > log_end {
                        fresh_nonzero.push(b);
                    }
                }
                Block::Record { .. } => {
                    // A record past the hole: an old write of the log (b <= log_end) is allowed,
                    // anything in the fresh window is not.
                    if b > log_end {
                        fresh_nonzero.push(b);
                    }
                }
            }
        }
    }
    Ok(Readback { prefix_end, valid, fresh_nonzero })
}

#[cfg(test)]
pub struct MemDev(pub Vec<u8>);

#[cfg(test)]
impl Dev for MemDev {
    fn blocks(&mut self) -> std::io::Result<u64> {
        Ok((self.0.len() / BLOCK) as u64)
    }
    fn read(&mut self, block: u64, buf: &mut [u8]) -> std::io::Result<()> {
        let at = block as usize * BLOCK;
        buf.copy_from_slice(&self.0[at..at + BLOCK]);
        Ok(())
    }
    fn write(&mut self, block: u64, buf: &[u8]) -> std::io::Result<()> {
        let at = block as usize * BLOCK;
        self.0[at..at + BLOCK].copy_from_slice(buf);
        Ok(())
    }
    fn sync(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

#[cfg(target_os = "linux")]
pub mod direct {
    //! O_DIRECT needs buffers, offsets and lengths aligned to the logical block size; 4096 covers
    //! every virtio-blk device we expect.
    use super::{Dev, BLOCK};
    use std::fs::{File, OpenOptions};
    use std::io;
    use std::os::unix::fs::{FileExt, OpenOptionsExt};
    use std::os::unix::io::AsRawFd;

    pub struct Aligned {
        ptr: *mut u8,
    }
    unsafe impl Send for Aligned {}
    impl Aligned {
        pub fn new() -> Self {
            let layout = std::alloc::Layout::from_size_align(BLOCK, BLOCK).unwrap();
            let ptr = unsafe { std::alloc::alloc_zeroed(layout) };
            assert!(!ptr.is_null());
            Aligned { ptr }
        }
        pub fn buf(&mut self) -> &mut [u8] {
            unsafe { std::slice::from_raw_parts_mut(self.ptr, BLOCK) }
        }
    }
    impl Drop for Aligned {
        fn drop(&mut self) {
            unsafe { std::alloc::dealloc(self.ptr, std::alloc::Layout::from_size_align(BLOCK, BLOCK).unwrap()) }
        }
    }

    pub struct Direct {
        f: File,
        a: Aligned,
    }

    impl Direct {
        pub fn open(path: &str) -> io::Result<Self> {
            let f = OpenOptions::new().read(true).write(true).custom_flags(libc::O_DIRECT).open(path)?;
            Ok(Direct { f, a: Aligned::new() })
        }
        /// Device size in bytes: BLKGETSIZE64 for a block device, the length for a file.
        pub fn size_bytes(&self) -> io::Result<u64> {
            let mut n: u64 = 0;
            // BLKGETSIZE64 = _IOR(0x12, 114, size_t)
            const BLKGETSIZE64: libc::c_ulong = 0x8008_1272;
            let r = unsafe { libc::ioctl(self.f.as_raw_fd(), BLKGETSIZE64 as _, &mut n) };
            if r == 0 {
                Ok(n)
            } else {
                Ok(self.f.metadata()?.len())
            }
        }
    }

    impl Dev for Direct {
        fn blocks(&mut self) -> io::Result<u64> {
            Ok(self.size_bytes()? / BLOCK as u64)
        }
        fn read(&mut self, block: u64, buf: &mut [u8]) -> io::Result<()> {
            self.f.read_exact_at(self.a.buf(), block * BLOCK as u64)?;
            buf.copy_from_slice(self.a.buf());
            Ok(())
        }
        fn write(&mut self, block: u64, buf: &[u8]) -> io::Result<()> {
            let s = self.a.buf();
            s.copy_from_slice(buf);
            self.f.write_all_at(s, block * BLOCK as u64)
        }
        fn sync(&mut self) -> io::Result<()> {
            self.f.sync_all()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const W: u64 = 16;

    /// A formatted disk of `blocks` blocks with records 1..=n of `lineage`.
    fn log(n: u64, lineage: &str, blocks: usize) -> (MemDev, Header) {
        let mut d = MemDev(vec![0u8; blocks * BLOCK]);
        let Opened::Fresh(mut h) = open(&mut d, lineage, "b1", W, "00112233445566778899aabbccddeeff").unwrap() else { panic!() };
        let mut b = vec![0u8; BLOCK];
        for s in 1..=n {
            ensure_zeroed(&mut d, &mut h, s, W).unwrap();
            encode(lineage, s, &mut b);
            d.write(s, &b).unwrap();
        }
        (d, h)
    }

    /// What `disk create` gives: ext4-like, non-zero content from block 0 on.
    fn ext4ish(blocks: usize) -> MemDev {
        let mut v = vec![0u8; blocks * BLOCK];
        for (i, x) in v.iter_mut().enumerate() {
            *x = (i * 7 % 251) as u8 | 1;
        }
        MemDev(v)
    }

    #[test]
    fn record_roundtrip_and_sha_catches_flip() {
        let mut b = vec![0u8; BLOCK];
        encode("L7", 42, &mut b);
        assert_eq!(decode(&b), Block::Record { lineage: "L7".into(), seq: 42 });
        b[HDR + 3] ^= 1;
        assert_eq!(decode(&b), Block::Garbage);
        assert_eq!(decode(&vec![0u8; BLOCK]), Block::Zero);
    }

    #[test]
    fn header_roundtrip_damage_and_absence() {
        let h = Header { version: VERSION, disk_id: "0123456789abcdef0123456789abcdef".into(), lineage: "L3".into(), boot: "18f6a3".into(), zeroed_to: 99 };
        let mut b = vec![0u8; BLOCK];
        encode_header(&h, &mut b);
        assert_eq!(decode_header(&b), HeaderBlock::Ours(h));
        b[40] ^= 1;
        assert_eq!(decode_header(&b), HeaderBlock::Damaged);
        assert_eq!(decode_header(&vec![0u8; BLOCK]), HeaderBlock::Absent);
        encode("L", 1, &mut b);
        assert_eq!(decode_header(&b), HeaderBlock::Absent);
    }

    #[test]
    fn first_use_of_an_ext4_disk_formats_and_reads_clean() {
        let mut d = ext4ish(64);
        let o = open(&mut d, "L1", "b1", W, "aa").unwrap();
        let Opened::Fresh(h) = &o else { panic!("{o:?}") };
        assert_eq!((h.zeroed_to, h.lineage.as_str()), (1 + W, "L1"));
        assert_eq!(o.result(), "fresh");
        // ext4 content past the zeroed window is not the log's, and is not judged
        let r = readback(&mut d, "L1", 0, h.zeroed_to, W, None).unwrap();
        assert_eq!(r, Readback { prefix_end: 0, valid: true, fresh_nonzero: vec![] });
        // the next open (a restart, or a copy) finds the header
        assert_eq!(open(&mut d, "L1", "b2", W, "bb").unwrap(), Opened::Existing(h.clone()));
    }

    #[test]
    fn restart_never_reformats() {
        let (mut d, _) = log(5, "L", 64);
        d.0[10] ^= 0xff; // the header is damaged
        assert_eq!(open(&mut d, "L", "b2", W, "cc").unwrap(), Opened::HeaderLost);
        let (mut d, _) = log(5, "L", 64);
        d.write(0, &vec![0u8; BLOCK]).unwrap(); // the header is gone, the records are not
        assert_eq!(open(&mut d, "L", "b2", W, "cc").unwrap(), Opened::HeaderLost);
        assert_eq!(d.0[BLOCK..2 * BLOCK].iter().any(|&x| x != 0), true, "records must not be wiped");
    }

    #[test]
    fn zeroed_window_moves_ahead_of_the_log() {
        let (mut d, h) = log(40, "L", 128);
        assert!(h.zeroed_to > 40 && h.zeroed_to <= 41 + W);
        let HeaderBlock::Ours(on_disk) = ({ let mut b = vec![0u8; BLOCK]; d.read(0, &mut b).unwrap(); decode_header(&b) }) else { panic!() };
        assert_eq!(on_disk.zeroed_to, h.zeroed_to);
        let r = readback(&mut d, "L", 40, h.zeroed_to, W, None).unwrap();
        assert_eq!(r, Readback { prefix_end: 40, valid: true, fresh_nonzero: vec![] });
    }

    #[test]
    fn readback_full_prefix() {
        let (mut d, h) = log(10, "L", 64);
        let r = readback(&mut d, "L", 10, h.zeroed_to, W, None).unwrap();
        assert_eq!(r, Readback { prefix_end: 10, valid: true, fresh_nonzero: vec![] });
    }

    #[test]
    fn readback_hole_ends_prefix_and_fresh_garbage_is_listed() {
        let (mut d, h) = log(10, "L", 64);
        d.write(5, &vec![0u8; BLOCK]).unwrap(); // seq 5 lost
        d.0[14 * BLOCK] = 0xff; // non-zero block in the zeroed window
        let r = readback(&mut d, "L", 10, h.zeroed_to, W, None).unwrap();
        assert_eq!(r.prefix_end, 4);
        assert!(!r.valid);
        assert_eq!(r.fresh_nonzero, vec![14]);
    }

    #[test]
    fn grown_extent_is_scanned() {
        let (mut d, h) = log(2, "L", 128);
        let mut b = vec![0u8; BLOCK];
        encode("OTHER", 101, &mut b);
        d.write(100, &b).unwrap();
        let r = readback(&mut d, "L", 2, h.zeroed_to, 8, Some(96)).unwrap();
        assert_eq!(r.fresh_nonzero, vec![100]);
        assert!(r.valid);
    }
}
