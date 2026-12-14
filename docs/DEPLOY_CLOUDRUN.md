# Put SatQuery AI online on Google Cloud Run (free tier)

One container runs the website, the API and the **9 trained models** (CPU).
Users, sessions and reports live in your free **Supabase** Postgres database,
because Cloud Run keeps no files between restarts. Ollama is not online: AI Query
and Ask the Earth use their built-in word rules.

Why Cloud Run: Hugging Face now asks for PRO (paid) for Docker Spaces. Cloud Run
has a monthly free allowance and **switches itself off when nobody visits**.

| Item | Cost |
|---|---|
| Cloud Run running the app (inside the free allowance below) | ₹0 ✅ |
| Supabase Free database | ₹0 ✅ |
| Secret Manager (1 secret, 1 active version; 6 free) | ₹0 ✅ |
| Cloud Build (builds the image, ~10-15 min per new commit; free build-minutes every month) | ₹0 ✅ |
| Artifact Registry image store (~0.4 GB; 0.5 GB free) | ₹0 ✅ usually; at worst ~₹3 a month ❌ |
| Internet traffic from Mumbai to visitors | paid ❌ after small use, a few rupees per GB |
| Budget alert e-mails | ₹0 ✅ |

---

# Part A — Google Cloud account (once, ~10 minutes)

1. Open <https://console.cloud.google.com> and sign in with **your own Google email**.
   Accept the terms (country **India**).
2. Top bar → project picker → **New project** → name `satquery` → **Create**.
   Note the **Project ID** shown under the name (for example `satquery-123456`).
3. Left menu → **Billing** → **Link a billing account** → **Create billing account**
   → add your card. Google needs the card to verify you; with the settings
   below you stay inside the free allowance for a portfolio site.
   (A new account may also get free trial credit; you never have to spend it.)
4. On your Mac, in Terminal (the `gcloud` tool is installed with
   `brew install --cask gcloud-cli`):
   ```bash
   gcloud auth login                      # a browser opens: pick the same email
   gcloud config set project YOUR-PROJECT-ID
   ```
5. Budget alert (warns you by e-mail before any real charge):
   ```bash
   cd ~/Desktop/PROJECT/SatQuery-AI
   sh scripts/cloudrun_budget.sh          # ₹100 a month, e-mails at 50%, 90%, 100%
   ```
   If that says you lack permission, do it by hand: Console → **Billing** →
   **Budgets & alerts** → **Create budget** → Projects: `satquery` → Amount
   **₹100** → thresholds 50 / 90 / 100 % → **Finish**.

> **Payment method before the trial ends:** the billing account now runs on the
> free trial credit only (UPI AutoPay was cancelled). Before the trial ends, add a
> payment method (Billing → **Payment method**: prepay top-up or AutoPay), otherwise
> Google may **suspend the project and the site goes offline**. With the caps below
> the expected bill stays near ₹0-10 a month.

Your project is already made: **satquery-261214-nv** (the deploy script uses it by
default; `--project other-id` overrides).

Safety caps already in the deploy command:
* `--max-instances 1` — never more than one copy runs, even if many people visit.
* `--min-instances 0` — nothing runs (and nothing is billed) while nobody visits.

# Part B — Supabase connection string (once)

1. <https://supabase.com/dashboard> → your project **Set_Query_AI** → **Connect** (top).
2. Tab **Connection String** → Type **URI** → under **Session pooler** copy the line
   (port 5432). Not "Direct connection".
3. In a text editor (never in a chat) replace `[YOUR-PASSWORD]` (brackets too) with
   your database password and add `?sslmode=require` at the end.
   The password must not contain `'`; letters and digits are safest.
   That line is your `DATABASE_URL`. Keep it in your password manager.

# Part C — first deploy (one command)

```bash
cd ~/Desktop/PROJECT/SatQuery-AI
sh scripts/deploy_cloudrun.sh
```

The first run:
1. switches on Cloud Run, Artifact Registry, Cloud Build and Secret Manager;
2. makes the image store `satquery` in **Mumbai (asia-south1)**;
3. asks each secret **once** — nothing shows while you type or paste:

   | Asked | What to give |
   |---|---|
   | `DATABASE_URL` | the line from Part B (empty = demo mode without sign-in) |
   | `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` | your Copernicus Data Space OAuth client |
   | `SATQUERY_ADMIN_EMAIL` / `SATQUERY_ADMIN_PASSWORD` | your admin login for the site |
   | `NASA_EARTHDATA_TOKEN` | optional; press Enter to skip |

   They are stored together as one Secret Manager secret `satquery-env`, never
   printed, never saved in the repo. (`SATQUERY_SECRET_KEY` is made up randomly for you.)
4. builds the image on Google Cloud Build (10-15 min), starts it on Cloud Run and
   prints the address, like `https://satquery-xxxxx-el.a.run.app`.

Open it, sign in with the admin email + password. Done.

# Part D — later

| Task | Command |
|---|---|
| Put the newest `main` online | `sh scripts/deploy_cloudrun.sh` (same command, every time) |
| Roll back to an older commit | `sh scripts/deploy_cloudrun.sh --ref 1a2b3c4` |
| See what would happen, change nothing | `sh scripts/deploy_cloudrun.sh --dry-run` |
| New DB password / Copernicus key | `sh scripts/deploy_cloudrun.sh --reset-secrets` (asks all again) |
| Change a limit, e.g. analyses per person per day | `gcloud run services update satquery --region asia-south1 --update-env-vars USER_DAILY_ANALYSES=50` |
| Logs | Console → Cloud Run → `satquery` → **Logs** |

Running the same commit twice does not rebuild; it only redeploys. The store keeps
the newest 2 images; older ones are deleted automatically.

**Backup / move the database** (all real data is in Supabase):
```bash
brew install libpq
read -rs DATABASE_URL && export DATABASE_URL     # paste it, press Enter (hidden)
/opt/homebrew/opt/libpq/bin/pg_dump --no-owner --no-privileges -Fc "$DATABASE_URL" -f satquery-$(date +%F).dump
unset DATABASE_URL
```
Restore into a new database with `pg_restore --no-owner -d "<new URL>" satquery-DATE.dump`,
then `sh scripts/deploy_cloudrun.sh --reset-secrets` with the new URL.

---

# Honest limits

* **Cold start:** after ~15 minutes without visitors the app sleeps. The next visit
  waits **~10-30 s** while it wakes (the page appears once the API is ready).
* **Free allowance per month** (Google's current numbers, request-based billing):
  180,000 vCPU-seconds, 360,000 GiB-seconds, 2 million requests. With 1 CPU and
  4 GiB that is about **25 hours of busy time a month** — time spent actually
  answering requests, not time the site is online. Plenty for a portfolio.
  Why 4 GiB: a whole-country night-lights run needs ~1.6 GB in the API alone; with
  2 GiB it crashed in testing. `--memory 3Gi` gives ~33 free hours but less headroom.
  Everything above that is billed, and the budget alert e-mails you first.
* **One copy only:** with max 1 instance and up to 20 requests at once, a crowd of
  visitors waits in line instead of costing money.
* **No disk:** Cloud Run files live in memory and vanish on restart. Download caches
  are capped at 0.5 GB (`SATQUERY_CACHE_GB`) so they never fill the memory.
  If a part of the app ever crashes, the container restarts itself (a few seconds).
  First analyses after a wake-up are slower because the cache is empty.
* **Image store:** the image is about **0.39 GiB** compressed (measured). Artifact Registry gives
  0.5 GB free, then ~$0.10 per GB per month. Keeping 2 images (they share most
  layers) is usually ~0.42-0.5 GB, so **₹0**; after a big dependency change it can reach
  ~0.8 GB for a while ≈ $0.03 (~₹3) a month.
* **Traffic:** sending pages and maps to visitors from Mumbai is billed per GB after a
  small amount; a portfolio with light traffic is a few rupees a month.
* Monsoon weekly checks only run while the app is awake (it sleeps when idle).
* **My places alerts** only run while the app is awake, the same way. So places are checked:
  (1) by the hourly loop while the app is awake, (2) every time someone opens the app (their own
  places, at most every 10 minutes), and (3) with **Check now**. A sleeping app checks nothing.
  Optional, **₹0**: a Google **Cloud Scheduler** job (3 free jobs per account) can wake it once a day:
  set a long random `WATCH_CRON_SECRET`, then make a daily job that sends
  `POST https://<your-app>/api/watch/run-due` with header `X-Watch-Secret: <that secret>`.
  Without the secret this address answers "Not found".
* **Alert e-mails are OFF** until an e-mail account is set. Two ₹0 choices (you sign up and log in
  yourself; the app never creates accounts):
  * **Gmail app password** — on your Gmail account turn on 2-Step Verification, then
    Google Account → Security → App passwords → create one. Set `SMTP_HOST=smtp.gmail.com`,
    `SMTP_PORT=587`, `SMTP_USERNAME=<your Gmail>`, `SMTP_PASSWORD=<the app password>`.
  * **Brevo free plan** (300 e-mails a day) — sign up at brevo.com, verify a sender address,
    then SMTP & API → SMTP key. Set `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`,
    `SMTP_USERNAME=<Brevo SMTP login>`, `SMTP_PASSWORD=<SMTP key>`, `ALERT_EMAIL_FROM=<verified sender>`.
  Put `SMTP_PASSWORD` in Secret Manager like the other secrets (never in the code). Each person can
  turn e-mails off on the My places page.
* **Night lights alerts are late:** NASA publishes its corrected night pictures about 5-6 weeks
  after the night, so a power cut shows up weeks later, not the next day.

# Hugging Face

`deploy/huggingface` still works the same way (it shares `start.sh` and
`nginx.conf`); it now just needs a PRO account for Docker Spaces.
