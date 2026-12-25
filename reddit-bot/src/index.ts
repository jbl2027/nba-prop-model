// r/PropPredictor bot (2026-12-14). Reddit refused our fetch domains, so the app fetches nothing. Two ways in:
//  1. BUNDLE (live since 2026-12-25): content.yml writes the day's posts into src/queue.json (python -m scripts.subreddit
//     bundle, graphics as data URLs) and uploads + installs a new app version. Every 15 minutes the scheduler posts each
//     bundled post whose post_at has come (at most 6 h late), once: Redis remembers what was posted.
//  2. PUSH (sql/087, waits on Reddit granting external endpoints): Supabase sends a due post to /external/post.
// Posts are written by nbaprops/content/subreddit.py. Plan: docs/SUBREDDIT_BOT.md.
import { Hono } from 'hono';
import { serve } from '@hono/node-server';
import { createServer, getServerPort, media, reddit, redis } from '@devvit/web/server';
import type { MenuItemRequest, UiResponse } from '@devvit/web/shared';
import bundled from './queue.json';
import { imageUrls, toRichText, type Block } from './richtext';

const SUBREDDIT = 'PropPredictor';

type PushedPost = {
  id: number;
  kind: string;
  title: string;
  flair: string | null;
  blocks: Block[];
  sticky: boolean;
  images?: Record<string, string>; // card url -> data:image/png;base64,...
};

async function publish(p: PushedPost): Promise<{ reddit_id: string; url: string }> {
  const uploaded = new Map<string, string>();
  for (const url of imageUrls(p.blocks)) {
    try {
      const asset = await media.upload({ url: p.images?.[url] ?? url, type: 'image' });
      uploaded.set(url, asset.mediaUrl);
    } catch (e) {
      // trimmed: the full error carries the upload lease's temporary S3 credentials (reddit/devvit#318)
      console.log(`image upload failed (left out): ${url} ${String(e).slice(0, 160)}`);
    }
  }
  const base = {
    subredditName: SUBREDDIT,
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
  // never pinned (user 2026-12-25: pinned posts sit in Community highlights, not the feed)
  return { reddit_id: post.id, url: `https://www.reddit.com${post.permalink}` };
}

type BundledPost = PushedPost & { post_at: string };
const STALE_MS = 6 * 3600 * 1000;
const doneKey = (id: number) => `posted:${id}`;

// One-off (2026-12-25): unpin the first Daily Highlights, which an earlier version pinned.
async function unpinOnce(): Promise<void> {
  if (await redis.get('unpinned:1ytfgii')) return;
  try {
    const post = await reddit.getPostById('t3_1ytfgii');
    await post.unsticky();
    console.log('unpinned t3_1ytfgii');
  } catch (e) {
    console.log(`unpin failed: ${String(e)}`);
  }
  await redis.set('unpinned:1ytfgii', '1');
}

export async function postDue(now = Date.now()): Promise<string> {
  await unpinOnce();
  const out: string[] = [];
  for (const p of bundled as BundledPost[]) {
    const at = Date.parse(p.post_at);
    if (!(at <= now) || now - at > STALE_MS) continue;
    if (await redis.get(doneKey(p.id))) continue;
    // claim first so an overlapping tick can't post it twice; a failure releases the claim for the next tick
    const claimed = await redis.set(doneKey(p.id), 'posting', { nx: true });
    if (!claimed) continue;
    try {
      const r = await publish(p);
      await redis.set(doneKey(p.id), r.url);
      out.push(`${p.kind}: ${r.url}`);
    } catch (e) {
      await redis.del(doneKey(p.id));
      console.log(`post ${p.id} (${p.kind}) failed: ${String(e)}`);
      out.push(`${p.kind}: failed`);
    }
    if (out.length >= 2) break; // at most 2 posts per tick
  }
  return out.length ? out.join('; ') : 'nothing due';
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

// External endpoint (devvit.json server.externalEndpoints.post, global scope): Reddit checks the managed token in the
// Authorization header before this runs; requests execute as the app account.
app.post('/external/post', async (c) => {
  let p: PushedPost;
  try {
    p = await c.req.json<PushedPost>();
  } catch {
    return c.json({ error: 'body is not JSON' }, 400);
  }
  if (!p || typeof p.title !== 'string' || !Array.isArray(p.blocks)) {
    return c.json({ error: 'missing title / blocks' }, 400);
  }
  try {
    const r = await publish(p);
    console.log(`posted ${p.id} (${p.kind}): ${r.url}`);
    return c.json(r, 200);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    console.log(`post ${p.id} (${p.kind}) failed: ${msg}`);
    return c.json({ error: msg.slice(0, 900) }, 500);
  }
});

serve({ fetch: app.fetch, createServer, port: getServerPort() });
