"""What a CodeAtlas window shows, in words and as a picture. The window makes both itself, only when asked.

The picture stays on this computer, and each one replaces the last.
"""

import base64
import itertools
import json
import threading

from ...store import HOME

WAIT = 12
START = "data:image/png;base64,"
ready = threading.Condition()
numbers = itertools.count(1)
asked, answers = set(), {}


def ask(send, picture):
    """Ask every window. One in view answers first, and the rest are ignored."""
    with ready:
        number = next(numbers)
        asked.add(number)
    send(action="look", look=number, picture=picture)
    with ready:
        ready.wait_for(lambda: number in answers, timeout=WAIT)
        asked.discard(number)
        answer = answers.pop(number, None)
    if not answer:
        raise ValueError(
            "The window did not answer. Reload it if CodeAtlas was updated since it opened"
        )
    text = json.dumps(answer["view"], ensure_ascii=False)
    if not picture:
        return text
    data = str(answer.get("image") or "")
    if not data.startswith(START):
        return text + "\nNo picture: " + str(answer.get("error") or "unknown")[:200]
    folder = HOME / "pictures"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "screen.png"
    path.touch(mode=0o600)
    path.write_bytes(base64.b64decode(data[len(START) :]))
    return f"{text}\nPicture: {path}"


def receive(answer):
    with ready:
        number = answer["look"]
        if number in asked and number not in answers:
            answers[number] = answer
            ready.notify_all()
