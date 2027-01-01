import React from "react";
import { useCurrentFrame } from "remotion";
import { C, F, MONO, SANS, enter, ramp } from "../lib";
import { Chip, Kinetic, Paper } from "../parts";

/** S4 part: "why not just check the API?" One tile per flagged calibration trial on the release with the bug
 *  (results/tables/baseline.md), grouped by bug. Tiles fill in order; a silent trial (every virtax API answer ok,
 *  Backsight flagged anyway) fills accent blue, a trial where the API also reported an error fills grey. */
export const Baseline: React.FC<{ q: number; l1: number; l2: number }> = ({ q, l1, l2 }) => {
  const f = useCurrentFrame();
  const B = F.baseline;
  const cols = B.rows as any[];
  const tile = 44, gap = 10, colW = 180, x0 = 560, yBase = 860;
  let n = 0;
  const fillAt = (i: number) => l1 + 0.2 + i * 0.045;
  const silentSoFar = (upto: number) => {
    let s = 0, k = 0;
    for (const r of cols) for (let j = 0; j < r.flagged; j++, k++) if (k < upto && j < r.silent) s++;
    return s;
  };
  const shown = Math.max(0, Math.min(B.flagged, Math.floor((f / 30 - l1 - 0.2) / 0.045) + 1));
  return (
    <Paper>
      <Kinetic text="Why not just check the API?" x={120} y={90} at={q} size={64} accent={["API?"]} />
      <Chip x={120} y={190} at={q + 0.4}>results/tables/baseline.md · calibration, release with the bug</Chip>
      {cols.map((r, ci) => {
        const x = x0 + ci * colW;
        const allSilent = r.silent === r.flagged;
        const box = ramp(f, l2 + 0.3 + ci * 0.08, 0.3) * (allSilent ? 1 : 0);
        return (
          <div key={ci}>
            {Array.from({ length: r.flagged }, (_, j) => {
              const i = n++;
              const k = ramp(f, fillAt(i), 0.15);
              const silent = j < r.silent;
              const rowI = Math.floor(j / 2), colI = j % 2;
              return (
                <div key={j} style={{ position: "absolute", left: x + colI * (tile + gap), top: yBase - (rowI + 1) * (tile + gap),
                  width: tile, height: tile, border: `1px solid ${C.rule2}`,
                  background: k > 0 ? (silent ? C.accent : C.ink3) : "transparent", opacity: k > 0 ? 0.35 + 0.65 * k : 1 }} />
              );
            })}
            <div style={{ position: "absolute", left: x - 14, top: yBase - 5 * (tile + gap) - 16, width: 2 * tile + gap + 28, height: 5 * (tile + gap) + 80,
              border: `2px solid ${C.accent}`, opacity: box }} />
            <div style={{ position: "absolute", left: x, top: yBase + 14, font: `500 24px ${MONO}`, color: C.ink, ...enter(f, q + 0.3 + ci * 0.05) }}>{r.row}</div>
            <div style={{ position: "absolute", left: x, top: yBase + 46, font: `400 20px ${MONO}`, color: C.ink2, ...enter(f, q + 0.3 + ci * 0.05) }}>{r.clause}</div>
          </div>
        );
      })}
      <div style={{ position: "absolute", left: 120, top: 330, ...enter(f, l1) }}>
        <div style={{ font: `600 110px ${MONO}`, color: C.accent, lineHeight: 1 }}>{silentSoFar(shown)}</div>
        <div style={{ font: `500 34px ${MONO}`, color: C.ink, marginTop: 8 }}>of {B.flagged}</div>
        <div style={{ font: `400 22px/1.45 ${MONO}`, color: C.ink2, marginTop: 14, width: 230 }}>flagged trials where every API answer was ok</div>
      </div>
      <div style={{ position: "absolute", left: 120, top: 700, font: `400 20px/1.8 ${MONO}`, color: C.ink2, ...enter(f, l1 + 0.6) }}>
        <div><span style={{ display: "inline-block", width: 18, height: 18, background: C.accent, marginRight: 12, verticalAlign: -3 }} />API said ok</div>
        <div><span style={{ display: "inline-block", width: 18, height: 18, background: C.ink3, marginRight: 12, verticalAlign: -3 }} />API reported an error</div>
      </div>
      <div style={{ position: "absolute", left: 1360, top: 250, font: `600 40px/1.2 ${SANS}`, width: 480, ...enter(f, l2 + 0.5) }}>
        <span style={{ color: C.accent }}>{B.bugs_all_silent} of {B.bugs_flagged}</span> bugs: silent every time</div>
    </Paper>
  );
};
