//! Disk log (invariant I3). Block b holds record seq s = b + 1: magic, lineage, seq, a payload
//! derived from (lineage, seq), and sha256 over all of it. On Linux the device is opened with
//! O_DIRECT, and flushed(s) is reported only after fsync returns.

use sha2::{Digest, Sha256};

pub const BLOCK: usize = 4096;
const MAGIC: &[u8; 8] = b"BKSTDLOG";
const LIN: usize = 64;
const HDR: usize = 8 + 1 + LIN + 8; // magic, lineage len, lineage, seq
const BODY: usize = 256;
const SUM_AT: usize = HDR + BODY;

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

/// What the disk needs to offer; O_DIRECT device on Linux, memory in tests.
pub trait Dev {
    fn blocks(&mut self) -> std::io::Result<u64>;
    fn read(&mut self, block: u64, buf: &mut [u8]) -> std::io::Result<()>;
    fn write(&mut self, block: u64, buf: &[u8]) -> std::io::Result<()>;
    fn sync(&mut self) -> std::io::Result<()>;
}

#[derive(Debug, PartialEq)]
pub struct Readback {
    /// Last seq of the contiguous run of valid records from block 0 (0 when none).
    pub prefix_end: u64,
    /// No block in the scanned range is garbage (a torn or corrupt record).
    pub valid: bool,
    /// Blocks past the prefix that are neither zero nor a record of this lineage.
    pub fresh_nonzero: Vec<u64>,
}

/// Scan [0, log_end + fresh) plus [grown_from, grown_from + fresh) when the disk grew.
pub fn readback<D: Dev>(d: &mut D, lineage: &str, log_end: u64, fresh: u64, grown_from: Option<u64>) -> std::io::Result<Readback> {
    let total = d.blocks()?;
    let mut buf = vec![0u8; BLOCK];
    let mut prefix_end = 0u64;
    let mut in_prefix = true;
    let mut valid = true;
    let mut fresh_nonzero = Vec::new();
    let mut ranges = vec![(0, (log_end + fresh).min(total))];
    if let Some(g) = grown_from {
        ranges.push((g, (g + fresh).min(total)));
    }
    for (from, to) in ranges {
        for b in from..to {
            d.read(b, &mut buf)?;
            let blk = decode(&buf);
            if in_prefix && from == 0 {
                if let Block::Record { seq, .. } = &blk {
                    if *seq == b + 1 {
                        prefix_end = *seq;
                        continue;
                    }
                }
                in_prefix = false;
            }
            match blk {
                Block::Zero => {}
                Block::Record { lineage: l, seq } if l == lineage && seq == b + 1 => {}
                Block::Garbage => {
                    valid = false;
                    if b >= log_end {
                        fresh_nonzero.push(b);
                    }
                }
                Block::Record { .. } => {
                    // A record past the hole: an old write of the log (b < log_end) is allowed,
                    // anything in the fresh window is not.
                    if b >= log_end {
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

    fn log(n: u64, lineage: &str, blocks: usize) -> MemDev {
        let mut d = MemDev(vec![0u8; blocks * BLOCK]);
        let mut b = vec![0u8; BLOCK];
        for s in 1..=n {
            encode(lineage, s, &mut b);
            d.write(s - 1, &b).unwrap();
        }
        d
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
    fn readback_full_prefix() {
        let mut d = log(10, "L", 64);
        let r = readback(&mut d, "L", 10, 16, None).unwrap();
        assert_eq!(r, Readback { prefix_end: 10, valid: true, fresh_nonzero: vec![] });
    }

    #[test]
    fn readback_hole_ends_prefix_and_fresh_garbage_is_listed() {
        let mut d = log(10, "L", 64);
        d.write(4, &vec![0u8; BLOCK]).unwrap(); // seq 5 lost
        d.0[20 * BLOCK] = 0xff; // non-zero fresh block
        let r = readback(&mut d, "L", 10, 16, None).unwrap();
        assert_eq!(r.prefix_end, 4);
        assert!(!r.valid);
        assert_eq!(r.fresh_nonzero, vec![20]);
    }

    #[test]
    fn grown_extent_is_scanned() {
        let mut d = log(2, "L", 128);
        let mut b = vec![0u8; BLOCK];
        encode("OTHER", 101, &mut b);
        d.write(100, &b).unwrap();
        let r = readback(&mut d, "L", 2, 8, Some(96)).unwrap();
        assert_eq!(r.fresh_nonzero, vec![100]);
        assert!(r.valid);
    }
}
