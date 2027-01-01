//! Clocks, timerfd, getrandom and memory size. Linux is the real target; the fallbacks only
//! keep the portable parts building and testable elsewhere.

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Clocks {
    pub mono: i64,
    pub mono_raw: i64,
    pub real: i64,
    /// Raw rdtsc count (cycles, not ns: the guest has no reliable TSC frequency to convert with).
    pub tsc: i64,
}

pub fn tsc() -> i64 {
    #[cfg(target_arch = "x86_64")]
    unsafe {
        core::arch::x86_64::_rdtsc() as i64
    }
    #[cfg(not(target_arch = "x86_64"))]
    {
        0
    }
}

#[cfg(target_os = "linux")]
pub fn clock_ns(id: libc::clockid_t) -> i64 {
    let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    unsafe { libc::clock_gettime(id, &mut t) };
    t.tv_sec as i64 * 1_000_000_000 + t.tv_nsec as i64
}

#[cfg(target_os = "linux")]
pub fn mono() -> i64 {
    clock_ns(libc::CLOCK_MONOTONIC)
}

#[cfg(target_os = "linux")]
pub fn sample() -> Clocks {
    Clocks {
        mono: clock_ns(libc::CLOCK_MONOTONIC),
        mono_raw: clock_ns(libc::CLOCK_MONOTONIC_RAW),
        real: clock_ns(libc::CLOCK_REALTIME),
        tsc: tsc(),
    }
}

#[cfg(not(target_os = "linux"))]
pub fn mono() -> i64 {
    use std::sync::OnceLock;
    static START: OnceLock<std::time::Instant> = OnceLock::new();
    START.get_or_init(std::time::Instant::now).elapsed().as_nanos() as i64
}

#[cfg(not(target_os = "linux"))]
pub fn sample() -> Clocks {
    let real = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos() as i64)
        .unwrap_or(0);
    let m = mono();
    Clocks { mono: m, mono_raw: m, real, tsc: tsc() }
}

/// Arm a CLOCK_MONOTONIC timerfd for `d_ns`, block until it fires. Returns (t0, t1) guest mono ns.
#[cfg(target_os = "linux")]
pub fn timer_once(d_ns: i64) -> std::io::Result<(i64, i64)> {
    unsafe {
        let fd = libc::timerfd_create(libc::CLOCK_MONOTONIC, libc::TFD_CLOEXEC);
        if fd < 0 {
            return Err(std::io::Error::last_os_error());
        }
        let spec = libc::itimerspec {
            it_interval: libc::timespec { tv_sec: 0, tv_nsec: 0 },
            it_value: libc::timespec { tv_sec: (d_ns / 1_000_000_000) as _, tv_nsec: (d_ns % 1_000_000_000) as _ },
        };
        let t0 = mono();
        let r = libc::timerfd_settime(fd, 0, &spec, std::ptr::null_mut());
        let mut n: u64 = 0;
        let rr = if r == 0 { libc::read(fd, &mut n as *mut u64 as *mut _, 8) } else { -1 };
        let t1 = mono();
        libc::close(fd);
        if rr != 8 {
            return Err(std::io::Error::last_os_error());
        }
        Ok((t0, t1))
    }
}

/// 32 bytes from the kernel RNG (getrandom(2), blocking until the pool is ready).
#[cfg(target_os = "linux")]
pub fn entropy32() -> std::io::Result<[u8; 32]> {
    let mut b = [0u8; 32];
    let mut got = 0;
    while got < 32 {
        let r = unsafe { libc::getrandom(b[got..].as_mut_ptr() as *mut _, 32 - got, 0) };
        if r < 0 {
            let e = std::io::Error::last_os_error();
            if e.kind() == std::io::ErrorKind::Interrupted {
                continue;
            }
            return Err(e);
        }
        got += r as usize;
    }
    Ok(b)
}

#[cfg(not(target_os = "linux"))]
pub fn entropy32() -> std::io::Result<[u8; 32]> {
    Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "getrandom is Linux-only here"))
}

/// MemTotal from /proc/meminfo, in bytes.
pub fn mem_bytes() -> u64 {
    std::fs::read_to_string("/proc/meminfo").ok().and_then(|s| parse_memtotal(&s)).unwrap_or(0)
}

pub fn parse_memtotal(s: &str) -> Option<u64> {
    let l = s.lines().find(|l| l.starts_with("MemTotal:"))?;
    let kb: u64 = l.split_whitespace().nth(1)?.parse().ok()?;
    Some(kb * 1024)
}

pub fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{:02x}", x)).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn memtotal_and_hex() {
        assert_eq!(parse_memtotal("MemTotal:        1024 kB\nMemFree: 1 kB\n"), Some(1024 * 1024));
        assert_eq!(hex(&[0, 0xab]), "00ab");
    }

    #[test]
    fn mono_never_decreases_locally() {
        let a = sample().mono;
        let b = sample().mono;
        assert!(b >= a);
    }
}
