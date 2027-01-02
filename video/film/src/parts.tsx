import React from "react";
import { AbsoluteFill, OffthreadVideo, Sequence, interpolate, staticFile, useCurrentFrame } from "remotion";
import { C, FPS, H, INOUT, MONO, SANS, W, enter, ramp } from "./lib";

/** paper with a faint graticule that drifts 2 px/s, so no frame is ever frozen */
export const Paper: React.FC<{ dark?: boolean; children?: React.ReactNode }> = ({ dark, children }) => {
  const f = useCurrentFrame();
  const d = (f / FPS) * 2;
  const line = dark ? "rgba(232,234,237,.035)" : "rgba(22,24,27,.045)";
  return (
    <AbsoluteFill style={{ background: dark ? C.dPaper : C.paper }}>
      <AbsoluteFill style={{ backgroundImage: `linear-gradient(90deg,${line} 1px,transparent 1px),linear-gradient(${line} 1px,transparent 1px)`,
        backgroundSize: "48px 48px", backgroundPosition: `${d}px ${d * 0.5}px` }} />
      {children}
    </AbsoluteFill>
  );
};

/** provenance chip in the site's bracket style */
export const Chip: React.FC<{ x: number; y: number; at?: number; ph?: boolean; dark?: boolean; children: React.ReactNode }> =
  ({ x, y, at = 0, ph, dark, children }) => {
    const f = useCurrentFrame();
    const col = ph ? C.crit : dark ? C.dInk2 : C.ink2;
    return (
      <div style={{ position: "absolute", left: x, top: y, font: `500 22px ${MONO}`, letterSpacing: ".06em", textTransform: "uppercase",
        padding: "8px 14px", border: `1.5px ${ph ? "dashed" : "solid"} ${col}`, color: col,
        background: dark ? "rgba(15,17,20,.9)" : "rgba(246,246,243,.94)", ...enter(f, at) }}>[ {children} ]</div>
    );
  };

/** the sight line: a 1 px hairline with a graticule of ticks; `k` 0→1 draws it left to right */
export const Sight: React.FC<{ x: number; y: number; w: number; n?: number; k?: number; color?: string; vertical?: boolean }> =
  ({ x, y, w, n = 24, k = 1, color = C.ink, vertical }) => {
    const ticks = [];
    for (let i = 0; i <= n; i++) {
      const p = i / n;
      if (p > k) break;
      const long = i % 4 === 0;
      ticks.push(<div key={i} style={vertical
        ? { position: "absolute", top: p * w, left: long ? -7 : -4, height: 1, width: long ? 15 : 9, background: color }
        : { position: "absolute", left: p * w, top: long ? -7 : -4, width: 1, height: long ? 15 : 9, background: color }} />);
    }
    return (
      <div style={vertical ? { position: "absolute", left: x, top: y, width: 1, height: w * k, background: color }
        : { position: "absolute", left: x, top: y, height: 1, width: w * k, background: color }}>{ticks}</div>
    );
  };

/** a few words of kinetic type: rises from a mask, one word at a time */
export const Kinetic: React.FC<{ text: string; x: number; y: number; at: number; size?: number; color?: string; accent?: string[] }> =
  ({ text, x, y, at, size = 60, color = C.ink, accent = [] }) => {
    const f = useCurrentFrame();
    const words = text.split(" ");
    return (
      <div style={{ position: "absolute", left: x, top: y, font: `600 ${size}px/1.15 ${SANS}`, letterSpacing: "-0.02em", color, whiteSpace: "nowrap" }}>
        {words.map((w, i) => {
          const k = ramp(f, at + i * 0.09, 0.5);
          return (
            <span key={i} style={{ display: "inline-block", overflow: "hidden", verticalAlign: "bottom", marginRight: "0.26em" }}>
              <span style={{ display: "inline-block", transform: `translateY(${(1 - k) * 105}%)`, color: accent.includes(w) ? C.accent : undefined }}>{w}</span>
            </span>
          );
        })}
      </div>
    );
  };

/** the film's texture of life: content drifts 0.25 %/s toward the viewer, so a held frame is never frozen */
export const Drift: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{ transform: `scale(${1 + 0.0025 * (f / FPS)})`, transformOrigin: "50% 50%" }}>{children}</AbsoluteFill>;
};

export type Cam = { t: number; s: number; x: number; y: number };
/** interpolate a camera (scale s, focus x,y in source px) through keyframes, INOUT between them */
export const camAt = (cams: Cam[], t: number) => {
  if (t <= cams[0].t) return cams[0];
  for (let i = 0; i < cams.length - 1; i++) {
    const a = cams[i], b = cams[i + 1];
    if (t <= b.t) {
      const k = interpolate(t, [a.t, b.t], [0, 1], { easing: INOUT, extrapolateLeft: "clamp", extrapolateRight: "clamp" });
      return { t, s: a.s + (b.s - a.s) * k, x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k };
    }
  }
  return cams[cams.length - 1];
};
export const camStyle = (c: Cam): React.CSSProperties => ({
  position: "absolute", left: 0, top: 0, width: W, height: H, transformOrigin: "0 0",
  transform: `translate(${W / 2 - c.s * c.x}px, ${H / 2 - c.s * c.y}px) scale(${c.s})`,
});

/** a real capture, played through a camera. `segs`: jump cuts, each [sceneTime, videoTime]: from that scene time
 *  the video plays from that video time (a cut, never a speed change). */
export const Capture: React.FC<{ src: string; cams: Cam[]; segs: [number, number][]; dur: number; children?: React.ReactNode }> =
  ({ src, cams, segs, dur, children }) => {
    const f = useCurrentFrame();
    const c0 = camAt(cams, f / FPS);
    const c = { ...c0, s: c0.s * (1 + 0.0025 * (f / FPS)) };   // the same slow drift as <Drift>
    const blur = Math.min(2.5, Math.abs(camAt(cams, (f + 1) / FPS).s - c0.s) * 50);
    return (
      <AbsoluteFill style={{ overflow: "hidden", background: C.paper }}>
        <div style={{ ...camStyle(c), filter: blur > 0.3 ? `blur(${blur}px)` : undefined }}>
          {segs.map(([st, vt], i) => {
            const end = i + 1 < segs.length ? segs[i + 1][0] : dur;
            return (
              <Sequence key={i} from={Math.round(st * FPS)} durationInFrames={Math.max(1, Math.round((end - st) * FPS))} layout="none">
                <OffthreadVideo src={staticFile(src)} startFrom={Math.round(vt * FPS)} muted style={{ width: W, height: H }} />
              </Sequence>
            );
          })}
          {children}
        </div>
      </AbsoluteFill>
    );
  };
