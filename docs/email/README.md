# Kit emails (default template, user 2026-11-15)

Every email to users is built from the look of `2026-11-15_monte_carlo_update.html` (the first broadcast, approved by
the user): light body so it reads in every inbox (dark email backgrounds get stripped or inverted by Gmail / Outlook
dark mode, the first draft was unreadable), with the brand kept in the dark parts.

Structure, top to bottom (copy the HTML and swap the text):
1. Dark header strip (`bgcolor="#121821"` on the cell): `https://theproppredictor.com/email/logo.png` (34x40) +
   "PROP" white / "PREDICTOR" lime `#ade74e`, uppercase, weight 800.
2. Banner `https://theproppredictor.com/email/banner.jpg` (600 wide, links to the site).
3. White card `#ffffff` on page `#eef1f4`, 600 px max, table layout, inline styles only.
   Small uppercase label in dark green `#4d7c0f`, headline uppercase 28 px `#0f172a` with the second line `#4d7c0f`.
   Body 16 px `#334155`, bold `#0f172a`. Never lime text on white (too light).
4. Stat tiles: three dark cells (`bgcolor` AND `background` `#121821`, radius 10) with the number in lime `#ade74e`
   26 px and a caption in `#cbd5e1`. Numbers only from v_public_summary / the site, as of the send date.
5. Bullets: lime-green arrow `&#9656;` (`#65a30d`) + bold lead-in.
6. Button: lime `#ade74e` cell, dark text `#13200a`, uppercase, links to /today (or the page the email is about).
   Every link to the site (banner, button, text links) carries `?utm_source=kit&utm_medium=email&utm_campaign=<file name
   without .html>` (sql/071, 2026-11-29; `&` if the URL already has a `?`). Image URLs (logo, banner) stay untagged.
7. Sign-off "Jake / PropPredictor", then a small footer: "Please bet responsibly. 21+. ... 1-800-GAMBLER."
   Kit adds the unsubscribe link and mailing address itself.

Personalisation: `{{ subscriber.first_name | default: "there" }}`. Images are served by the site from
`hardwood-projection-keeper/public/email/` (add new ones there; frontend ship rules apply).
**Before every email (user 2026-11-19): sync the subscriber list first:** `python -m scripts.kit_sync` (adds site
accounts Kit doesn't have yet, tags `site_user` / `unconfirmed`, never resubscribes anyone, prints counts only).
Run `--dry-run` first to see the counts.

Sending: Claude creates or updates a Kit draft via the v4 API (`KIT_API_KEY` in .env, never printed); the user reviews,
picks recipients and sends / schedules in Kit. Claude never sends.

## Supabase auth emails (sent by Supabase through Resend as noreply@theproppredictor.com)
- `supabase_confirm_signup.html`: Authentication -> Email Templates -> Confirm signup (subject "Confirm your
  PropPredictor account"). Go template: `{{ .ConfirmationURL }}`, `{{ .Email }}`, `{{ .Data.display_name }}`.
  Added 2026-11-15: confirmation rate fell from 91% (Oct 26 week) to 68% (Nov 9 week); Resend showed every email
  delivered, so the bare default template was the likely spam trigger. Pasted by the user (no Supabase admin token here).
- Site: /auth has "Didn't get the confirmation email?" and /auth?resend=1 (Kit email to the `unconfirmed` tag).
