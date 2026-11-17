import uvicorn
from pathlib import Path


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8004, reload=True,
                reload_dirs=[str(Path(__file__).resolve().parent / "app")],timeout_graceful_shutdown=15)
