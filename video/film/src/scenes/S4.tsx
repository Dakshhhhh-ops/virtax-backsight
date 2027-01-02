import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { C, F, FPS, at, ramp } from "../lib";
import { Capture, Chip } from "../parts";
import { Baseline } from "./Baseline";
import ev from "../data/S4b.events.json";

/** S4: the live Stage 1 table (pull-back reveal), the API baseline (unit tiles), then one violation opened in
 *  the live history viewer (cursor-led), ending on a push into the probe lanes for the match cut to S5. */
export const S4: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const a = at("s4a"), d = at("s4d"), e = at("s4e"), q = at("s4f"), g = at("s4g"), h = at("s4h"), i = at("s4i");
  const final = F.s1.final;
  const bStart = q.start - 0.35, vStart = i.start - 0.4;
  const E = (ev as any).events;
  const click = E.find((x: any) => x.type === "click");
  const insp = E.find((x: any) => x.type === "zoom");
  const v0 = Math.max(0, click.t - 1.6);       // the viewer take starts 1.6 s before the click
  const vs = (vt: number) => vt - v0;          // video time -> take time
  const vDur = dur - vStart;
  const tableCams = [
    { t: 0, s: 2.1, x: 730, y: 380 },           // one row's P squares
    { t: a.end + 0.3, s: 2.05, x: 760, y: 385 },
    { t: d.end, s: 1.0, x: 960, y: 540 },        // the whole table
  ];
  const cb = click.box, ib = insp.box;
  const viewCams = [
    { t: 0, s: 1.0, x: 960, y: 540 },
    { t: vs(click.t) - 0.3, s: 1.55, x: cb.x + cb.w / 2 - 200, y: cb.y + 80 },
    { t: vs(insp.t) + 0.2, s: 1.55, x: ib.x + ib.w / 2 - 200, y: ib.y + ib.h / 2 },
    { t: Math.max(vs(insp.t) + 0.5, vDur - 1.0), s: 1.55, x: ib.x + ib.w / 2 - 200, y: ib.y + ib.h / 2 },
    { t: Math.max(vDur, vs(insp.t) + 1.2), s: 2.3, x: 700, y: 465 },         // into the probe lanes: the match cut to S5's lanes
  ];
  return (
    <AbsoluteFill>
      <Sequence durationInFrames={Math.round((bStart + 0.4) * FPS)} layout="none">
        <Capture src="captures/S4a.mp4" cams={tableCams} segs={[[0, 1.0]]} dur={bStart + 0.4} />
        <Chip x={80} y={60} at={0.3} ph={!final}>{final ? "live site · results · stage 1" : "live site · stage 1 still running · placeholder until the last block lands"}</Chip>
      </Sequence>
      <Sequence from={Math.round(bStart * FPS)} durationInFrames={Math.round((vStart - bStart + 0.4) * FPS)} layout="none">
        <AbsoluteFill style={{ opacity: ramp(f, bStart, 0.35) }}>
          <Baseline q={q.start - bStart} l1={g.start - bStart} l2={h.start - bStart} />
        </AbsoluteFill>
      </Sequence>
      <Sequence from={Math.round(vStart * FPS)} layout="none">
        <AbsoluteFill style={{ opacity: ramp(f, vStart, 0.35) }}>
          <Capture src="captures/S4b.mp4" cams={viewCams} segs={[[0, v0]]} dur={vDur} />
          <Chip x={80} y={980} at={0.3} ph={!final}>live viewer · stage 1 trial · {F.viewer.S4b.row} {F.viewer.S4b.clause} on {F.viewer.S4b.release}, the release with the bug</Chip>
        </AbsoluteFill>
      </Sequence>
    </AbsoluteFill>
  );
};
