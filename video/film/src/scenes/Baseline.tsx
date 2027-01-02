import React from "react";
import { useCurrentFrame } from "remotion";
import { C, F, MONO, SANS, enter, ramp } from "../lib";
import { Chip, Drift, Kinetic, Paper } from "../parts";

/** S4 part: "why not just check the API?" One tile per flagged calibration trial on the release with the bug
 *  (results/tables/baseline.md), one column per bug. Tiles fill in order; a silent trial (every virtax API answer ok,
 *  Backsight flagged anyway) fills accent blue, a trial where the API also reported an error fills grey. */
export const Baseline: React.FC<{ q: number; l1: number; l2: number }> = ({ q, l1, l2 }) => {
  const f = useCurrentFrame();
  const B = F.baseline;
  // one column per bug: its calibration trials and its Stage 1 P arm together (both on the release with the bug)
  const cols: { row: string; clause: string; flagged: number; silent: number }[] = [];
  for (const r of B.rows as any[]) {
    const c = cols.find((x) => x.row === r.row);
    if (c) { c.flagged += r.flagged; c.silent += r.silent; } else cols.push({ row: r.row, clause: r.clause, flagged: r.flagged, silent: r.silent });
  }
  const tile = 22, gap = 5, per = 5, colW = 182, x0 = 540, yBase = 820;
  let n = 0;
  const step = Math.min(0.02, (l2 - l1 - 0.6) / B.flagged);   // every tile filled before the second line
  const fillAt = (i: number) => l1 + 0.2 + i * step;
  const shown = Math.max(0, Math.min(B.flagged, Math.floor((f / 30 - l1 - 0.2) / step) + 1));
  const silentSoFar = (upto: number) => {
    let s = 0, k = 0;
    for (const r of cols) for (let j = 0; j < r.flagged; j++, k++) if (k < upto && j < r.silent) s++;
    return s;
  };
  const rowsMax = Math.max(...cols.map((c) => Math.ceil(c.flagged / per)));
  return (
    <Paper><Drift>
      <Kinetic text="Why not just check the API?" x={120} y={90} at={q} size={64} accent={["API?"]} />
      <Chip x={120} y={190} at={q + 0.4}>results/tables/baseline.md · calibration + stage 1, releases with the bug</Chip>
      {cols.map((r, ci) => {
        const x = x0 + ci * colW;
        const box = ramp(f, l2 + 0.3, 0.3) * (r.row === B.hero.row ? 1 : 0);
        const hgt = rowsMax * (tile + gap);
        return (
          <div key={ci}>
            {Array.from({ length: r.flagged }, (_, j) => {
              const i = n++;
              const k = ramp(f, fillAt(i), 0.12);
              const silent = j < r.silent;
              const rowI = Math.floor(j / per), colI = j % per;
              return (
                <div key={j} style={{ position: "absolute", left: x + colI * (tile + gap), top: yBase - (rowI + 1) * (tile + gap),
                  width: tile, height: tile, border: `1px solid ${C.rule2}`,
                  background: k > 0 ? (silent ? C.accent : C.ink3) : "transparent", opacity: k > 0 ? 0.35 + 0.65 * k : 1 }} />
              );
            })}
            <div style={{ position: "absolute", left: x - 12, top: yBase - hgt - 14, width: per * (tile + gap) + 19, height: hgt + 110,
              border: `2px solid ${C.accent}`, opacity: box }} />
            <div style={{ position: "absolute", left: x, top: yBase + 12, font: `500 26px ${MONO}`, color: C.ink, ...enter(f, q + 0.3 + ci * 0.05) }}>{r.row}</div>
            <div style={{ position: "absolute", left: x, top: yBase + 46, font: `400 22px ${MONO}`, color: C.ink2, ...enter(f, q + 0.3 + ci * 0.05) }}>{r.clause} · {r.flagged}</div>
          </div>
        );
      })}
      <div style={{ position: "absolute", left: 120, top: 330, ...enter(f, l1) }}>
        <div style={{ font: `600 110px ${MONO}`, color: C.accent, lineHeight: 1 }}>{silentSoFar(shown)}</div>
        <div style={{ font: `500 34px ${MONO}`, color: C.ink, marginTop: 8 }}>of {shown}</div>
        <div style={{ font: `400 24px/1.45 ${MONO}`, color: C.ink2, marginTop: 14, width: 330 }}>flagged trials where every API answer was ok</div>
      </div>
      <div style={{ position: "absolute", left: 120, top: 700, font: `400 24px/1.8 ${MONO}`, color: C.ink2, ...enter(f, l1 + 0.6) }}>
        <div><span style={{ display: "inline-block", width: 20, height: 20, background: C.accent, marginRight: 12, verticalAlign: -3 }} />API said ok</div>
        <div><span style={{ display: "inline-block", width: 20, height: 20, background: C.ink3, marginRight: 12, verticalAlign: -3 }} />API reported an error</div>
      </div>
      <div style={{ position: "absolute", left: 540, top: 262, font: `600 40px/1.2 ${SANS}`, ...enter(f, l2 + 0.5) }}>
        <span style={{ color: C.accent }}>{B.hero.row}</span>, stage 1: flagged {B.hero.flagged}/{B.hero.valid}, API errors {B.hero.api_error}</div>
      <div style={{ position: "absolute", left: 120, top: 960, font: `400 24px ${MONO}`, color: C.ink2, ...enter(f, l2 + 1.2) }}>
        Without {B.wo_row}, whose fixed release fires too: {B.wo_silent} of {B.wo_flagged} flagged trials silent.</div>
    </Drift></Paper>
  );
};
