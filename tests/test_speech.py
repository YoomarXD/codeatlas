"""Tours that are read aloud, and questions about the stop on screen."""

import json
import sys
import threading
import time

import pytest
from flask import Flask

from codeatlas.adapters import voice
from codeatlas.adapters.voice import __main__ as mcp
from codeatlas.adapters.voice import questions, speech

NODE = {"id": "app.py:run", "name": "run", "path": "app.py", "line": 1, "end": 2}
STOP = {"project": "demo", "tour": "Start", "node": NODE["id"], "caption": "It starts"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "projects", lambda: {"demo": tmp_path})
    monkeypatch.setattr(voice, "load", lambda project: {"nodes": [NODE], "edges": []})
    monkeypatch.setattr(voice, "drawn", lambda project: {"nodes": [], "edges": []})
    monkeypatch.setattr(voice, "HOME", tmp_path)
    monkeypatch.setattr(questions, "listening", 0)
    speech.sound.cache_clear()
    app = Flask(__name__)
    app.register_blueprint(voice.Voice.blueprint, url_prefix="/api/voice")
    return app.test_client()


@pytest.mark.parametrize(
    "written,said",
    [
        ("`load_config()` in codeatlas/web.py", "load config in web dot py"),
        ("Lines 12-18 go to getAuthToken", "Lines 12 to 18 go to get Auth Token"),
        ("Done on 2026-12-24, e.g. here.", "Done on 2026-12-24, e.g. here."),
        ("read/write -> /api/voice/next", "read write to api voice next"),
    ],
)
def test_names_are_said_like_words(written, said):
    assert speech.spoken(written) == said


def test_next_voice_speaks_when_the_first_fails(client, monkeypatch, tmp_path):
    good = [sys.executable, "-c", "import sys; print('RIFF' + sys.stdin.read())"]
    bad = [sys.executable, "-c", "raise SystemExit('no model')"]
    monkeypatch.setattr(speech, "engines", lambda home: [("Bad", bad), ("Good", good)])
    assert client.get("/api/voice/voice").json == {"voice": "Bad"}
    answer = client.get("/api/voice/say?text=a_b")
    assert answer.mimetype == "audio/wav" and answer.data.strip() == b"RIFFa b"
    outside = {"Sec-Fetch-Site": "cross-site"}
    assert client.get("/api/voice/say?text=x", headers=outside).status_code == 403
    monkeypatch.setattr(speech, "engines", lambda home: [("Bad", bad)])
    answer = client.get("/api/voice/say?text=other")
    assert answer.status_code == 503 and "no model" in answer.json["error"]


def test_piper_is_used_once_it_is_set_up(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEATLAS_VOICE", raising=False)
    assert speech.piper(tmp_path) is None
    for name in ("voices/venv/bin/python", "voices/amy.onnx"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert speech.engines(tmp_path)[0][0] == "Piper, amy"


def test_model_answers_when_nobody_listens(client, monkeypatch):
    seen = []

    def ask(project, root, node, question, context):
        seen.append((node["id"], question, context["note"]))
        return {"explanation": "It runs", "confidence": "high"}

    monkeypatch.setattr(questions.analyze, "ask", ask)
    answer = client.post("/api/voice/ask", json={**STOP, "question": "Why?"})
    assert answer.json == {"text": "It runs", "by": "Local model, high confidence"}
    assert seen[0][0] == NODE["id"] and "Why?" in seen[0][1]
    assert seen[0][2] == {"tour": "Start", "caption": "It starts"}

    def names(project, prompt, wanted):
        assert '"holds": ["run"]' in prompt and "Why?" in prompt
        return {"explanation": "A file", "confidence": "low"}

    monkeypatch.setattr(questions.analyze, "complete", names)
    about = {**STOP, "node": "app.py", "question": "Why?"}
    assert client.post("/api/voice/ask", json=about).json["text"] == "A file"

    def off(*rest):
        raise OSError

    monkeypatch.setattr(questions.analyze, "complete", off)
    answer = client.post("/api/voice/ask", json=about)
    assert answer.status_code == 422 and "Is Ollama running?" in answer.json["text"]


def test_listening_assistant_answers(client, monkeypatch):
    def call(tool, **arguments):
        body = {"tool": tool, "arguments": arguments}
        return client.application.test_client().post("/api/voice/call", json=body).json

    assert call("next_question", seconds=0)["text"] == questions.QUIET
    answers = []

    def user():
        about = {**STOP, "lines": [1, 2], "question": "Who calls it?"}
        browser = client.application.test_client()
        answers.append(browser.post("/api/voice/ask", json=about).json)

    asking = threading.Thread(target=user)
    asking.start()
    question = json.loads(call("next_question", seconds=5)["text"])
    assert question["question"] == "Who calls it?" and question["lines"] == [1, 2]
    assert not call("answer_question", id=question["id"], text=" ")["ok"]
    assert call("answer_question", id=question["id"], text="Main", agent="Claude")["ok"]
    asking.join(3)
    assert answers == [{"text": "Main", "by": "Claude"}]
    assert not call("answer_question", id=question["id"], text="Late")["ok"]

    # One that stopped listening does not keep the user waiting.
    monkeypatch.setattr(questions, "PICK_UP", 0.1)
    monkeypatch.setattr(
        questions, "from_model", lambda *rest: {"text": "Model", "by": "Local model"}
    )
    monkeypatch.setattr(questions, "listening", time.time() + 9)
    user()
    assert answers[1]["text"] == "Model" and not questions.waiting


def test_mcp_keeps_listening(monkeypatch):
    texts = iter([questions.QUIET, questions.QUIET, "{}"])

    def ask(params):
        text = next(texts)
        return {"content": [{"type": "text", "text": text}], "isError": False}

    monkeypatch.setattr(mcp, "ask", ask)
    params = {"name": "next_question", "arguments": {"seconds": 600}}
    call = {"method": "tools/call", "params": params}
    assert mcp.handle(call)["content"][0]["text"] == "{}"
    assert [t["name"] for t in mcp.TOOLS] == list(voice.TOOLS)
