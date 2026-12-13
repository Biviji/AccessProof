import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from accessproof.config import Settings
from accessproof.llm import LLM
from accessproof.locator import Locator
from accessproof.scenario import Scenario
from server.app import create_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def settings(tmp_path, base_url):
    return Settings(use_llm=False, data_dir=tmp_path / "data", base_url=base_url, action_timeout_ms=3000)


@pytest.fixture
def locator(settings):
    return Locator(LLM(settings))


@pytest.fixture
def login_scenario():
    return Scenario.load(ROOT / "scenarios" / "login.json")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def server_settings(tmp_path_factory):
    return Settings(use_llm=False, data_dir=tmp_path_factory.mktemp("server-data"), action_timeout_ms=3000)


@pytest.fixture(scope="session")
def base_url(server_settings):
    port = _free_port()
    config = uvicorn.Config(create_app(server_settings), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("demo server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
