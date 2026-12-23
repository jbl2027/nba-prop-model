// r/PropPredictor bot (2026-12-14; push since 2026-12-22): Supabase pushes each due post (sql/087
// ops.sub_bot_push_tick, every 5 minutes) to this app's external endpoint with a managed token. The app uploads the
// graphics (sent as data URLs, so it fetches nothing: Reddit refused our fetch domains), submits the rich-text post and
// answers with its id + link. Posts are written by nbaprops/content/subreddit.py. Plan: docs/SUBREDDIT_BOT.md.
import { Hono } from 'hono';
import { serve } from '@hono/node-server';
import { createServer, getServerPort, media, reddit } from '@devvit/web/server';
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
      console.log(`image upload failed (left out): ${url} ${String(e)}`);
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
  if (p.sticky) {
    try {
      await post.sticky(1); // the newest Daily Highlights takes the top slot
    } catch (e) {
      console.log(`sticky failed (the app account needs mod permissions): ${String(e)}`);
    }
  }
  return { reddit_id: post.id, url: `https://www.reddit.com${post.permalink}` };
}

const app = new Hono();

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
