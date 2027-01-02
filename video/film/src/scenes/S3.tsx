import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { C, F, FPS, MONO, at, enter, ramp } from "../lib";
import { Capture, Chip, Kinetic, Sight } from "../parts";
import ev from "../data/S3.events.json";

/** S3: the live "Run it yourself" page runs the mutation test in the browser. Real time; one jump cut over the
 *  wait (labelled with its real length), then a punch-in on the result line and the two counts. */
export const S3: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const t = f / FPS;
  const E = (ev as any).events;
  const click = E.find((e: any) => e.type === "click").t;
  const done = E.find((e: any) => e.type === "zoom").t;         // the result line is on screen
  const a = at("s3a"), d = at("s3d"), e = at("s3e");
  const v0 = Math.max(0, click - 2.2);                          // start 2.2 s before the click
  const cutAt = e.start - 0.9;                                  // scene time of the jump cut
  const vCut = done - 0.5;                                      // video time after the cut
  const skipped = vCut - (v0 + cutAt);
  const M = F.mutation;
  const cams = [
    { t: 0, s: 1.3, x: 820, y: 470 },
    { t: cutAt - 0.01, s: 1.42, x: 820, y: 500 },               // a slow drift while it runs
    { t: cutAt, s: 1.3, x: 820, y: 520 },
    { t: cutAt + 0.6, s: 1.3, x: 820, y: 520 },
    { t: cutAt + 1.2, s: 1.75, x: 760, y: 480 },                // punch-in on the result line, heading clear of the chip
  ];
  const countK = ramp(f, e.start + 0.2, 1.2);
  return (
    <AbsoluteFill>
      <Capture src="captures/S3.mp4" cams={cams} segs={[[0, v0], [cutAt, vCut]]} dur={dur} />
      <Chip x={80} y={90} at={0.2}>live site · run it yourself · real time</Chip>
      {t >= cutAt && t < cutAt + 4 && (
        <Chip x={80} y={150} at={cutAt}>cut · {Math.round(skipped)} s of the real run, python download included</Chip>
      )}
      <div style={{ opacity: 1 - ramp(f, d.start, 0.4) }}>
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 210, background: `linear-gradient(rgba(246,246,243,0), ${C.paper} 35%)` }} />
        <Kinetic text="Tested before trusted." x={80} y={930} at={a.start + 0.2} size={62} />
      </div>
      {t > e.start - 0.2 && (
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 300, background: C.paper, borderTop: `1px solid ${C.rule2}`, ...enter(f, e.start - 0.2) }}>
          <Sight x={120} y={46} w={1680} n={48} k={ramp(f, e.start, 0.6)} />
          <div style={{ position: "absolute", left: 120, top: 80, font: `600 96px ${MONO}`, color: C.ok }}>
            {Math.round(M.killing_caught * countK)}/{M.killing_applied}</div>
          <div style={{ position: "absolute", left: 124, top: 200, font: `400 26px ${MONO}`, color: C.ink2 }}>
            killing mutants caught under their own clause · {M.killing_classes} classes</div>
          <div style={{ position: "absolute", left: 1060, top: 80, font: `600 96px ${MONO}`, color: C.ink, ...enter(f, e.start + (e.end - e.start) * 0.55) }}>
            {M.equiv_flagged}/{M.equiv_applied}</div>
          <div style={{ position: "absolute", left: 1064, top: 200, font: `400 26px ${MONO}`, color: C.ink2, ...enter(f, e.start + (e.end - e.start) * 0.55) }}>
            legal variants flagged · {M.equiv_classes} classes</div>
        </div>
      )}
    </AbsoluteFill>
  );
};
