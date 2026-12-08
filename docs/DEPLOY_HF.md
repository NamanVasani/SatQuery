# Put the SatQuery AI demo online (free Hugging Face Space)

A **demo-mode** copy: it replays one recorded real Sentinel run (Ahmedabad).
No keys, no Ollama, no model weights go online. Cost ₹0 (CPU basic).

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
The upload folder `~/Desktop/satquery-space` must already exist (make it with
`sh scripts/build_hf_space.sh ~/Desktop/satquery-space` into a new, empty folder;
it refuses if a key-like file sneaks in). Then paste this into Terminal:

```bash
python3 -m venv /tmp/hfup && /tmp/hfup/bin/pip -q install -U huggingface_hub && /tmp/hfup/bin/python -c "import getpass, huggingface_hub as h; t=getpass.getpass('Paste HF token (hidden): '); r=h.whoami(token=t)['name']+'/SatQuery-AI'; h.upload_folder(repo_id=r, repo_type='space', folder_path='$HOME/Desktop/satquery-space', token=t); print('Uploaded: https://huggingface.co/spaces/'+r)"
```

Paste the token when asked — nothing shows while you paste; that is normal. Press Enter.
The token is not printed or saved.

## 5. Wait, check, share
Open the printed link. It shows **Building** (~10–15 min), then **Running**.
Check the yellow demo bar, then ask "Has vegetation decreased since 2019?".

Add this line at the top of the GitHub `README.md` (put in your username):

```markdown
**Live demo:** https://huggingface.co/spaces/YOUR-HF-USERNAME/SatQuery-AI
```

## Updating later
Build into a **new empty** folder, then run the step 4 command with that folder path.

## Honest limits
- Always the same recorded Ahmedabad sample, whatever area you pick.
- No LLM or trained specialists online; questions use the rule grounding layer.
- Free Spaces sleep after ~48 h without visitors; the first visit wakes them (~1 min).
