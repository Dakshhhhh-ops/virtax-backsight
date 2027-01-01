import React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { C, F, FPS, MONO, SANS, at, enter, ramp } from "../lib";
import { Capture, Chip, Paper, Sight } from "../parts";
import ev from "../data/S6.events.json";

/** S6: the public repository (Fork), its Actions (campaign), then the end card held on the sight line. */
export const S6: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const a = at("s6a"), b = at("s6b");
  const E = (ev as any).events;
  const fork = E.find((x: any) => x.type === "zoom").box;
  const actionsV = E.filter((x: any) => x.type === "eval")[1].t + 0.6;   // the Actions page is loaded
  const toActions = b.start + 0.2;                                        // scene time of the cut to Actions
  const endAt = b.end + 0.5;
  const cams = [
    { t: 0, s: 1.0, x: 960, y: 540 },
    { t: a.start + 1.2, s: 1.0, x: 960, y: 540 },
    { t: toActions - 0.2, s: 1.5, x: fork.x + fork.w / 2 - 250, y: fork.y + 120 },
    { t: toActions, s: 1.6, x: 420, y: 300 },        // Actions: the workflow list, campaign first
    { t: endAt, s: 1.75, x: 380, y: 280 },
  ];
  const k = ramp(f, endAt, 0.6);
  return (
    <AbsoluteFill>
      <Sequence durationInFrames={Math.round((endAt + 0.6) * FPS)} layout="none">
        <Capture src="captures/S6.mp4" cams={cams} segs={[[0, 1.0], [toActions, actionsV]]} dur={endAt + 0.6}>
          {/* highlight boxes sit in page coordinates, inside the camera */}
          <div style={{ position: "absolute", left: fork.x - 8, top: fork.y - 8, width: fork.w + 16, height: fork.h + 16,
            border: `3px solid ${C.accent}`, opacity: f / FPS < toActions ? ramp(f, a.start + 2.4, 0.3) : 0 }} />
          <div style={{ position: "absolute", left: 18, top: 212, width: 150, height: 34, border: `3px solid ${C.accent}`,
            opacity: f / FPS >= toActions ? ramp(f, toActions + 0.5, 0.3) : 0 }} />
        </Capture>
        <Chip x={80} y={980} at={0.3}>github.com · public repository · no sign-in</Chip>
      </Sequence>
      {f / FPS >= endAt && (
        <AbsoluteFill style={{ clipPath: `inset(${(1 - k) * 540}px 0 ${(1 - k) * 540}px 0)` }}>
          <Paper>
            <div style={{ position: "absolute", left: 160, top: 330, font: `600 140px ${SANS}`, letterSpacing: "-0.035em", color: C.ink, ...enter(f, endAt + 0.3, 0.6) }}>Backsight</div>
            <Sight x={165} y={520} w={1590} n={60} k={ramp(f, endAt + 0.2, 0.9)} />
            <div style={{ position: "absolute", left: 165, top: 570, font: `500 46px ${SANS}`, color: C.ink, ...enter(f, endAt + 0.7, 0.6) }}>Fork it. Run it free on GitHub runners.</div>
            <div style={{ position: "absolute", left: 165, top: 700, font: `500 38px ${MONO}`, color: C.accent, ...enter(f, endAt + 1.0, 0.6) }}>github.com/Dakshhhhh-ops/virtax-backsight</div>
            <div style={{ position: "absolute", left: 165, top: 765, font: `400 28px ${MONO}`, color: C.ink2, ...enter(f, endAt + 1.2, 0.6) }}>dakshhhhh-ops.github.io/virtax-backsight</div>
          </Paper>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
