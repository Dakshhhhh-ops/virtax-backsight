import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { C, F, FPS, MONO, SANS, at, enter, ramp } from "../lib";
import { Capture, Chip, Paper } from "../parts";

const SRC: Record<string, string> = { driver: C.driver, event: C.event, probe: C.probe, nemesis: C.nemesis, harness: C.harness };

/** the same trial's real records streaming by, each with its source colour (the site's source colours) */
const Stream: React.FC<{ panelAt: number }> = ({ panelAt }) => {
  const f = useCurrentFrame();
  const t = f / FPS;
  const recs: string[] = F.replay.stream;
  const lh = 46, y = 140 - t * 70; // constant scroll, 70 px/s
  const panel = ramp(f, panelAt, 0.6);
  return (
    <Paper>
      <div style={{ position: "absolute", left: 110, top: y, font: `400 22px ${MONO}`, whiteSpace: "nowrap" }}>
        {recs.map((r, i) => {
          const src = JSON.parse(r).src;
          return (
            <div key={i} style={{ height: lh, display: "flex", alignItems: "center" }}>
              <span style={{ width: 10, height: 26, background: SRC[src] || C.ink3, marginRight: 18 }} />
              <span style={{ color: SRC[src] || C.ink3, width: 120, display: "inline-block" }}>{src}</span>
              <span style={{ color: C.ink }}>{r.length > 118 ? r.slice(0, 117) + "…" : r}</span>
            </div>
          );
        })}
      </div>
      <div style={{ position: "absolute", left: 0, right: 0, top: 0, height: 120, background: `linear-gradient(${C.paper} 70%, rgba(246,246,243,0))` }} />
      <Chip x={110} y={50} at={0.1}>run {F.replay.run} · history records, in recorder order</Chip>
      <div style={{ position: "absolute", top: 0, bottom: 0, right: 0, width: 640, background: C.ink, transform: `translateX(${(1 - panel) * 640}px)`, padding: "150px 70px" }}>
        <div style={{ font: `500 22px ${MONO}`, color: C.dInk2, letterSpacing: ".08em", ...enter(f, panelAt + 0.3) }}>CHECKER</div>
        <div style={{ font: `600 60px/1.12 ${SANS}`, color: C.paper, marginTop: 26, ...enter(f, panelAt + 0.45) }}>Reads the history offline.</div>
        <div style={{ font: `600 60px/1.12 ${SANS}`, color: C.dAccent, marginTop: 26, ...enter(f, panelAt + 1.4) }}>Never calls virtax.</div>
      </div>
    </Paper>
  );
};

/** S2: the site's own pipeline figure, tracked laterally along the data flow; then the records themselves. */
export const S2: React.FC<{ dur: number }> = ({ dur }) => {
  const a = at("s2a"), b = at("s2b"), c = at("s2c"), d = at("s2d"), e = at("s2e");
  const cut = d.start - 0.15;
  const cams = [
    { t: 0, s: 1.45, x: 960, y: 400 },
    { t: b.start, s: 1.5, x: 960, y: 420 },
    { t: b.start + 0.9, s: 1.9, x: 470, y: 470 },      // the four sources
    { t: c.start + 1.4, s: 1.9, x: 700, y: 470 },      // into the recorder
    { t: cut, s: 1.9, x: 1120, y: 470 },               // history, checker
  ];
  return (
    <AbsoluteFill>
      <Sequence durationInFrames={Math.round(cut * FPS)} layout="none">
        <Capture src="captures/S2a.mp4" cams={cams} segs={[[0, 1.0]]} dur={cut} />
        <Chip x={80} y={990} at={0.3}>live site · overview · fig. 2</Chip>
      </Sequence>
      <Sequence from={Math.round(cut * FPS)} layout="none">
        <Stream panelAt={e.start - cut - 0.3} />
      </Sequence>
    </AbsoluteFill>
  );
};
