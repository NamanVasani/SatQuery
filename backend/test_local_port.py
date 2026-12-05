from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


class LocalPortTest(unittest.TestCase):
    def test_environment_cannot_change_local_port(self):
        uvicorn = Mock()
        with patch.dict("sys.modules", uvicorn=uvicorn), patch.dict(
            "os.environ", PORT="9999", UVICORN_PORT="9999"
        ):
            runpy.run_path(str(Path(__file__).with_name("run.py")), run_name="__main__")
        uvicorn.run.assert_called_once_with(
            "app.main:app", host="127.0.0.1", port=8004, reload=True,
            reload_dirs=[str(Path(__file__).resolve().parent / "app")],
            proxy_headers=True, forwarded_allow_ips="127.0.0.1", timeout_graceful_shutdown=15
        )


if __name__ == "__main__":
    unittest.main()
