import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { C, F, FPS, MONO, at, enter, ramp, short, lerp } from "../lib";
import { Chip, Kinetic, Paper, Sight } from "../parts";

/** S1: a faithful replay of the recorded history of run 53165732850: the capture, the copies' start acks at
 *  their real relative times, then one copy's clock records one per second, then the checker's line. */
export const S1: React.FC = () => {
  const f = useCurrentFrame();
  const t = f / FPS;
  const R = F.replay;
  const t0 = R.ops.find((o: any) => o.op === "capture").t_req;
  const ops = R.ops.filter((o: any) => o.op !== "create");
  const a = at("s1a"), b = at("s1b"), c = at("s1c");
  // driver acks replay at their recorded spacing (seconds after the capture request), starting at 0.6 s
  const ackT0 = ops[0].t_ack - t0;
  const opAt = (o: any) => 0.6 + (o.t_ack - t0 - ackT0);
  const settledAt = Math.max(opAt(ops[ops.length - 1]) + 0.8, b.start - 0.6);
  // the copy's clock records at their recorded cadence (one per second), as many as fit before the checker line
  const clkAt = (i: number) => b.start + 0.3 + i;
  const clocks = R.clock_after_settle.slice(0, 6).filter((_: any, i: number) => clkAt(i) < c.start - 0.6);
  const checkAt = c.start - 0.5;
  const push = lerp(1, 1.035, t / 15);
  const gaugeK = ramp(f, b.start + 1.2, 0.6);
  const off = R.worst_offset_s;
  const gx = 1830 - (540 * off) / 0.35;
  const row = (key: string, show: number, body: React.ReactNode, style: React.CSSProperties = {}) =>
    t < show ? null : <div key={key} style={{ opacity: ramp(f, show, 0.15), ...style }}>{body}</div>;
  const dim = { color: C.dInk3 };
  return (
    <Paper dark>
      <AbsoluteFill style={{ transform: `scale(${push})`, transformOrigin: "30% 45%" }}>
        <div style={{ position: "absolute", left: 80, top: 150, font: `400 21px/1.55 ${MONO}`, whiteSpace: "pre", color: C.dInk2 }}>
          {row("h", 0.2, <span style={{ color: C.dInk }}>history {R.seed}.jsonl.gz · row #{R.row} · virtax {R.release}</span>)}
          <br />
          {ops.map((o: any, i: number) => row("o" + i, opAt(o), <>
            <span style={dim}>{(o.t_ack - t0).toFixed(3).padStart(7)}</span>  <span style={{ color: C.dAccent }}>driver</span>  {o.op === "capture"
              ? `capture           ${short(o.machine)}    -> ${short(o.point)}` : `start_from_point  ${short(o.machine)} ${o.lineage} <- ${short(o.point)}`}  <span style={{ color: "#3fb950" }}>ok</span></>))}
          {row("s", settledAt, <span style={dim}>    ...  settled; the 10 s check window opens</span>)}
          {clocks.map(([ct, d]: [number, number], i: number) => row("c" + i, clkAt(i), <>
            <span style={dim}>{("+" + ct.toFixed(1)).padStart(7)}</span>  <span style={{ color: C.probe }}>probe </span>  clock {short(R.machine)} {R.lineage}  guest real - host receive <b style={{ color: C.dInk }}>{d.toFixed(6)} s</b></>))}
          {row("k", checkAt, <span>checker  I1b  realtime off by {off} s from the host service's receive time</span>,
            { color: C.dCrit, background: "rgba(242,100,100,.14)", marginLeft: -12, paddingLeft: 12 })}
        </div>
        {/* the gauge: host receive time at 0, the guest's wall clock read against it */}
        <div style={{ opacity: ramp(f, b.start + 0.6, 0.4) }}>
          <Sight x={1290} y={560} w={540} n={28} k={ramp(f, b.start + 0.6, 0.6)} color={C.dInk2} />
          <div style={{ position: "absolute", left: 1806, top: 585, font: `400 20px ${MONO}`, color: C.dInk2 }}>host</div>
          <div style={{ position: "absolute", left: lerp(1830, gx, gaugeK), top: 520, width: 3, height: 80, background: C.dCrit }} />
          <div style={{ position: "absolute", left: lerp(1830, gx, gaugeK) - 70, top: 470, font: `500 30px ${MONO}`, color: C.dCrit, opacity: gaugeK }}>
            −{(off * gaugeK).toFixed(6)} s</div>
          <div style={{ position: "absolute", left: 1290, top: 625, font: `400 20px ${MONO}`, color: C.dInk3 }}>guest wall clock · 1 copy of {R.copies}</div>
        </div>
      </AbsoluteFill>
      <Chip x={80} y={60} dark>replay of run {R.run} · recorded history, not a live shell</Chip>
      <Kinetic text="virtax says this bug is fixed." x={80} y={925} at={c.start} size={60} color={C.dInk} />
    </Paper>
  );
};
