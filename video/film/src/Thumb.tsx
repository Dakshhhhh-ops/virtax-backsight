import React from "react";
import { AbsoluteFill, Freeze } from "remotion";
import { C, FPS, MONO, SANS, at, fontCss, sceneOf } from "./lib";
import { S5 } from "./scenes/S5";

/** YouTube thumbnail: the film's memorable shot (S5's nine aligned lanes) with the title on the sight line */
export const Thumb: React.FC = () => {
  const a = at("s5a");
  const b = at("s5b");
  const f = Math.round(Math.min(a.start + (a.end - a.start) * 0.6 + 2.2, b.start - 0.3) * FPS);  // lanes aligned and lit
  return (
    <AbsoluteFill style={{ background: C.paper }}>
      <style>{fontCss}</style>
      <AbsoluteFill style={{ opacity: 0.9, transform: "translateX(620px)" }}>
        <Freeze frame={f}><S5 dur={sceneOf("S5").duration} /></Freeze>
      </AbsoluteFill>
      <AbsoluteFill style={{ background: "linear-gradient(90deg, rgba(246,246,243,1) 0%, rgba(246,246,243,.96) 55%, rgba(246,246,243,0) 72%)" }} />
      <div style={{ position: "absolute", left: 100, top: 250, font: `600 170px/1 ${SANS}`, letterSpacing: "-0.04em", color: C.ink }}>Backsight</div>
      <div style={{ position: "absolute", left: 104, top: 450, width: 1000, height: 2, background: C.ink }} />
      <div style={{ position: "absolute", left: 104, top: 490, font: `600 64px/1.15 ${SANS}`, color: C.ink, width: 1000 }}>
        virtax said <span style={{ color: C.crit }}>fixed</span>.<br />The guest disagreed.</div>
      <div style={{ position: "absolute", left: 104, top: 720, font: `500 34px ${MONO}`, color: C.accent }}>a test oracle for virtax</div>
    </AbsoluteFill>
  );
};
