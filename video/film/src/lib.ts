import { Easing, interpolate, staticFile } from "remotion";
import facts from "./data/facts.json";
import timeline from "./data/timeline.json";

export const FPS = 30;
export const W = 1920, H = 1080;
export const F = facts as any;
export const TL = timeline as { duration: number; scenes: { id: string; start: number; duration: number }[];
  lines: { id: string; scene: string; start: number; end: number; caption: string }[] };

// the film's one motion language: OUT for entrances and camera, INOUT for long moves
export const OUT = Easing.bezier(0.16, 1, 0.3, 1);
export const INOUT = Easing.bezier(0.65, 0, 0.35, 1);

export const C = {
  paper: "#f6f6f3", panel: "#ffffff", sunk: "#efefeb", ink: "#16181b", ink2: "#555a61", ink3: "#767b82",
  rule: "#e1e1dc", rule2: "#c4c5bf", accent: "#1f64c8", crit: "#c8282b", ok: "#0b7a23",
  driver: "#257de0", probe: "#f47230", event: "#00b894", nemesis: "#f2a600", harness: "#8a8f96",
  dPaper: "#0f1114", dInk: "#e8eaed", dInk2: "#a3a9b1", dInk3: "#868d96", dCrit: "#f26464", dAccent: "#5ea2f7",
};
export const SANS = "Geist, system-ui, sans-serif";
export const MONO = "GeistMono, ui-monospace, monospace";
export const fontCss = `@font-face{font-family:Geist;src:url(${staticFile("fonts/geist.woff2")}) format("woff2");font-weight:100 900}
@font-face{font-family:GeistMono;src:url(${staticFile("fonts/geist-mono.woff2")}) format("woff2");font-weight:100 900}`;

/** seconds of a narration line relative to its scene's start */
export const sceneOf = (id: string) => TL.scenes.find((s) => s.id === id)!;
export const at = (lineId: string) => {
  const l = TL.lines.find((x) => x.id === lineId);
  if (!l) throw new Error("no line " + lineId);
  const s = sceneOf(l.scene);
  return { start: l.start - s.start, end: l.end - s.start };
};

/** 0→1 from t0 to t0+dur seconds (frame f), OUT eased, clamped */
export const ramp = (f: number, t0: number, dur = 0.6, ease = OUT) =>
  interpolate(f / FPS, [t0, t0 + dur], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
export const lerp = (a: number, b: number, k: number) => a + (b - a) * k;
/** the film's one entrance: 12 px rise + fade */
export const enter = (f: number, t0: number, dur = 0.3) => {
  const k = ramp(f, t0, dur);
  return { opacity: k, transform: `translateY(${(1 - k) * 12}px)` };
};
export const short = (id: string) => id.replace(/^(\w{3}_)\w+(\w{4})$/, "$1…$2");
