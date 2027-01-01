import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { C, F, FPS, INOUT, MONO, SANS, at, enter, lerp, ramp, short } from "../lib";
import { Chip, Kinetic, Paper } from "../parts";

/** S5 (a): nine lanes of real entropy_draw records, the source and its copies from the opening trial. Each lane
 *  starts at its own place in its own sequence; on "the same random numbers" the lanes slide until the one value
 *  every lane drew sits in a single column. (b): the calibration ledger, each number counting in as it is said. */
export const S5: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const t = f / FPS;
  const R = F.replay, L = F.changelog;
  const a = at("s5a"), b = at("s5b"), c = at("s5c"), d = at("s5d");
  const hot = R.i5_shared_samples[0];
  const alignAt = a.start + (a.end - a.start) * 0.35;
  const k = ramp(f, alignAt, 1.1, INOUT);
  const ledgerAt = b.start + 0.2;
  const out = ramp(f, ledgerAt, 0.6);       // the lanes give way to the ledger
  const colX = 900;
  const lanes = R.i5_lanes.map((l: any, i: number) => {
    const y = 160 + i * 84;
    const kHot = l.draws.findIndex((x: any) => x.sample === hot);
    // before alignment: each lane offset by where its shared draw sits in its own seq (seq spread, real values)
    const seq0 = R.i5_lanes[0].draws[0].seq;
    const spread = (l.draws[kHot].seq - seq0) * 46 + (i % 3) * 38 - 60;
    const shift = lerp(spread, 0, k);
    return (
      <div key={i} style={{ position: "absolute", left: 0, top: y, width: "100%", ...enter(f, 0.15 + i * 0.07) }}>
        <div style={{ position: "absolute", left: 100, top: 8, font: `400 24px ${MONO}`, color: l.source ? C.ink : C.ink2 }}>
          {l.source ? "source" : "copy  "}  {short(l.machine)}</div>
        {l.draws.map((x: any, j: number) => {
          const on = x.sample === hot;
          const lit = on ? ramp(f, alignAt + 0.9 + i * 0.05, 0.3) : 0;
          return (
            <div key={j} style={{ position: "absolute", left: colX + (j - kHot) * 196 + shift, top: 0, font: `500 26px ${MONO}`,
              padding: "8px 12px", whiteSpace: "nowrap", border: `1px solid ${lit ? C.accent : C.rule2}`,
              background: lit ? C.accent : "#fff", color: lit ? "#fff" : C.ink2 }}>{x.sample.slice(0, 8)}…</div>
          );
        })}
      </div>
    );
  });
  const led: [string, string, number][] = [
    [`${L.i5_copies_shared} of ${L.i5_copies_total}`, "copies shared draws with their source", b.start + 0.5],
    [L.i5_trials, "trials", b.start + (b.end - b.start) * 0.7],
    [L.i5_run_len, "draws in a row, each equal to the source's", c.start + 0.2],
    [L.i5_after_ack, "arrived after virtax said the copy was running", d.start + 0.3],
  ];
  // count the first number of each entry up as it lands
  const count = (s: string, t0: number) => {
    const m = s.match(/^(\d+)/);
    if (!m) return s;
    const n = Math.round(+m[1] * ramp(f, t0, 0.8));
    return s.replace(/^\d+/, String(n));
  };
  return (
    <Paper>
      <AbsoluteFill style={{ opacity: 1 - out, transform: `translateX(${-out * 80}px)` }}>
        <Chip x={100} y={60} at={0.2}>run {R.run} · entropy_draw records · the source and its copies</Chip>
        <div style={{ position: "absolute", left: colX + 60, top: 130, width: 1, height: 790 * ramp(f, alignAt + 0.6, 0.6), background: C.accent }} />
        {lanes}
        <Kinetic text="Nine machines. One random value." x={100} y={948} at={alignAt + 1.3} size={54} />
      </AbsoluteFill>
      {t > ledgerAt && (
        <AbsoluteFill style={{ opacity: out }}>
          <Chip x={120} y={50} at={ledgerAt + 0.2}>calibration review · prereg/CHANGELOG.md</Chip>
          {led.map(([n, txt, t0], i) => (
            <div key={i} style={{ position: "absolute", left: 120, top: 140 + i * 190, ...enter(f, t0) }}>
              <div style={{ font: `600 84px ${MONO}`, color: i === 0 ? C.accent : C.ink }}>{count(n, t0)}</div>
              <div style={{ font: `400 26px ${MONO}`, color: C.ink2, marginTop: 4 }}>{txt}</div>
            </div>
          ))}
          <div style={{ position: "absolute", left: 1000, top: 110, width: 1, height: 860 * ramp(f, ledgerAt + 0.3, 0.8), background: C.rule2 }} />
          {/* the viewer's table view of one shared pair goes here once the #3073 sample is on the live site */}
          <div style={{ position: "absolute", left: 1070, top: 250, width: 740, padding: 40, border: `2px dashed ${C.crit}`, ...enter(f, ledgerAt + 0.8) }}>
            <div style={{ font: `500 22px ${MONO}`, color: C.crit, letterSpacing: ".08em" }}>PLACEHOLDER</div>
            <div style={{ font: `600 34px/1.3 ${SANS}`, marginTop: 14 }}>History viewer, table view: the copy's draw beside the source's, same sample, own seq.</div>
            <div style={{ font: `400 22px/1.5 ${MONO}`, color: C.ink2, marginTop: 18 }}>Captured once the #3073 calibration sample is on the live viewer.</div>
          </div>
        </AbsoluteFill>
      )}
    </Paper>
  );
};
