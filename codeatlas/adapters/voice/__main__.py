"""The CodeAtlas MCP server, over stdio. It needs CodeAtlas running, and no packages.

Add it to the assistant that listens to you, or to an agent that should explain code on the map:

  command: /path/to/codeatlas/.venv/bin/python
  args:    -m codeatlas.adapters.voice
  env:     PYTHONPATH=/path/to/codeatlas
"""

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

URL = os.getenv("CODEATLAS_URL", "http://127.0.0.1:8741") + "/api/voice/call"
PROJECT = {
    "type": "string",
    "description": "Project name. Leave out for the one on screen",
}
TOOLS = [
    {
        "name": "list_nodes",
        "description": "Find parts of the diagram by name. Start here: turn what the user said into one or two "
        "words, such as 'auth', and use the ids it returns. Without a query it lists the top level.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "One or two words"},
                "limit": {"type": "integer", "maximum": 100},
                "project": PROJECT,
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "focus_node",
        "description": "Glide to one function, file, folder, service or asset and open its details. "
        "With only a project, switch to that project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node": {
                    "type": "string",
                    "description": "An id from list_nodes, or an exact name",
                },
                "project": PROJECT,
            },
        },
    },
    {
        "name": "highlight_nodes",
        "description": "Light up several parts and dim the rest. For 'who calls X', give X and also=callers. "
        "An empty list clears the highlight.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "nodes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ids or exact names",
                },
                "also": {
                    "type": "string",
                    "enum": ["nothing", "callers", "calls", "both"],
                    "description": "Also light up what calls them, what they call, or both",
                },
                "project": PROJECT,
            },
            "required": ["nodes"],
        },
    },
    {
        "name": "toggle_layer",
        "description": "Show or hide a layer: arrows, numbers (on arrows), colors, icons, labels, authors, alerts, "
        "spots (hot spots), hours (changes by hour), minimap, stats (live numbers card), notes (note markers), "
        "captions (tour captions), speech (spoken tours), previews (asset previews), pictures (pictures for assistants), words (on highlighted arrows), allwords (on every "
        "arrow), dictionary (what the styles mean), resources (files and services), services (system services), "
        "projects, libraries (third-party code), docker, ghidra, rough, explainer, feedback, foldlibs, "
        "newlibs, focuslibs, mergewords, quietmodes, zoomdetail, uncalledshade.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layer": {"type": "string"},
                "on": {"type": "boolean", "description": "Leave out to flip it"},
            },
            "required": ["layer"],
        },
    },
    {
        "name": "see_screen",
        "description": "See what the user sees: a picture of the CodeAtlas window, with its project, focus, open "
        "panel, tour stop, lit parts and the ids in view as text. Use it when the user says 'this' or 'here', and "
        "to check that a move worked.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "picture": {
                    "type": "boolean",
                    "description": "False for the text alone, which is quicker",
                }
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "play_tour",
        "description": "Explain how something works as a short animated walkthrough on the diagram. Send the whole "
        "sequence in this one call. CodeAtlas reads each caption aloud and moves on when it ends, so write captions "
        "as you would say them. The user can pause, step through it and ask about a stop: see next_question. "
        "Read the code first, keep to 4 to 12 steps, and give each caption one idea.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "What the tour explains"},
                "steps": {
                    "type": "array",
                    "maxItems": 60,
                    "items": {
                        "type": "object",
                        "properties": {
                            "node": {
                                "type": "string",
                                "description": "Where to go: an id from list_nodes, or an exact name",
                            },
                            "highlight": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Other nodes to light up and keep in view",
                            },
                            "lines": {
                                "type": "string",
                                "description": "Lines inside the function to point at, numbered as in its file: 12-18",
                            },
                            "caption": {
                                "type": "string",
                                "maxLength": 280,
                                "description": "One or two short sentences",
                            },
                        },
                        "required": ["node", "caption"],
                    },
                },
                "project": PROJECT,
            },
            "required": ["title", "steps"],
        },
    },
    {
        "name": "list_unknown",
        "description": "List what nobody has explained yet: services on this computer that were not recognized, "
        "names from libraries without their source, and functions without a sure explanation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["service", "symbol", "function"]},
                "query": {"type": "string", "description": "One or two words"},
                "limit": {"type": "integer", "maximum": 100},
                "project": PROJECT,
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "add_note",
        "description": "Add what you know about a node, such as 'installed on 3 May for the backup tool', and send "
        "it back to the worker that explains nodes. Write only what you have checked. The user can undo it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node": {
                    "type": "string",
                    "description": "An id from list_unknown or list_nodes",
                },
                "text": {"type": "string", "maxLength": 500},
                "agent": {"type": "string", "description": "Your name, such as Claude"},
                "project": PROJECT,
            },
            "required": ["node", "text", "agent"],
        },
    },
    {
        "name": "requeue",
        "description": "Ask the worker to look at nodes again with the notes they already have.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "nodes": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
                "agent": {"type": "string", "description": "Your name, such as Claude"},
                "project": PROJECT,
            },
            "required": ["nodes", "agent"],
        },
    },
]


for name, description, fields, required in (
    (
        "list_findings",
        "List up to 100 active or muted findings and feedback rules",
        {"muted": {"type": "boolean"}, "offset": {"type": "integer"}},
        [],
    ),
    (
        "mute_finding",
        "Disagree with a finding. Only wrong teaches the checker.",
        {
            "id": {"type": ["integer", "string"]},
            "reason": {"type": "string", "enum": ["wrong", "irrelevant"]},
            "scope": {"type": "string", "enum": ["finding", "project", "private"]},
            "note": {"type": "string", "maxLength": 500},
        },
        ["id", "reason"],
    ),
    (
        "unmute_finding",
        "Remove a feedback rule by feedback ID",
        {"feedback": {"type": "integer"}},
        ["feedback"],
    ),
):
    TOOLS.append(
        {
            "name": name,
            "description": description,
            "inputSchema": {
                "type": "object",
                "properties": {"project": PROJECT, **fields},
                "required": required,
            },
        }
    )


def with_picture(result):
    """Hand over the picture itself too, since not every assistant can open a file."""
    path = result["content"][0]["text"].rpartition("\nPicture: ")[2]
    if not result["isError"] and path.endswith(".png"):
        with open(path, "rb") as file:
            data = base64.b64encode(file.read()).decode()
        result["content"].append(
            {"type": "image", "data": data, "mimeType": "image/png"}
        )
    return result


TOOLS += [
    {
        "name": "next_question",
        "description": "Wait for a question the user asks during a tour, right after play_tour. It comes with the "
        "stop, its lines and its caption. Read the code it is about, then call answer_question within 90 seconds. "
        "Call this again until the user is done. While nobody listens, the local model answers instead.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seconds": {
                    "type": "integer",
                    "maximum": 600,
                    "description": "How long to wait, 50 unless your tools may run longer",
                }
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "answer_question",
        "description": "Answer a question from next_question. CodeAtlas shows the answer and reads it aloud.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "The id of the question"},
                "text": {
                    "type": "string",
                    "maxLength": 600,
                    "description": "One to three short sentences, as you would say them",
                },
                "agent": {"type": "string", "description": "Your name, such as Claude"},
            },
            "required": ["id", "text"],
        },
    },
]


def listen(params):
    """Ask again and again, in short requests, so one that is given up on holds nothing for long."""
    arguments = params.get("arguments") or {}
    end = time.monotonic() + min(600, max(1, float(arguments.get("seconds") or 50)))
    while True:
        left = end - time.monotonic()
        answer = ask({**params, "arguments": {"seconds": min(20, max(0, left))}})
        quiet = answer["content"][0]["text"].startswith("No question yet")
        if left <= 20 or not quiet:
            return answer


def ask(params):
    body = json.dumps(
        {"tool": params.get("name"), "arguments": params.get("arguments")}
    )
    request = urllib.request.Request(
        URL, body.encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        off = error.code == 404
        answer = {
            "ok": False,
            "text": "This add-on is switched off in CodeAtlas"
            if off
            else f"CodeAtlas failed ({error.code})",
        }
    except OSError:
        answer = {"ok": False, "text": "CodeAtlas is not running"}
    return {
        "content": [{"type": "text", "text": answer["text"]}],
        "isError": not answer["ok"],
    }


def handle(message):
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "codeatlas", "version": "1"},
            "instructions": "Moves the CodeAtlas diagram on the user's screen. Call list_nodes to turn spoken words "
            "into ids, then focus_node or highlight_nodes. Answer in a few words, since the user is watching. "
            "To explain how code works, send one play_tour, then listen with next_question.",
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        result = (listen if params.get("name") == "next_question" else ask)(params)
        return with_picture(result) if params.get("name") == "see_screen" else result
    return {} if method == "ping" else None


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid JSON"},
            }
            print(json.dumps(reply), flush=True)
            continue
        if "id" not in message or "method" not in message:
            continue  # Notifications need no answer.
        result = handle(message)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        else:
            reply["result"] = result
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
