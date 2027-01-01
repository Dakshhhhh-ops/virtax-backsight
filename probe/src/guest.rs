//! The guest-service side: `backsight-probe guest-service <socket>` serves `virtax.init.Guest`
//! on the socket init passes as its last argument, and `backsight-probe hook <moment>` does the
//! same work by hand. Neither reports anything itself; both hand over to the running probe
//! (the machine's command) through files in the state dir, so every record keeps the probe's
//! one seq sequence.
//!
//! Docs: https://docs.virtax.dev/setup/services.md#write-a-guest-service (Configure and Hook,
//! init waits 5 s per hook, the worker 10 s in all) and #add-a-guest-service (hooks
//! before-capture / after-start-from-point / after-wake; the program runs with only PATH, so
//! lineage comes in the service's config, which a point carries to the machines started from it:
//! https://docs.virtax.dev/internals/machines-and-points.md).
//!
//! Protos (github.com/boxd-sh/virtax, guest/init/proto/virtax/init/guest.proto and init.proto):
//!   ConfigureRequest { string config = 1; string machine = 2; Why why = 3; }
//!   HookRequest { Hook moment = 1; }  Hook: BEFORE_CAPTURE = 0, AFTER_START_FROM_POINT = 1, AFTER_WAKE = 2
//!   ConfigureAnswer { bool configured = 1; }  HookAnswer { bool done = 1; }
//! We do not decode HPACK to read :path, so the operation is told from the body: a HookRequest
//! is empty (moment 0 is proto3's default) or starts with field 1 as a varint; a
//! ConfigureRequest always carries the machine id (field 2, bytes). Both answers are `08 01`.

use crate::h2::pb_fields;
use crate::sys;
use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;

#[derive(Debug, PartialEq)]
pub enum Request {
    Hook(&'static str),
    Configure { config: String, machine: String },
}

pub const HOOKS: [&str; 3] = ["before-capture", "after-start-from-point", "after-wake"];

pub fn classify(body: &[u8]) -> Option<Request> {
    let f = pb_fields(body)?;
    match f.first() {
        None => Some(Request::Hook(HOOKS[0])),
        Some((1, v, b)) if b.is_empty() => HOOKS.get(*v as usize).map(|h| Request::Hook(h)),
        _ => {
            let get = |n: u32| f.iter().find(|x| x.0 == n).map(|x| String::from_utf8_lossy(&x.2).into_owned()).unwrap_or_default();
            Some(Request::Configure { config: get(1), machine: get(2) })
        }
    }
}

#[cfg_attr(not(unix), allow(dead_code))]
pub const ANSWER_TRUE: [u8; 2] = [0x08, 0x01];

/// Record a hook for the probe: one JSON line appended to <state>/hooks.jsonl. The entropy is
/// read here, inside the hook, as I5 asks.
pub fn do_hook(state: &Path, moment: &str) -> std::io::Result<()> {
    let sample = if moment == "before-capture" { None } else { Some(sys::hex(&sys::entropy32()?)) };
    let line = json!({"moment": moment, "sample": sample, "mono": sys::mono()}).to_string() + "\n";
    std::fs::create_dir_all(state)?;
    let mut f = std::fs::OpenOptions::new().create(true).append(true).open(state.join("hooks.jsonl"))?;
    f.write_all(line.as_bytes())?;
    f.sync_all()
}

/// Config JSON may carry {"lineage": "..."}; it is written for the probe to pick up.
pub fn do_configure(state: &Path, config: &str) -> std::io::Result<()> {
    let v: Value = serde_json::from_str(config).unwrap_or(Value::Null);
    if let Some(l) = v.get("lineage").and_then(|l| l.as_str()) {
        std::fs::create_dir_all(state)?;
        let tmp = state.join("lineage.tmp");
        std::fs::write(&tmp, l)?;
        std::fs::rename(tmp, state.join("lineage"))?;
    }
    Ok(())
}

#[cfg_attr(not(unix), allow(dead_code))]
pub fn handle(state: &Path, body: &[u8]) -> Vec<u8> {
    let r = match classify(body) {
        Some(Request::Hook(m)) => do_hook(state, m),
        Some(Request::Configure { config, .. }) => do_configure(state, &config),
        None => Ok(()),
    };
    if let Err(e) = r {
        eprintln!("backsight guest-service: {e}");
    }
    ANSWER_TRUE.to_vec()
}

#[cfg(unix)]
pub fn serve(socket: &str, state: &Path) -> std::io::Result<()> {
    let _ = std::fs::remove_file(socket);
    let l = std::os::unix::net::UnixListener::bind(socket)?;
    for c in l.incoming() {
        let mut c = c?;
        let state = state.to_path_buf();
        std::thread::spawn(move || {
            if let Err(e) = crate::h2::serve_conn(&mut c, |b| handle(&state, b)) {
                eprintln!("backsight guest-service conn: {e}");
            }
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::h2::pb_string;

    #[test]
    fn classify_hooks_and_configure() {
        assert_eq!(classify(&[]), Some(Request::Hook("before-capture")));
        assert_eq!(classify(&[0x08, 0x01]), Some(Request::Hook("after-start-from-point")));
        assert_eq!(classify(&[0x08, 0x02]), Some(Request::Hook("after-wake")));
        assert_eq!(classify(&[0x08, 0x07]), None);
        let mut m = Vec::new();
        pb_string(&mut m, 1, r#"{"lineage":"L4"}"#);
        pb_string(&mut m, 2, "mch_1");
        assert_eq!(classify(&m), Some(Request::Configure { config: r#"{"lineage":"L4"}"#.into(), machine: "mch_1".into() }));
        // config empty, why = CONFIG_CHANGED: field 2 first, still a Configure
        let mut m2 = Vec::new();
        pb_string(&mut m2, 2, "mch_2");
        m2.extend_from_slice(&[0x18, 0x01]);
        assert!(matches!(classify(&m2), Some(Request::Configure { .. })));
    }

    #[test]
    fn configure_writes_lineage_file() {
        let d = std::env::temp_dir().join(format!("bks-test-{}", std::process::id()));
        do_configure(&d, r#"{"lineage":"L9"}"#).unwrap();
        assert_eq!(std::fs::read_to_string(d.join("lineage")).unwrap(), "L9");
        do_hook(&d, "before-capture").unwrap();
        let s = std::fs::read_to_string(d.join("hooks.jsonl")).unwrap();
        let v: Value = serde_json::from_str(s.lines().last().unwrap()).unwrap();
        assert_eq!(v["moment"], "before-capture");
        assert!(v["sample"].is_null());
        let _ = std::fs::remove_dir_all(d);
    }
}
