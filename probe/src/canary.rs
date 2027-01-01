//! Canary memory region (invariant I2): M pages of 4 KiB, a global write counter g, and page
//! (g mod M) tagged with (lineage, g). With M = 256 and a report every 256 writes, every report
//! window touches every page exactly once.

pub const PAGE: usize = 4096;
pub const M: usize = 256;
pub const REPORT_EVERY: u64 = 256;
const TAG_LINEAGE: usize = 48;
const MAGIC: &[u8; 8] = b"BKSTCNRY";

pub struct Canary {
    mem: Vec<u8>,
    /// Last g written; the next write is g + 1.
    pub g: u64,
}

/// (lineage, g) of one page, or None for a page never written.
pub type Tag = Option<(String, u64)>;

impl Default for Canary {
    fn default() -> Self {
        Canary { mem: vec![0u8; PAGE * M], g: 0 }
    }
}

impl Canary {
    pub fn page_of(g: u64) -> usize {
        (g % M as u64) as usize
    }

    /// Write a tag into a page. The rest of the page is filled from g so the page is really dirtied.
    pub fn write_tag(&mut self, page: usize, lineage: &str, g: u64) {
        let p = &mut self.mem[page * PAGE..(page + 1) * PAGE];
        let l = lineage.as_bytes();
        let n = l.len().min(TAG_LINEAGE);
        p[..8].copy_from_slice(MAGIC);
        p[8..16].copy_from_slice(&g.to_le_bytes());
        p[16] = n as u8;
        p[17..17 + TAG_LINEAGE].fill(0);
        p[17..17 + n].copy_from_slice(&l[..n]);
        let fill = (g as u8) ^ 0x5a;
        p[17 + TAG_LINEAGE..].fill(fill);
    }

    pub fn read_tag(&self, page: usize) -> Tag {
        let p = &self.mem[page * PAGE..(page + 1) * PAGE];
        if &p[..8] != MAGIC {
            return None;
        }
        let g = u64::from_le_bytes(p[8..16].try_into().unwrap());
        let n = (p[16] as usize).min(TAG_LINEAGE);
        Some((String::from_utf8_lossy(&p[17..17 + n]).into_owned(), g))
    }

    /// One write of the global counter. Returns Some(g) when a canary_g report is due.
    pub fn step(&mut self, lineage: &str) -> Option<u64> {
        self.g += 1;
        self.write_tag(Self::page_of(self.g), lineage, self.g);
        (self.g % REPORT_EVERY == 0).then_some(self.g)
    }

    /// Full-region read, in page order.
    pub fn read_all(&self) -> Vec<Tag> {
        (0..M).map(|i| self.read_tag(i)).collect()
    }
}

#[cfg(test)]
/// val_L(i, g*): the g a page must hold if writes up to g* happened (None if never written).
pub fn expected_g(page: usize, g_star: u64) -> Option<u64> {
    let p = page as u64;
    let m = M as u64;
    if g_star < p || (p == 0 && g_star < m) {
        return None;
    }
    Some(g_star - (g_star - p) % m)
}

#[cfg(test)]
/// The one g* a full read is consistent with, if any (used by tests; the checker owns the verdict).
pub fn consistent_cut(tags: &[Tag]) -> Option<u64> {
    let g_star = tags.iter().filter_map(|t| t.as_ref().map(|(_, g)| *g)).max()?;
    tags.iter()
        .enumerate()
        .all(|(i, t)| t.as_ref().map(|(_, g)| *g) == expected_g(i, g_star))
        .then_some(g_star)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counter_tags_page_g_mod_m_and_reports_every_256() {
        let mut c = Canary::default();
        let mut reports = vec![];
        for _ in 0..600 {
            if let Some(g) = c.step("L1") {
                reports.push(g);
            }
        }
        assert_eq!(reports, vec![256, 512]);
        assert_eq!(c.read_tag(600 % 256), Some(("L1".into(), 600)));
        assert_eq!(c.read_tag(0), Some(("L1".into(), 512)));
        assert_eq!(consistent_cut(&c.read_all()), Some(600));
    }

    #[test]
    fn fresh_region_is_untagged_and_partial_cut_is_consistent() {
        let mut c = Canary::default();
        assert!(c.read_all().iter().all(|t| t.is_none()));
        for _ in 0..10 {
            c.step("L");
        }
        assert_eq!(consistent_cut(&c.read_all()), Some(10));
    }

    #[test]
    fn torn_cut_is_detectable() {
        let mut c = Canary::default();
        for _ in 0..1000 {
            c.step("L");
        }
        let p = Canary::page_of(900);
        c.write_tag(p, "L", 900 - M as u64);
        assert_eq!(consistent_cut(&c.read_all()), None);
    }

    #[test]
    fn long_lineage_is_cut_not_overflowed() {
        let mut c = Canary::default();
        let long = "x".repeat(100);
        c.write_tag(3, &long, 7);
        assert_eq!(c.read_tag(3).unwrap().0.len(), TAG_LINEAGE);
    }
}
