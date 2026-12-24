"""An assistant asks what is on screen, and the window answers with words and a picture."""

import base64
import json
import threading

import pytest
from flask import Flask

from codeatlas.adapters import voice
from codeatlas.adapters.voice import __main__ as mcp
from codeatlas.adapters.voice import look

DOT = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(look, "HOME", tmp_path)
    monkeypatch.setattr(voice, "settings", lambda: {"layers": {}})
    monkeypatch.setattr(voice, "showing", lambda: "demo")
    monkeypatch.setattr(voice, "pick", lambda arguments: "demo")
    app = Flask(__name__)
    app.register_blueprint(voice.Voice.blueprint, url_prefix="/api/voice")
    return app.test_client()


def window(client, **answer):
    """A window that answers the next request to look."""
    after = client.get("/api/voice/next?window=look&project=demo").json["after"]

    def answering():
        url = f"/api/voice/next?window=look&project=demo&after={after}"
        (command,) = client.application.test_client().get(url).json["commands"]
        assert command["action"] == "look" and "project" not in command
        body = {"look": command["look"], "view": {"focus": "app.py"}, **answer}
        for _ in range(2):  # A second window is too late and changes nothing.
            client.application.test_client().post("/api/voice/seen", json=body)

    thread = threading.Thread(target=answering)
    thread.start()
    return thread


def see(client, **arguments):
    body = {"tool": "see_screen", "arguments": arguments}
    return client.post("/api/voice/call", json=body).json


def test_picture_is_kept_here_and_handed_over(client, tmp_path):
    thread = window(client, image=look.START + base64.b64encode(DOT).decode())
    answer = see(client)
    thread.join()
    path = tmp_path / "pictures/screen.png"
    assert answer["ok"] and answer["text"].endswith(f"\nPicture: {path}")
    assert json.loads(answer["text"].split("\n")[0]) == {"focus": "app.py"}
    assert path.read_bytes() == DOT and path.stat().st_mode & 0o77 == 0
    result = {"content": [{"type": "text", "text": answer["text"]}], "isError": False}
    picture = mcp.with_picture(result)["content"][1]
    assert picture["type"] == "image" and base64.b64decode(picture["data"]) == DOT


def test_words_alone_and_failures(client, monkeypatch, tmp_path):
    thread = window(client)
    assert see(client, picture=False)["text"] == '{"focus": "app.py"}'
    thread.join()
    thread = window(client, error="Too large")
    assert "No picture: Too large" in see(client)["text"]
    thread.join()
    monkeypatch.setattr(look, "WAIT", 0.1)
    assert "did not answer" in see(client)["text"] and not look.asked
    monkeypatch.setattr(voice, "settings", lambda: {"layers": {"pictures": False}})
    assert "switched off" in see(client)["text"]
    assert not (tmp_path / "pictures").exists()
