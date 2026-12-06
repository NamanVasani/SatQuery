# Put the SatQuery AI demo online (free, Hugging Face Spaces)

This puts a **demo-mode** copy of SatQuery AI on the internet for free, so a
recruiter can click a link and try it. Demo mode replays one recorded real
Sentinel run (Ahmedabad). No keys, no Ollama and no model weights go online.

Cost: ₹0 (free "CPU basic" hardware). Time: about 20 minutes, most of it waiting
for the first build.

## What is inside

| File | What it does |
|---|---|
| `deploy/huggingface/Dockerfile` | Builds the frontend, installs a slim backend (no torch / onnxruntime), sets `SATQUERY_DEMO=1` |
| `deploy/huggingface/nginx.conf` | One public door on port 7860 (Hugging Face's port): `/api` goes to FastAPI, everything else to the frontend |
| `deploy/huggingface/start.sh` | Starts the API, the frontend and nginx inside the container |
| `deploy/huggingface/README.md` | The Space's settings card (`sdk: docker`, `app_port: 7860`) |
| `scripts/build_hf_space.sh` | Makes a clean upload folder from **Git-tracked files only**, so your `API_KEY.env` / `.env` can never be uploaded |

Your local app (ports 3000 and 8004) is not changed by any of this.

## Step 1 — Make a Hugging Face account (once)

1. Open <https://huggingface.co/join> and sign up (free). Confirm your email.
2. Click your round profile picture (top right) → **Settings** → **Access Tokens**.
3. Click **Create new token** → type **Write** → name it `satquery-upload` → **Create token**.
4. Copy the token (starts with `hf_`). Keep it private, like a password.

## Step 2 — Create an empty Space

1. Open <https://huggingface.co/new-space>.
2. **Space name**: `SatQuery-AI`.
3. **License**: pick the same as the GitHub repo (or leave empty).
4. **Select the Space SDK**: click **Docker** → template **Blank**.
5. **Space hardware**: **CPU basic · Free**.
6. Visibility: **Public** (so recruiters can open it).
7. Click **Create Space**. You will see an empty page — that is fine.

## Step 3 — Build the upload folder (on your Mac)

Open Terminal and run (one line at a time):

```bash
cd ~/Desktop/PROJECT/SatQuery-AI
git pull
sh scripts/build_hf_space.sh ~/Desktop/satquery-space
```

It prints `Space folder ready: ...`. If it says `Refusing: a key-like file`, stop
and ask — it found something that looks like a key.

## Step 4 — Upload it

```bash
python3 -m pip install --user -U huggingface_hub
python3 -c "from huggingface_hub import login; login()"
```

Paste the `hf_...` token when asked (nothing shows while you paste — that is
normal) and press Enter. If it asks "Add token as git credential?", answer `n`.

Then upload (replace `YOUR-HF-USERNAME` with your Hugging Face username):

```bash
python3 -c "from huggingface_hub import upload_folder; upload_folder(repo_id='YOUR-HF-USERNAME/SatQuery-AI', repo_type='space', folder_path='$HOME/Desktop/satquery-space')"
```

It prints a link when done. (These are the official `huggingface_hub` Python
functions; they also handle the PNG files, which a plain `git push` would refuse.)

## Step 5 — Wait for the build, then test

1. Open `https://huggingface.co/spaces/YOUR-HF-USERNAME/SatQuery-AI`.
2. The top shows **Building** (about 10–15 minutes the first time). Click **Logs**
   to watch. When it turns **Running**, the app appears.
3. Check: the yellow **demo** banner is visible; ask "Has vegetation decreased
   since 2019?" — you get the recorded Ahmedabad change result.
4. The direct link to share is `https://YOUR-HF-USERNAME-satquery-ai.hf.space`.
5. Put that link at the top of the GitHub README ("Live demo").

## Updating later

Repeat Step 3 with a **new empty folder** name and Step 4. The Space rebuilds by itself.

## If something goes wrong

| What you see | What to do |
|---|---|
| Build log stops at `npm run build` | Open Logs, copy the last 30 lines, ask for help |
| Space says **Runtime error** | Logs → look for `uvicorn` or `wrangler` errors |
| Page loads but every answer fails | The `/api` proxy failed; check that `start.sh` lines appear in Logs |
| Space "sleeping" | Free Spaces sleep after ~48 h without visitors; the first visit wakes it (about 1 minute) |

## Honest limits of the hosted demo

- It always shows the same recorded Ahmedabad sample, whatever area you pick.
- No LLM runs online: questions are planned by the rule grounding layer.
- Trained specialists (captioning, VQA, U-Net) are not online; they need weights
  that are kept out of Git.
- All visitors share one rate-limit bucket (requests reach the API through the
  container's own proxy).
