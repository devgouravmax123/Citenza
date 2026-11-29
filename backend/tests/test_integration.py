import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest


def test_integration():
    backend = Path(__file__).resolve().parents[1]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}/health"
    env = {
        **{key: value for key, value in os.environ.items() if not key.startswith(
            ("DATABASE_", "DIRECT_DATABASE_", "MIGRATION_DATABASE_", "WORKER_DATABASE_",
             "S3_", "B2_", "AWS_", "FIREBASE_", "GROQ_", "GEMINI_")
        )},
        "APP_ENV": "test",
        "DEPLOYMENT_PROFILE": "local",
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONPATH": str(backend),
        "STORAGE_PROVIDER": "local",
        "SYNTHESIS_PROVIDER": "mock",
        "RETRIEVAL_MODE": "lexical_only",
    }
    with httpx.Client(timeout=1.0, trust_env=False,
                      limits=httpx.Limits(max_keepalive_connections=0)) as client:
        with pytest.raises(httpx.TransportError):
            client.get(url)
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(port), "--log-level", "warning"],
            cwd=backend.parent,
            env=env,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                assert process.poll() is None, "The isolated API exited before becoming ready"
                try:
                    response = client.get(url)
                except httpx.TransportError:
                    time.sleep(0.1)
                else:
                    break
            else:
                pytest.fail("The isolated API did not become ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        with pytest.raises(httpx.TransportError):
            client.get(url)
