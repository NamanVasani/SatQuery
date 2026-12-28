# SatQuery on Render (free plan)

The free machine has 512 MB of memory and a tenth of a processor. Measured on 27 December 2026, the
big live checks need 690 to 1,360 MB, so this server shows saved real results for ready places
(`SATQUERY_LIGHT_SERVER=1`). Only flood risk and city night lights run live, one at a time. Accounts and reports use the same database.

1. Open https://render.com/deploy?repo=https://github.com/NamanVasani/SatQuery/tree/render
2. Paste `DATABASE_URL` (Supabase session pooler address, with `?sslmode=require`) and press Apply.
3. Later updates: the service page, then Manual Deploy.

* It sleeps after 15 quiet minutes; the next visitor waits while it starts.
* Free hours (750), traffic (5 GB) and build minutes (500) are shared with every free service in the
  workspace. When hours or traffic run out, all of them stop until the next month, so do not add a
  timer that keeps this site awake.
