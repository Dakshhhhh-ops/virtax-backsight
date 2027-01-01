# Direction: "Backsight"

In surveying, a backsight is the reading you take back on a point you already know, to check the instrument
before you trust anything it measures next. That is the film: read back on a known point (a release virtax says is
fixed), check the instrument first (mutation test), then measure (Stage 1). Professional register: the audience is
the virtax team. Calm, exact, engineer to engineer. No gimmicks, no 3D, no humour.

## 1. The world
A surveyor's instrument reading, drawn the way the site already draws its figures: paper (#f6f6f3), ink (#16181b),
Geist and Geist Mono, `FIG.` plates, 1 px rules. The film adds one thing from the world: a **sight line**, a 1 px
hairline with a graticule of fine ticks, as the only decorative element. Every real measurement on screen is read
against it: the clock offset, the mutation counts, the P/F bars, the shared draw.

## 2. Signature transition: the sight line
A hairline draws left to right across the frame (0.6 s, OUT ease), its ticks fall in behind it, and the frame
slides up along it into the next scene, where the same line is already that scene's axis or rule.
Used **three times only**, at the three section changes: opening → method (0:14), method → result (1:18),
findings → close (2:43). Its sound is one dry instrument detent (a short click with a faint metallic tail).
Every other cut is a different kind (see the no-repeat table in storyboard.md).

## 3. The moment people remember (2:16)
Nine lanes: the source machine and eight copies started from one point, each lane that machine's own random draws
in its own sequence order, drawn as hex. The copies are spread apart in time and seq, then the one value every
lane drew, `e0fa1b4d…`, lights in all nine at once and the lanes slide so it aligns in a single column on the sight
line. Nine machines, one "random" number. Real records, run 53165732850.

## 4. Look
- Opening (scene 1) in the site's dark palette (#0f1114 paper, #e8eaed ink): a terminal at night. From scene 2 on,
  the site's own light paper. The switch happens inside the first sight-line transition, once.
- Real UI at native size inside the site's own frame, never a fake window; dense UI always cropped to the one line
  the voice names.
- Colour only with meaning: probe orange, event teal, driver blue (the site's source colours), crit red for a
  violation, accent blue for the one thing being read. Everything else ink and paper.
- Type: Geist 600 for the few kinetic lines (≤ 8 words, never a full sentence the voice is reading), Geist Mono for
  every number, record and label. Provenance chips in the site's bracket style: `[ REPLAY OF RUN 53165732850 ]`.
- Texture: a graticule of 1 px ticks at 4 % ink on the paper, drifting 2 px/s so no frame is ever frozen.

## 5. Motion language (one per film)
- One ease, OUT `cubic-bezier(0.16, 1, 0.3, 1)`; camera moves INOUT. Durations 150 / 300 / 600 ms.
- One entrance for every label and chip: 12 px rise + fade.
- Camera moves are different in every scene (no two pushes in a row): locked-off slow push (1), lateral track (2),
  punch-in crop then hold (3), pull-back reveal then cursor-led (4), lane slide / align (5), settle (6).
- Something changes every 4–6 s; longest hold ≤ 2 s without motion underneath.

## 6. Sound identity
One piece for the whole film: a low felt-piano figure over a soft sub pulse at ~72 bpm, sparse, in D minor; it
thins to a single note under the result line and opens once under the close. The sight-line detent is the only
recurring SFX; other cues are tied to real UI events (the button press, the click into the viewer). Music 10–12 dB
under the voice. Master −14 LUFS, true peak ≤ −1.5 dBTP.

## 7. No repeats (user's rule, applied strictly)
No shot, screen, claim, number or narration line appears twice. The 0.3 s clock is shown once, in scene 1; scene 5
goes deep on the shared random draws and gives the clock one spoken clause, with no picture of it. Each scene uses a
different device and a different cut; the sight line is the only repeated move, three times, by design. Sentence
shapes vary (statement, number pair, question, instruction). Checked in storyboard.md's no-repeat table.

## 8. Not from the user's recent films
No 3D world, device mock-ups, Blender, isometric stacks, persona cards or story b-roll. No arch3d slab stack: the
architecture is the site's real pipeline figure, tracked laterally.
