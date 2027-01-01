import React from "react";
import { AbsoluteFill, Audio, Sequence, staticFile, useCurrentFrame } from "remotion";
import { C, FPS, H, TL, W, fontCss, ramp } from "./lib";
import { Sight } from "./parts";
import { S1 } from "./scenes/S1";
import { S2 } from "./scenes/S2";
import { S3 } from "./scenes/S3";
import { S4 } from "./scenes/S4";
import { S5 } from "./scenes/S5";
import { S6 } from "./scenes/S6";

export const total = TL.duration;
const SCENES: Record<string, React.FC<{ dur: number }>> = { S1, S2, S3, S4, S5, S6 };
// the signature transition, at the three section changes only; the other cuts are a cut on action (S2→S3)
// and a match cut (S4→S5)
const SIGHT = new Set(["S2", "S4", "S6"]);  // scenes entered through the sight line
const OVER = 0.6;                          // the outgoing scene keeps playing under the sweep

/** the sight line: draws across the outgoing frame (0.5 s), then sweeps up, revealing the next scene below it */
const SightSweep: React.FC<{ dark: boolean }> = ({ dark }) => {
  const f = useCurrentFrame();
  const draw = ramp(f, 0, 0.5);
  const up = ramp(f, 0.5, OVER);
  const y = H / 2 - up * (H / 2);
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <Sight x={0} y={y} w={W} n={64} k={draw} color={dark && up < 0.5 ? C.dInk2 : C.ink} />
    </AbsoluteFill>
  );
};

/** the incoming scene, visible only below the sweeping line */
const Reveal: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const f = useCurrentFrame();
  const y = H / 2 - ramp(f, 0, OVER) * (H / 2);
  return <AbsoluteFill style={{ clipPath: `inset(${y}px 0 0 0)` }}>{children}</AbsoluteFill>;
};

export const Film: React.FC = () => {
  const sc = TL.scenes;
  return (
    <AbsoluteFill style={{ background: C.paper }}>
      <style>{fontCss}</style>
      {sc.map((s, i) => {
        const Comp = SCENES[s.id];
        const next = sc[i + 1];
        const extra = next && SIGHT.has(next.id) ? OVER : 0;
        const from = Math.round(s.start * FPS), len = Math.round((s.duration + extra) * FPS);
        const body = <Comp dur={s.duration + extra} />;
        return (
          <Sequence key={s.id} from={from} durationInFrames={len} name={s.id}>
            {SIGHT.has(s.id) ? <Reveal>{body}</Reveal> : body}
          </Sequence>
        );
      })}
      {sc.slice(1).filter((s) => SIGHT.has(s.id)).map((s) => (
        <Sequence key={"t" + s.id} from={Math.round((s.start - 0.5) * FPS)} durationInFrames={Math.round((0.5 + OVER) * FPS)} name={"sight " + s.id}>
          <SightSweep dark={s.id === "S2"} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
