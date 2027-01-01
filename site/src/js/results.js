// Results page: a styled tooltip for chart marks (SVG <title>, gate cells), on hover and keyboard focus.
const tip = document.createElement('div');
tip.className = 'tip rtip';
tip.hidden = true;
document.body.append(tip);
const targets = document.querySelectorAll('.waffle rect, .waffle g, .istrip g.iv, .gate td[title]');
for (const t of targets) {
  const title = t.querySelector(':scope > title');
  const text = title ? title.textContent : t.getAttribute('title');
  if (!text) continue;
  if (t.hasAttribute('title')) { t.dataset.tip = text; t.removeAttribute('title'); }
  else t.dataset.tip = text;
  if (t.tagName === 'TD') t.tabIndex = 0;
}
const show = (e) => {
  const t = e.target.closest('[data-tip]');
  if (!t) return;
  tip.textContent = t.dataset.tip;
  tip.hidden = false;
  const r = t.getBoundingClientRect();
  const w = tip.offsetWidth;
  tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + 'px';
  tip.style.top = (r.top + scrollY - tip.offsetHeight - 8) + 'px';
};
const hide = () => { tip.hidden = true; };
document.addEventListener('pointerover', show);
document.addEventListener('pointerout', (e) => { if (e.target.closest('[data-tip]')) hide(); });
document.addEventListener('focusin', show);
document.addEventListener('focusout', hide);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
