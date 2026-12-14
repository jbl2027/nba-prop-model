import { test } from 'node:test';
import assert from 'node:assert/strict';
import { inline, toRichText, imageUrls, type Block } from './richtext.ts';

test('bold, links and line breaks', () => {
  assert.deepEqual(inline('**Jalen Brunson Over 6.5 Assists** (-115, FanDuel)\nWhy: pace.'), [
    { e: 'text', t: 'Jalen Brunson Over 6.5 Assists (-115, FanDuel)', f: [[1, 0, 30]] },
    { e: 'br' },
    { e: 'text', t: 'Why: pace.' },
  ]);
  assert.deepEqual(inline('See [theproppredictor.com](https://theproppredictor.com/props) now'), [
    { e: 'text', t: 'See ' },
    { e: 'link', t: 'theproppredictor.com', u: 'https://theproppredictor.com/props' },
    { e: 'text', t: ' now' },
  ]);
  assert.deepEqual(inline('a ** b'), [{ e: 'text', t: 'a ** b' }]);
});

test('document', () => {
  const blocks: Block[] = [
    { t: 'h', text: 'NBA player props' },
    { t: 'img', url: 'https://x/a.png' },
    { t: 'img', url: 'https://x/missing.png' },
    { t: 'list', items: ['one', '**two**'] },
    { t: 'hr' },
  ];
  const doc = toRichText(blocks, (u) => (u.endsWith('a.png') ? 'https://i.redd.it/a.png' : undefined)) as {
    document: { e: string }[];
  };
  assert.deepEqual(doc.document.map((d) => d.e), ['h', 'img', 'list', 'hr']);
  assert.deepEqual(imageUrls(blocks), ['https://x/a.png', 'https://x/missing.png']);
});
