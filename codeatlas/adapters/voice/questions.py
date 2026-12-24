"""Questions asked during a tour. A listening assistant answers them, and otherwise the local model does."""

import itertools
import json
import threading
import time

from ... import analyze

PICK_UP = 25  # Seconds for a listening assistant to take a question
ANSWER = 90  # and then to answer it, before the local model does
QUIET = "No question yet. Call next_question again to keep listening"
ready = threading.Condition()
waiting = {}  # Questions nobody has finished answering, by id
numbers = itertools.count(1)
listening = 0  # Until when an assistant counts as listening


def next_question(arguments):
    """Held open for a moment. The MCP process repeats it for as long as it was asked to listen."""
    global listening
    seconds = min(20, max(0, float(arguments.get("seconds", 20))))

    def fresh():
        return next((q for q in waiting.values() if not q["taken"]), None)

    with ready:
        listening = time.time() + seconds + PICK_UP
        ready.wait_for(fresh, timeout=seconds)
        found = fresh()
        listening = time.time() + PICK_UP
        if not found:
            return QUIET
        found["taken"] = True
        ready.notify_all()
        return json.dumps(
            {k: v for k, v in found.items() if k not in ("taken", "answer")}
        )


def answer_question(arguments):
    text = " ".join(str(arguments.get("text") or "").split())[:600]
    if not text:
        raise ValueError("The answer is empty")
    with ready:
        found = waiting.get(int(arguments["id"]))
        if not found:
            raise ValueError("The user has moved on, or the local model has answered")
        found["answer"] = {
            "text": text,
            "by": str(arguments.get("agent") or "The assistant")[:40],
        }
        ready.notify_all()
    return "The answer is on the screen and is read aloud"


def from_assistant(about):
    """The answer of an assistant that calls next_question, or None when none is there or it takes too long."""
    with ready:
        if listening < time.time():
            return None
        number = next(numbers)
        found = waiting[number] = {
            "id": number,
            **about,
            "taken": False,
            "answer": None,
        }
        ready.notify_all()
        try:
            if ready.wait_for(lambda: found["taken"], timeout=PICK_UP):
                ready.wait_for(lambda: found["answer"], timeout=ANSWER)
            return found["answer"]
        finally:
            del waiting[number]


def from_model(project, root, function, known, about):
    """The answer of the local model, from one function's own code or from names alone."""
    question = "Answer this question about it in plain words: " + about["question"]
    stop = {k: about[k] for k in ("tour", "caption", "lines") if about.get(k)}
    if function:
        note = analyze.ask(project, root, function, question, {"note": stop})
    else:
        note = analyze.complete(
            project,
            analyze.RULES
            + "Below is what is known about one part of a software project. Respond in JSON with "
            "explanation (max 45 plain English words) and confidence (low, medium or high). "
            "Say what is unknown instead of guessing. "
            + question
            + "\nKnown: "
            + json.dumps({**known, **stop}),
            ("explanation", "confidence"),
        )
    if note is None:
        raise ValueError(
            "The local model is switched off, and no assistant is listening"
        )
    return {
        "text": note["explanation"],
        "by": "Local model, " + note["confidence"] + " confidence",
    }


def answer(project, root, function, known, about):
    found = from_assistant(about)
    if found:
        return found
    try:
        return from_model(project, root, function, known, about)
    except OSError:
        raise ValueError(
            f"No assistant is listening, and the local model {analyze.MODEL} did not answer. Is Ollama running?"
        ) from None
