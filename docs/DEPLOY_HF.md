# Put SatQuery AI online (free Hugging Face Space + free Supabase database)

Cost: ₹0. One Docker Space runs the website, the API and the **9 trained models**
(ONNX / LightGBM / scikit-learn on CPU). Ollama is **not** online: AI Query and
Ask the Earth then plan from their built-in word rules (clear questions such as
"How has vegetation changed since 2020?" work; vague ones get a short hint).

| Mode | When | Visitors get |
|---|---|---|
| **Demo** | no `DATABASE_URL` secret | one recorded real run (Ahmedabad), no sign-in |
| **Full app** | the Part B secrets are set | sign-in, real satellite data, saved reports |

Why a database: a free Space **wipes its disk on every restart**. Users, sessions,
reports and report pictures therefore live in Supabase Postgres.

---

# Part A — accounts (once)

## A1. Hugging Face
1. Open <https://huggingface.co/join> → fill email + password → **Next** → confirm the email they send.
2. Open <https://huggingface.co/settings/tokens/new?tokenType=write> → Token name `satquery-upload`
   → **Create token** → **Copy**. Keep it in your password manager (it starts with `hf_`).
3. On your Mac, save it once so the deploy command can use it (paste when asked; nothing shows while you paste):
   ```bash
   python3 -m venv ~/Library/Caches/satquery-hf-venv
   ~/Library/Caches/satquery-hf-venv/bin/pip -q install -U huggingface_hub
   ~/Library/Caches/satquery-hf-venv/bin/hf auth login
   ```
   Answer **n** to "Add token as git credential?". (Skip this step if you prefer:
   the deploy command then asks for the token each time, hidden.)

You do **not** need to create the Space by hand: the first deploy creates
`YOUR-USERNAME/SatQuery-AI` (Docker, free CPU, public).

## A2. Supabase (only for the full app)
1. Open <https://supabase.com/dashboard> → **Sign in with GitHub**.
2. **New project** → Organization: your personal one (plan **Free**) → Project name `satquery`
   → **Database Password**: **Generate a password** → **Copy** it to your password manager
   → Region: **South Asia (Mumbai)** → **Create new project**. Wait ~2 minutes.
3. Click **Connect** (top of the project page) → tab **Connection String** → Type **URI**
   → under **Session pooler** copy the string (port 5432). Do **not** use "Direct
   connection" (needs IPv6, which Spaces do not have).
4. In a text editor (never in a chat), replace `[YOUR-PASSWORD]` (with the brackets)
   by your database password and add `?sslmode=require` at the end. If the password has
   `@ : / ? # %`, reset it (Project Settings → Database → **Reset database password**)
   to letters and digits only. This whole line is your `DATABASE_URL`.

Tables are created by the app on first start.

---

# Part B — secrets (exact names)

Space page → **Settings** → **Variables and secrets** → **New secret** for each
(always *secret*, never *variable* — variables are public):

| Name | Value |
|---|---|
| `DATABASE_URL` | the line from A2 step 4 |
| `CDSE_CLIENT_ID` | your Copernicus client id (same as in `backend/.env`) |
| `CDSE_CLIENT_SECRET` | your Copernicus client secret |
| `SATQUERY_ADMIN_EMAIL` | the email you will sign in with as admin |
| `SATQUERY_ADMIN_PASSWORD` | a strong password (rules below) |
| `SATQUERY_SECRET_KEY` | *recommended* — any long random text (e.g. run `openssl rand -hex 32`). Lets the Admin page save a new Copernicus key online; without it you update the two `CDSE_*` secrets instead |
| `NASA_EARTHDATA_TOKEN` | *optional* — sharper night lights; without it the free NASA GIBS images are used |

**Admin password rule online** (weaker = no admin is created, the log says why):
14+ characters, 3 of lower/upper/digits/symbols, 8+ different characters, no common
words (`password`, `admin`, `satquery`, `qwerty`, `123456`…) and not your email name.

The admin is created **once**, from these secrets, when the database has no admin.
Anyone else can sign up for a normal account.

Optional limits you can change as **variables** (defaults are already set):
`USER_DAILY_ANALYSES` = analyses per person per day (default 30, admin unlimited,
0 = off) and `SATQUERY_CACHE_GB` = disk for download caches (default 4).

After adding secrets: **Settings → Restart this Space**. The **Logs** tab shows
`SatQuery mode: full app (Postgres)`. Open the direct link
`https://YOUR-USERNAME-satquery-ai.hf.space` and sign in (signing in inside the
huggingface.co frame may not keep you signed in on some browsers).

---

# Part C — every update = one command

From the project folder on your Mac:

```bash
cd ~/Desktop/PROJECT/SatQuery-AI
sh scripts/deploy_hf.sh
```

It fetches GitHub, builds the Space from a **clean copy of the latest `main`**
(your unsaved edits and key files are never used; it refuses if a key-like file
appears), adds the 9 trained models from `backend/models`, and makes the Space
match exactly. Upload ≈ 120 MB (first time; later only changed files go up).
The Space then rebuilds by itself (~10–15 min). Run it as often as you like;
running it twice with the same commit changes nothing.

Options: `--space other-name/SatQuery-AI`, `--dry-run` (build only, upload nothing).

**Roll back** to an older version: find the commit on GitHub (Commits list, e.g. `1a2b3c4`), then
```bash
sh scripts/deploy_hf.sh --ref 1a2b3c4
```
Go forward again with plain `sh scripts/deploy_hf.sh`. Your database is not touched.

---

# Backup and moving elsewhere

Everything that matters is in the database. Back it up (Mac, needs `brew install libpq`):

```bash
read -rs DATABASE_URL && export DATABASE_URL     # paste it, press Enter (hidden)
/opt/homebrew/opt/libpq/bin/pg_dump --no-owner --no-privileges -Fc "$DATABASE_URL" -f satquery-$(date +%F).dump
unset DATABASE_URL
```

Restore into any Postgres (another Supabase project, Neon, your own server):

```bash
read -rs NEW_URL && export NEW_URL
/opt/homebrew/opt/libpq/bin/pg_restore --no-owner --no-privileges -d "$NEW_URL" satquery-YYYY-MM-DD.dump
unset NEW_URL
```

Then put the new URL in the `DATABASE_URL` secret and restart the Space. To move
the app itself to another host, the same Space folder (`--dry-run`) is a normal
Docker image: `docker build` it and run it with the same secrets as environment
variables on port 7860.

Copy your local accounts/reports online (optional): in `backend`, set `DATABASE_URL`
as above and run `.venv/bin/python scripts/migrate_sqlite_to_postgres.py`.

---

# Honest free-tier limits

- **Space sleeps** after ~48 h without visitors; the next visit wakes it in about a minute.
- **Space disk is wiped** on restart: caches (downloaded satellite pieces) start empty,
  so the first analysis of an area is slower. Accounts and reports are safe in Postgres.
- Free CPU (2 vCPU, 16 GB RAM): one analysis takes ~10–60 s; many at once queue.
- **Supabase pauses** after 7 days with no activity: open the dashboard and click
  **Restore project**. Free database = 500 MB (thousands of reports).
- Copernicus free processing units are monthly; when they run out the app switches to
  Microsoft Planetary Computer / Earth Search automatically.
- No LLM online (word rules instead). Rate limits: 10 analyses/minute and 30/day per person.
- Your Copernicus key expires every 90 days: update the two `CDSE_*` secrets.
