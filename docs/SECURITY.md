# SatQuery security notes

How SatQuery protects accounts and data, and the few switches the owner sets by hand.

## Already built in

- **Sign-in on every API route.** A middleware in `backend/app/main.py` (`authorize`) refuses every `/api/` call without a valid session. The only exceptions are sign-in, sign-up, sign-out, "who am I", the CAPTCHA setting and the cron-only watch trigger (protected by its own secret).
- **Admin routes** check the admin flag on the server and return 403 for everyone else. Hiding the admin link in the browser is only a convenience.
- **CSRF token** on every write. Session cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` when hosted.
- **Per-user data.** Every query for reports, report pictures, watched places and alerts includes the signed-in user's id, so changing an id in the address bar shows nothing. City report and Ask the Earth jobs are visible to the person who started them only.
- **Rate limits.** Every API group has a per-visitor limit per minute. Analyses are also limited per user per minute and per day. Failed sign-ins are limited per address and per email.
- **Input checks** on the server (pydantic): area size, dates, picture size, question length and report size.
- **SQL** always uses `?` placeholders.
- **Errors** return a generic message. Tracebacks stay in the server log.
- **Admin audit log.** Every admin action, and every refused attempt, writes one `admin-audit` line to the server log (who, what, when). Secrets are never logged. On Cloud Run, search Logs Explorer for `admin-audit`.
- **Security headers** on the API (`main.py`, `SECURITY_HEADERS`) and the website (`deploy/huggingface/nginx.conf`): HSTS, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` and a CSP that stops framing without touching map tiles.

## Switch on the CAPTCHA (free, optional)

Off by default, so nobody is blocked. To switch it on:

1. Make a free Cloudflare account and open **Turnstile**, then **Add widget**.
2. Add your site's domain (for example the Cloud Run address). Choose **Managed** mode.
3. Copy the **Site key** and the **Secret key**.
4. Add both as Cloud Run environment variables or secrets: `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY`. Then deploy again.

The sign-in and sign-up pages then show the "I am human" box. If either key is missing, the CAPTCHA stays off.

## Supabase Row Level Security (one time, after merge)

SatQuery connects to Supabase as the database owner, so it does not need RLS. But Supabase also publishes tables through its public Data API, and RLS closes that door. After the app has started once (so all tables exist), run `deploy/supabase/enable_rls.sql` in the Supabase SQL editor. It is safe to run again whenever new tables are added. Every table should then show `rowsecurity = true`.
