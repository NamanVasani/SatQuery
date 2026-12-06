import os
import uvicorn
from pathlib import Path


if __name__ == "__main__":
    # Docker sets SATQUERY_HOST=0.0.0.0 inside the container (published only to
    # 127.0.0.1 on the host) and SATQUERY_RELOAD=0.
    uvicorn.run(
        "app.main:app",
        host=os.environ.get("SATQUERY_HOST", "127.0.0.1"),
        port=8004,
        reload=os.environ.get("SATQUERY_RELOAD", "1") == "1",
        reload_dirs=[str(Path(__file__).resolve().parent / "app")],
        timeout_graceful_shutdown=15,
    )
