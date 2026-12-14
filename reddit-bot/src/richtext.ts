// Our post blocks (nbaprops/content/subreddit.py) -> Reddit rich text JSON (the same shapes Devvit's RichTextBuilder
// emits: @devvit/shared-types/richtext/elements.js). Pure, so it is unit-tested without Reddit.

export type Block =
  | { t: 'h'; text: string; level?: number }
  | { t: 'p'; text: string }
  | { t: 'img'; url: string; caption?: string }
  | { t: 'list'; items: string[]; ordered?: boolean }
  | { t: 'hr' }
  | { t: 'table'; head: string[]; rows: (string | number)[][] };

type Inline =
  | { e: 'text'; t: string; f?: [number, number, number][] }
  | { e: 'link'; t: string; u: string }
  | { e: 'br' };

const BOLD = 1;

// **bold**, [label](https://...) and line breaks inside one paragraph
export function inline(src: string): Inline[] {
  const out: Inline[] = [];
  const lines = src.split('\n');
  lines.forEach((line, i) => {
    if (i > 0) out.push({ e: 'br' });
    const re = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
    let last = 0;
    for (const m of line.matchAll(re)) {
      if (m.index > last) pushText(out, line.slice(last, m.index));
      out.push({ e: 'link', t: m[1] ?? '', u: m[2] ?? '' });
      last = m.index + m[0].length;
    }
    if (last < line.length) pushText(out, line.slice(last));
  });
  return out;
}

function pushText(out: Inline[], s: string): void {
  let t = '';
  const f: [number, number, number][] = [];
  const parts = s.split('**');
  parts.forEach((p, i) => {
    const bold = i % 2 === 1 && i < parts.length - 1; // an unpaired ** stays literal
    if (bold && p) f.push([BOLD, t.length, p.length]);
    t += i % 2 === 1 && i === parts.length - 1 ? `**${p}` : p;
  });
  if (!t) return;
  out.push(f.length ? { e: 'text', t, f } : { e: 'text', t });
}

// imageUrl maps our public image URL -> the Reddit media URL from media.upload (images that failed are dropped)
export function toRichText(blocks: Block[], imageUrl: (url: string) => string | undefined): object {
  const doc: object[] = [];
  for (const b of blocks) {
    switch (b.t) {
      case 'h':
        doc.push({ e: 'h', l: Math.min(Math.max(b.level ?? 2, 1), 6), c: [{ e: 'raw', t: b.text }] });
        break;
      case 'p':
        doc.push({ e: 'par', c: inline(b.text) });
        break;
      case 'img': {
        const mediaUrl = imageUrl(b.url);
        if (mediaUrl) doc.push({ e: 'img', mediaUrl, ...(b.caption ? { c: b.caption } : {}) });
        break;
      }
      case 'list':
        doc.push({
          e: 'list',
          o: !!b.ordered,
          c: b.items.map((it) => ({ e: 'li', c: [{ e: 'par', c: inline(it) }] })),
        });
        break;
      case 'hr':
        doc.push({ e: 'hr' });
        break;
      case 'table':
        doc.push({
          e: 'table',
          h: b.head.map((h) => ({ c: [{ e: 'text', t: h }] })),
          c: b.rows.map((r) => r.map((cell) => ({ c: [{ e: 'text', t: String(cell) }] }))),
        });
        break;
    }
  }
  return { document: doc };
}

export function imageUrls(blocks: Block[]): string[] {
  return blocks.flatMap((b) => (b.t === 'img' ? [b.url] : []));
}
