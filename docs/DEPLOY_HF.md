# Put SatQuery AI online (free Hugging Face Space + free Supabase database)

Two ways to run the same Space:

| Mode | When | What visitors get |
|---|---|---|
| **Demo** | you add **no** `DATABASE_URL` secret | replays one recorded real Sentinel run (Ahmedabad); no sign-in |
| **Full app** | you add the secrets in **Part B** | sign-in, real Sentinel data (your CDSE keys), saved reports |

Why a database: a free Space **wipes its disk on every restart or rebuild**. On
your computer the app keeps users, sessions and reports in the SQLite file
`backend/data/satquery.sqlite3` (unchanged). Online, when `DATABASE_URL` is set,
the same tables live in a free **Supabase PostgreSQL** database instead.

**Report pictures** are stored *inside* Postgres too (a `BYTEA` column, exactly
like the `BLOB` column in SQLite). We picked this over Supabase Storage because it
needs no second service, no extra keys and no bucket rules, a report and its
pictures are saved or deleted together in one step, and one backup holds
everything. Pictures are small PNG/JPEGs (≤ 8 MB each, usually far less), so the
free 500 MB database holds thousands of reports. PDFs are not stored at all:
they are made fresh from the saved report each time you download one.

No Ollama and no trained model weights go online in either mode. Cost ₹0.

# Part A — the Space (both modes)

## 1. Sign up (once)
<https://huggingface.co/join> → sign up → confirm your email.

## 2. Make a Write token (once)
<https://huggingface.co/settings/tokens/new?tokenType=write> → name `satquery-upload` →
**Create token** → copy it (starts with `hf_`). Treat it like a password.

## 3. Create the empty Space
<https://huggingface.co/new-space> and set:
- **Space name**: `SatQuery-AI`
- **SDK**: **Docker** → template **Blank**
- **Hardware**: **CPU basic · Free**
- **Visibility**: **Public**

Click **Create Space**.

## 4. Upload (one command)
Make the upload folder from the latest `main` into a **new, empty** folder
(it refuses if a key-like file sneaks in):

```bash
cd ~/Desktop/PROJECT/SatQuery-AI && git checkout main && git pull
sh scripts/build_hf_space.sh ~/Desktop/satquery-space-2
```

> The older folder `~/Desktop/satquery-space` was built **before** database
> support and always runs demo mode. Do not upload it again: build the new one
> above (`satquery-space-2`) and use that path in the command below. Then paste this into Terminal:

```bash
python3 -m venv /tmp/hfup && /tmp/hfup/bin/pip -q install -U huggingface_hub && /tmp/hfup/bin/python -c "import getpass, huggingface_hub as h; t=getpass.getpass('Paste HF token (hidden): '); r=h.whoami(token=t)['name']+'/SatQuery-AI'; h.upload_folder(repo_id=r, repo_type='space', folder_path='$HOME/Desktop/satquery-space-2', token=t); print('Uploaded: https://huggingface.co/spaces/'+r)"
```

Paste the token when asked — nothing shows while you paste; that is normal. Press Enter.
The token is not printed or saved.

## 5. Wait, check, share
Open the printed link. It shows **Building** (~10–15 min), then **Running**.
Without Part B it runs demo mode: check the yellow demo bar, then ask
"Has vegetation decreased since 2019?".

Add this line at the top of the GitHub `README.md` (put in your username):

```markdown
**Live demo:** https://huggingface.co/spaces/YOUR-HF-USERNAME/SatQuery-AI
```

# Part B — full app with sign-in (Supabase + Space secrets)

Do Part B **before or after** Part A; the Space switches to the full app on its
next restart once `DATABASE_URL` is set.

## 6. Create the free Supabase database
1. Open <https://supabase.com/dashboard> → **Sign in with GitHub** (or email).
2. Click **New project**.
   - **Organization**: your personal one (create it if asked; plan **Free**).
   - **Project name**: `satquery`
   - **Database Password**: click **Generate a password**, then **Copy** it and
     keep it in your password manager. You need it in step 7.
   - **Region**: pick the one closest to you (e.g. *South Asia (Mumbai)*).
3. Click **Create new project** and wait ~2 minutes until it says the project is ready.

You do **not** need to create any tables: the app creates them on first start.

## 7. Copy the connection string (use the pooler URL)
1. In your project, click the **Connect** button at the top of the page.
2. Open the **Connection String** tab, type **URI**.
3. Under **Session pooler**, copy the string. It looks like
   `postgresql://postgres.abcdefghijkl:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`
   - Use the **pooler** string, **not** "Direct connection": the direct one
     needs IPv6, which Hugging Face Spaces do not have, so it would fail.
     (The **Transaction pooler**, port 6543, also works.)
4. In a text editor (not in any chat), replace `[YOUR-PASSWORD]` (including the
   square brackets) with the database password from step 6, and add
   `?sslmode=require` at the end:
   `postgresql://postgres.abcdefghijkl:MyGeneratedPass@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require`
   - If your password contains `@ : / ? # %` characters, click **Reset database
     password** in Supabase (*Project Settings → Database*) and generate one
     with letters and digits only; those characters break the URL.

This full string is your `DATABASE_URL`. Treat it like a password.

## 8. Get your Copernicus (CDSE) keys
Use the same `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` you have in
`backend/.env` on your computer (or make a new pair at
<https://shapps.dataspace.copernicus.eu/dashboard/#/account/settings> →
**OAuth clients** → **+ Create**; copy the secret immediately, it is shown once).

## 9. Add the Space secrets
On the Space page: **Settings** (top right) → scroll to **Variables and secrets**
→ **New secret** for each line below (Name exactly as written, Value = yours):

| Name | Value |
|---|---|
| `DATABASE_URL` | the full string from step 7 |
| `CDSE_CLIENT_ID` | your Copernicus client id |
| `CDSE_CLIENT_SECRET` | your Copernicus client secret |
| `SATQUERY_ADMIN_EMAIL` | the email you will sign in with as admin |
| `SATQUERY_ADMIN_PASSWORD` | a **strong** admin password (rules below) |

Always use **New secret**, never **New variable** (variables are public).

**Admin password rules online** (the app refuses anything weaker and creates no
admin): at least **14 characters**, at least **3 of** lower-case / upper-case /
digits / symbols, at least 8 different characters, and no common words
(`password`, `admin`, `satquery`, `qwerty`, `123456`…) or your email name.
Example of the *shape*: `Kite-Sunrise-42-Mango` (do not use this one).

## 10. Restart and check
1. **Settings** → **Factory rebuild** (or **Restart this Space**).
2. Open the **Logs** tab: you should see `SatQuery mode: full app (Postgres)`.
   If you see `Admin NOT created: … too weak`, change `SATQUERY_ADMIN_PASSWORD`
   and restart.
3. Open the app at its **direct link** `https://YOUR-HF-USERNAME-satquery-ai.hf.space`
   (the **⋮** menu → **Embed this Space** shows it). Sign in with the admin email
   and password. Signing in inside the huggingface.co page frame may not keep you
   signed in on some browsers, because the frame is a different site.
4. Save one report, then **Settings → Restart this Space**, sign in again: the
   report must still be there. In Supabase → **Table Editor** you will see the
   `users`, `sessions`, `reports` and `report_images` tables.

The admin is created **once**, on the first start with an empty database.
Changing `SATQUERY_ADMIN_PASSWORD` later does not change an existing admin's
password; sign in and use the app, or reset it from your computer with
`DATABASE_URL` set: `python -m app.accounts create-admin --email you@example.com`.

## 11. (Optional) Copy your local users and reports online
Only if you want your existing local accounts/reports in the online app. On your
computer, in the `backend` folder:

```bash
read -rs DATABASE_URL && export DATABASE_URL   # paste the step 7 string, press Enter (hidden)
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/migrate_sqlite_to_postgres.py
unset DATABASE_URL
```

It only reads the SQLite file, skips rows that already exist, and does not copy
sessions (everyone signs in again). Your local passwords keep working online.

## Security notes
- Online, the session cookie is `Secure` (HTTPS only), `HttpOnly` and `SameSite=Lax`;
  every write also needs the CSRF token. This turns on automatically when
  `DATABASE_URL` is set or the app runs inside a Space.
- Secrets live only in the Space settings and your password manager, never in Git.
  `scripts/build_hf_space.sh` refuses to build if a key-like file is present.
- Supabase free projects **pause after ~1 week with no activity**; open the
  Supabase dashboard and click **Restore** if the app says it cannot reach the database.

## Updating later
Build into a **new empty** folder, then run the step 4 command with that folder path.

## Honest limits
- Demo mode: always the same recorded Ahmedabad sample, whatever area you pick.
- No LLM or trained specialists online; questions use the rule grounding layer.
- Free Spaces sleep after ~48 h without visitors; the first visit wakes them (~1 min).
