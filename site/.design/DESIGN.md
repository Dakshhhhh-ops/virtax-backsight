# Backsight site design system

Taste: see taste.md (precise, candid, instrument-grade; never marketing, playful, decorative).

## Tokens (site/src/css/site.css :root)
- Surfaces: --paper (page), --panel (instrument surface), --rule / --rule-2 (hairlines), --ink / --ink-2 / --ink-3.
- One interactive accent: --accent (links, focus, selection). Violations: --crit, always with the × mark and a text label.
- Source colours (categorical, fixed order, validated for CVD with the dataviz validator): driver, event, probe, moving, nemesis; harness is neutral ink.
- Type: Geist (prose, 15-17 px, 1.55), Geist Mono (labels, data, 11-13 px, tabular figures, labels in caps with 0.04em tracking). Display sizes by clamp(): h1 clamp(2rem, 4.6vw, 3.6rem).
- Spacing: 4 px base, steps 4/8/12/16/24/32/48/72.
- Radius: 2 px everywhere (controls, chips); 0 for panels and tables.
- Rules: full hairline grid only on the gate matrix; result tables use horizontal rules only.

## Motion
- --t-fast 120 ms, --t-med 200 ms; easing cubic-bezier(.2,.7,.2,1). No layout animation.
- Signature: hero scan line, 2.4 s linear sweep once on load, halts at the flagged record, then the clause callout draws in (200 ms). Reduced motion: static final frame.

## Components
Top bar (wordmark with rear-sight notch glyph, nav, theme switch), figure frames (FIG. n caption in mono caps), result tables, trial waffles (one cell per trial), interval strips, gate matrix, swimlane viewer (canvas), lineage tree (SVG, square elbows), inspector, test list, progress log, footer with provenance.
