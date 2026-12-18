// r/PropPredictor bot (2026-12-14): every 15 minutes, ask our Supabase queue (sql/082 sub_bot_queue) for posts that
// are due, upload their graphics to Reddit, submit them as rich-text posts, then report back (sub_bot_done).
// Posts are written by nbaprops/content/subreddit.py; this app only delivers them. Plan: docs/SUBREDDIT_BOT.md.
import { Hono } from 'hono';
import { serve } from '@hono/node-server';
import { context, createServer, getServerPort, media, reddit, settings } from '@devvit/web/server';
import type { MenuItemRequest, UiResponse } from '@devvit/web/shared';
import { imageUrls, toRichText, type Block } from './richtext';

// Reddit refused the HTTP allowlist for our supabase.co host (2026-12-18), so every call goes through our own site:
// theproppredictor.com/api/sub-bot (frontend src/routes/api.sub-bot.$.ts) relays the two queue RPCs and the card images.
const SITE = 'https://theproppredictor.com/api/sub-bot';
const API = `${SITE}/rpc`;
const STORAGE = /^https:\/\/[a-z0-9]+\.supabase\.co\/storage\/v1\/object\/public\/content-x\//;
const viaSite = (url: string) => url.replace(STORAGE, `${SITE}/img/`);

type QueuedPost = { id: number; kind: string; title: string; flair: string | null; blocks: Block[]; sticky: boolean };

async function rpc<T>(fn: string, body: object): Promise<T> {
  const res = await fetch(`${API}/${fn}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${fn}: HTTP ${res.status} ${(await res.text()).slice(0, 300)}`);
  return (await res.json()) as T;
}

async function token(): Promise<string> {
  const t = await settings.get<string>('botToken');
  if (!t) throw new Error('botToken setting is empty (npx devvit settings set botToken)');
  return t;
}

async function publish(p: QueuedPost): Promise<{ id: string; url: string }> {
  const uploaded = new Map<string, string>();
  for (const url of imageUrls(p.blocks)) {
    try {
      const asset = await media.upload({ url: viaSite(url), type: 'image' });
      uploaded.set(url, asset.mediaUrl);
    } catch (e) {
      console.log(`image upload failed (left out): ${url} ${String(e)}`);
    }
  }
  const base = {
    subredditName: context.subredditName,
    title: p.title,
    richtext: toRichText(p.blocks, (u) => uploaded.get(u)),
  };
  let post;
  try {
    post = await reddit.submitPost(p.flair ? { ...base, flairText: p.flair } : base);
  } catch (e) {
    if (!p.flair) throw e;
    console.log(`submit with flair failed, retrying without it: ${String(e)}`);
    post = await reddit.submitPost(base);
  }
  if (p.sticky) {
    try {
      await post.sticky(1); // the newest Daily Highlights takes the top slot
    } catch (e) {
      console.log(`sticky failed (the app account needs mod permissions): ${String(e)}`);
    }
  }
  return { id: post.id, url: `https://www.reddit.com${post.permalink}` };
}

export async function postDue(): Promise<string> {
  const t = await token();
  const due = await rpc<QueuedPost[]>('sub_bot_queue', { p_token: t });
  const done: string[] = [];
  for (const p of due) {
    try {
      const r = await publish(p);
      await rpc('sub_bot_done', { p_token: t, p_id: p.id, p_reddit_id: r.id, p_url: r.url });
      done.push(`${p.kind}: ${r.url}`);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      console.log(`post ${p.id} (${p.kind}) failed: ${msg}`);
      await rpc('sub_bot_done', { p_token: t, p_id: p.id, p_error: msg }).catch(() => undefined);
      done.push(`${p.kind}: failed`);
    }
  }
  return done.length ? done.join('; ') : 'nothing due';
}

const app = new Hono();

app.post('/internal/scheduler/post-due', async (c) => {
  try {
    console.log(`post-due: ${await postDue()}`);
  } catch (e) {
    console.log(`post-due error: ${String(e)}`);
  }
  return c.json({}, 200);
});

app.post('/internal/menu/post-now', async (c) => {
  await c.req.json<MenuItemRequest>();
  let msg: string;
  try {
    msg = await postDue();
  } catch (e) {
    msg = `Error: ${String(e)}`;
  }
  return c.json<UiResponse>({ showToast: msg.slice(0, 200) }, 200);
});

serve({ fetch: app.fetch, createServer, port: getServerPort() });
