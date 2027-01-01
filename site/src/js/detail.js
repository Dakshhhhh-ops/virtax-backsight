// A checker detail string for people: Python reprs of keys and lists become plain text, long hex ids are shortened.
// The checker's exact words stay available as the element's title.
export function fmtDetail(s) {
  const item = (x) => { x = x.trim().replace(/^'(.*)'$/, '$1'); return /^[0-9a-f]{12,}$/.test(x) ? x.slice(0, 8) + '…' : x; };
  return String(s)
    .replace(/[([]((?:'[^']*'|\d+)(?:, (?:'[^']*'|\d+))*)[)\]]/g, (m, body, off, all) => {
      const parts = body.split(', ').map(item);
      return parts.join(/^\d/.test(body) ? ', ' : ' · ');
    })
    .replace(/->/g, ' → ')
    .replace(/\b(\d+)\.0\b/g, '$1');  // Python's float repr of a whole number
}
