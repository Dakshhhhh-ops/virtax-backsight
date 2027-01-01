// Storyboard stills (CHECKPOINT 1): one 1920x1080 JPEG per key frame, from real site grabs + facts.json.
// node video/grab_site.mjs && python video/facts.py && node video/stills.mjs   -> video/stills/*.jpg + sheet.jpg
// These are frame designs for approval, not the film: the film re-renders every scene from film.json.
import { chromium } from '../site/node_modules/playwright/index.mjs';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';

const dir = p => new URL(p, import.meta.url).pathname.replace(/^\/(\w:)/, '$1');
const F = JSON.parse(readFileSync(dir('./data/facts.json')));
const G = n => 'file:///' + dir(`./grabs/${n}.png`);
const FONT = 'file:///' + dir('../site/src/fonts/');
mkdirSync(dir('./stills/'), { recursive: true });
const R = F.replay, M = F.mutation, C = F.changelog;
const short = id => id.replace(/^(\w{3}_)\w+(\w{4})$/, '$1…$2');

const css = `
@font-face{font-family:Geist;src:url(${FONT}geist.woff2)}@font-face{font-family:GM;src:url(${FONT}geist-mono.woff2)}
*{box-sizing:border-box;margin:0}body{width:1920px;height:1080px;overflow:hidden;font-family:Geist;color:#16181b;
background:#f6f6f3;position:relative}
.grat{position:absolute;inset:0;background-image:linear-gradient(90deg,rgba(22,24,27,.045) 1px,transparent 1px),
linear-gradient(rgba(22,24,27,.03) 1px,transparent 1px);background-size:48px 48px,48px 48px}
.mono{font-family:GM}.chip{position:absolute;font:500 22px GM;letter-spacing:.06em;text-transform:uppercase;
padding:8px 14px;border:1.5px solid currentColor;color:#555a61;background:rgba(246,246,243,.92)}
.ph{color:#c8282b;border-style:dashed}.kin{position:absolute;font:600 64px/1.1 Geist;letter-spacing:-.02em}
.sight{position:absolute;height:1px;background:#16181b}.sight i{position:absolute;width:1px;background:#16181b}
.tc{position:absolute;right:40px;bottom:28px;font:500 20px GM;color:#767b82}
.shot{position:absolute;box-shadow:0 24px 80px rgba(0,0,0,.14);border:1px solid #c4c5bf;overflow:hidden;background:#fff}
.shot img{position:absolute;transform-origin:0 0}
`;
// the sight line: a 1 px hairline with a graticule of ticks (every 4th one long)
const sight = (x, y, w, n = 24, c = '#16181b') => `<div class="sight" style="left:${x}px;top:${y}px;width:${w}px;background:${c}">` +
  Array.from({ length: n + 1 }, (_, i) => `<i style="left:${(i * w) / n}px;background:${c};height:${i % 4 ? 9 : 15}px;top:${i % 4 ? -4 : -7}px"></i>`).join('') + '</div>';
// a real grab, cropped: (sx,sy) grab px at the frame's top-left, scale s
const shot = (name, x, y, w, h, sx, sy, s) => `<div class="shot" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px">
<img src="${G(name)}" style="left:${-sx * s}px;top:${-sy * s}px;transform:scale(${s})"></div>`;
const tc = t => `<div class="tc">${t}</div>`;

// ---- scene 1: terminal replay of recorded records (the site's dark palette)
const t0 = R.ops.find(o => o.op === 'capture').t_req;
const opLines = R.ops.filter(o => o.op !== 'create').map(o => {
  const t = (o.t_ack - t0).toFixed(3).padStart(7);
  const what = o.op === 'capture' ? `capture           ${short(o.machine)}    -> ${short(o.point)}`
    : `start_from_point  ${short(o.machine)} ${o.lineage} <- ${short(o.point)}`;
  return `<div><span style="color:#767b82">${t}</span>  <span style="color:#5ea2f7">driver</span>  ${what}  <span style="color:#0b7a23">ok</span></div>`;
});
const clk = R.clock_after_settle.slice(0, 6).map(([t, d]) =>
  `<div><span style="color:#767b82">${('+' + t.toFixed(1)).padStart(7)}</span>  <span style="color:#f47230">probe </span>  clock ${short(R.machine)} ${R.lineage}  guest real - host receive <b style="color:#e8eaed">${d.toFixed(6)} s</b></div>`);
const gx = 1830 - (540 * R.worst_offset_s) / 0.35;
const s1 = `<body style="background:#0f1114;color:#a3a9b1">
<div class="chip" style="left:80px;top:60px;color:#a3a9b1;background:#0f1114">[ replay of run ${R.run} · recorded history, not a live shell ]</div>
<div class="mono" style="position:absolute;left:80px;top:140px;font-size:21px;line-height:1.55;white-space:pre">
<div style="color:#e8eaed">history ${R.seed}.jsonl.gz · row #${R.row} · virtax ${R.release}</div><br>${opLines.join('')}<div style="color:#767b82">    ...  settled; the 10 s check window opens</div>${clk.join('')}<div style="background:rgba(242,100,100,.14);margin-left:-12px;padding-left:12px;color:#f26464">checker  I1b  realtime off by ${R.worst_offset_s} s from the host service's receive time</div></div>
${sight(1290, 560, 540, 27, '#a3a9b1')}
<div class="mono" style="position:absolute;left:1790px;top:585px;font-size:20px;color:#a3a9b1">host</div>
<div style="position:absolute;left:${gx}px;top:520px;width:3px;height:80px;background:#f26464"></div>
<div class="mono" style="position:absolute;left:${gx - 70}px;top:470px;font-size:30px;color:#f26464">−${R.worst_offset_s} s</div>
<div class="mono" style="position:absolute;left:1290px;top:625px;font-size:20px;color:#767b82">guest wall clock · 1 copy of ${R.copies}</div>
<div class="kin" style="left:80px;top:930px;color:#e8eaed;font-size:60px">virtax says this bug is fixed.</div>${tc('S1 · 0:11')}</body>`;

// ---- scene 2a: the site's pipeline figure, lateral track (frame mid-track, over the sources)
const s2a = `<body><div class="grat"></div>
${shot('pipe', 120, 150, 1680, 760, 0, 240, 1.55)}
<div class="chip" style="left:120px;top:72px">[ site · overview · fig. 2 ]</div>
${sight(120, 960, 1680, 40)}<div class="mono" style="position:absolute;left:1440px;top:985px;font-size:22px;color:#555a61">track → recorder · checker</div>${tc('S2 · 0:21')}</body>`;

// ---- scene 2b: the recorded history itself, records by source, scrolling
const recs = (() => {
  const src = [['driver', '#257de0', `{"op":"start_from_point","machine":"${short(R.ops[3].machine)}","lineage":"${R.ops[3].lineage}","status":"ok"}`],
    ['event', '#00b894', `{"kind":"machine_phase","state":"running"}`],
    ['probe', '#f47230', `{"kind":"clock","lineage":"${R.lineage}","mono":87106372619}`],
    ['probe', '#f47230', `{"kind":"entropy_draw","seq":2435}`],
    ['probe', '#f47230', `{"kind":"heartbeat","seq":63844}`], ['probe', '#f47230', `{"kind":"disk_flushed"}`],
    ['harness', '#8a8f96', `{"kind":"settled","row":"${R.row}"}`]];
  return Array.from({ length: 17 }, (_, i) => src[(i * 5) % src.length]).map(([s, c, t], i) =>
    `<div style="opacity:${i < 2 || i > 14 ? .35 : 1}"><span style="display:inline-block;width:10px;height:24px;background:${c};vertical-align:-4px;margin-right:18px"></span><span style="color:${c};display:inline-block;width:130px">${s}</span>${t}</div>`).join('');
})();
const s2b = `<body><div class="grat"></div><div class="mono" style="position:absolute;left:120px;top:70px;font-size:25px;line-height:2.1;color:#16181b;white-space:nowrap">${recs}</div>
<div style="position:absolute;right:0;top:0;bottom:0;width:600px;background:#16181b;color:#f6f6f3;padding:120px 70px">
<div class="mono" style="font-size:22px;color:#a3a9b1;letter-spacing:.08em">CHECKER</div>
<div style="font:600 58px/1.12 Geist;margin-top:26px">Reads the history offline.</div>
<div style="font:600 58px/1.12 Geist;margin-top:26px;color:#5ea2f7">Never calls virtax.</div></div>${tc('S2 · 0:37')}</body>`;

// ---- scene 3a: the real run page, the click (punch-in framing on the button and its status line)
const s3a = `<body><div class="grat"></div>${shot('run-running', 120, 170, 1680, 700, 0, 60, 1.45)}
<div style="position:absolute;left:215px;top:644px;width:44px;height:44px;border-radius:50%;border:3px solid #1f64c8;background:rgba(31,100,200,.18)"></div>
<div class="chip" style="left:120px;top:88px">[ site · run it yourself · real time ]</div>
<div class="kin" style="left:120px;top:925px;font-size:60px">Tested before trusted.</div>${tc('S3 · 0:52')}</body>`;

// ---- scene 3b: the result line, the two numbers read on the sight line
const s3b = `<body><div class="grat"></div>${shot('run-mutation', 0, 260, 1920, 240, 30, 340, 1.9)}
${sight(120, 640, 1680, 48)}
<div class="mono" style="position:absolute;left:120px;top:680px;font-size:96px;font-weight:600;color:#0b7a23">${M.killing_caught}/${M.killing_applied}</div>
<div class="mono" style="position:absolute;left:120px;top:800px;font-size:26px;color:#555a61">killing mutants caught, right clause · ${M.killing_classes} classes</div>
<div class="mono" style="position:absolute;left:1060px;top:680px;font-size:96px;font-weight:600">${M.equiv_flagged}/${M.equiv_applied}</div>
<div class="mono" style="position:absolute;left:1060px;top:800px;font-size:26px;color:#555a61">legal variants flagged · ${M.equiv_classes} classes</div>
<div class="chip" style="left:120px;top:150px">[ real time · in the browser · same python as the repo ]</div>${tc('S3 · 1:10')}</body>`;

// ---- scene 4a: Stage 1 table (PLACEHOLDER until S1 is final; the live page is shown as it is now)
const rows = F.s1.rows.map(r => `${r.bug} ${r.clause} · P ${r.p} · F ${r.f} · ${r.verdict}`).join('<br>');
const s4a = `<body><div class="grat"></div><div style="opacity:.5">${shot('results-s1', 90, 120, 1740, 640, 0, 180, 1.2)}</div>
<div style="position:absolute;left:310px;top:280px;width:1300px;padding:44px 52px;border:2px dashed #c8282b;background:rgba(246,246,243,.96)">
<div class="mono" style="color:#c8282b;font-size:24px;letter-spacing:.08em">PLACEHOLDER · STAGE 1 NOT FINAL</div>
<div style="font:600 40px/1.25 Geist;margin:18px 0">results.html Stage 1 table, re-captured live when the last S1 block lands</div>
<div class="mono" style="font-size:24px;line-height:1.7;color:#555a61">now (results/tables/headline.md):<br>${rows}</div></div>
${sight(90, 860, 1740, 44)}<div class="mono" style="position:absolute;left:90px;top:890px;font-size:24px;color:#555a61">P 50 trials · F 50 trials · one-sided Fisher · Holm · alpha 0.05 · camera pulls back to the whole table</div>${tc('S4 · 1:32')}</body>`;

// ---- scene 4b: click into a violation in the viewer (placeholder sample: the live site's one real violation)
const s4b = `<body style="background:#efefeb">${shot('viewer-violation', 60, 60, 1800, 960, 300, 200, 1.12)}
<div style="position:absolute;left:1390px;top:212px;width:450px;height:96px;border:3px solid #c8282b"></div>
<div class="chip ph" style="left:100px;top:960px">[ placeholder sample: smoke trial #2058 · stage 1 violation chosen at build ]</div>${tc('S4 · 1:52')}</body>`;

// ---- scene 5a: nine lanes, one shared random value aligned on the sight line (the memorable shot)
const hot = R.i5_shared_samples[0];
const lanes = R.i5_lanes.map((l, i) => {
  const y = 150 + i * 88, k = l.draws.findIndex(e => e.sample === hot);
  const cells = l.draws.map((d, j) => {
    const on = d.sample === hot, x = 880 + (j - k) * 190;
    return `<div class="mono" style="position:absolute;left:${x}px;top:${y}px;font-size:26px;padding:8px 12px;${on ? 'background:#1f64c8;color:#fff' : 'border:1px solid #c4c5bf;color:#555a61;background:#fff'}">${d.sample.slice(0, 8)}…</div>`;
  }).join('');
  return `<div class="mono" style="position:absolute;left:100px;top:${y + 8}px;font-size:24px;color:${l.source ? '#16181b' : '#555a61'}">${l.source ? 'source' : 'copy  '}  ${short(l.machine)}</div>${cells}`;
}).join('');
const s5a = `<body><div class="grat"></div>
<div class="chip" style="left:100px;top:60px">[ run ${R.run} · entropy_draw records · the source and its copies ]</div>
<div style="position:absolute;left:940px;top:120px;width:1px;height:820px;background:#1f64c8"></div>${lanes}
<div class="kin" style="left:100px;top:960px;font-size:54px">Nine machines. One random value.</div>${tc('S5 · 2:16')}</body>`;

// ---- scene 5b: the ledger across all calibration trials, plus viewer proof (placeholder until the sample is live)
const led = [[`${C.i5_copies_shared} of ${C.i5_copies_total}`, 'copies shared draws with their source'], [C.i5_trials, 'trials'],
  [C.i5_run_len, 'draws in a row'], [C.i5_after_ack, 'arrived after virtax said running']];
const s5b = `<body><div class="grat"></div>
${led.map(([n, t], i) => `<div class="mono" style="position:absolute;left:120px;top:${130 + i * 190}px;font-size:84px;font-weight:600;${i === 0 ? 'color:#1f64c8' : ''}">${n}</div>
<div class="mono" style="position:absolute;left:125px;top:${232 + i * 190}px;font-size:26px;color:#555a61">${t}</div>`).join('')}
<div style="position:absolute;left:960px;top:100px;width:1px;height:860px;background:#c4c5bf"></div>
<div style="position:absolute;left:1030px;top:200px;width:780px;height:560px;border:2px dashed #c8282b;padding:40px">
<div class="mono" style="color:#c8282b;font-size:22px;letter-spacing:.08em">PLACEHOLDER</div>
<div style="font:600 34px/1.3 Geist;margin-top:14px">History viewer, table view: the copy's draw and the source's draw side by side, same sample, own seq.</div>
<div class="mono" style="font-size:22px;color:#555a61;margin-top:18px">Needs the 3073 calibration sample on the live viewer (results/samples/ has it; the live site does not yet).</div></div>
<div class="chip" style="left:120px;top:40px">[ calibration review · prereg/changelog.md ]</div>${tc('S5 · 2:32')}</body>`;

// ---- scene 6: close
const s6 = `<body><div class="grat"></div>
<div style="position:absolute;left:160px;top:330px;font:600 140px Geist;letter-spacing:-.035em">Backsight</div>
${sight(165, 520, 1590, 60)}
<div style="position:absolute;left:165px;top:570px;font:500 46px Geist">Fork it. Run it free on GitHub runners.</div>
<div class="mono" style="position:absolute;left:165px;top:700px;font-size:38px;color:#1f64c8">github.com/Dakshhhhh-ops/virtax-backsight</div>
<div class="mono" style="position:absolute;left:165px;top:765px;font-size:28px;color:#555a61">dakshhhhh-ops.github.io/virtax-backsight</div>${tc('S6 · 2:52')}</body>`;

const stills = { s1_terminal: s1, s2a_pipeline: s2a, s2b_records: s2b, s3a_run: s3a, s3b_score: s3b,
  s4a_stage1: s4a, s4b_viewer: s4b, s5a_lanes: s5a, s5b_ledger: s5b, s6_end: s6 };
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
// each still is written as a file:// page, so the grabs and fonts (file:// too) may load
const open = async (name, html) => {
  writeFileSync(dir(`./grabs/${name}.html`), html);
  await page.goto('file:///' + dir(`./grabs/${name}.html`), { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
};
for (const [n, body] of Object.entries(stills)) {
  await open('_still', `<!doctype html><html><head><style>${css}</style></head>${body}</html>`);
  await page.screenshot({ path: dir(`./stills/${n}.jpg`), type: 'jpeg', quality: 90 });
  console.log('ok', n);
}
// contact sheet: 4 across
const names = Object.keys(stills);
await page.setViewportSize({ width: 1920, height: 285 * Math.ceil(names.length / 4) + 20 });
await open('_sheet', `<body style="margin:0;background:#16181b;display:flex;flex-wrap:wrap;gap:6px;padding:6px">${names.map(n =>
  `<div style="position:relative"><img src="file:///${dir(`./stills/${n}.jpg`)}" width="471" height="265"><span style="position:absolute;left:6px;bottom:6px;font:14px monospace;color:#fff;background:#000a;padding:2px 6px">${n}</span></div>`).join('')}</body>`);
await page.screenshot({ path: dir('./stills/sheet.jpg'), type: 'jpeg', quality: 88, fullPage: true });
await browser.close();
