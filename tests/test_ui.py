"""Drive the built UI in a real browser. Skipped where Playwright or Chromium is missing."""

import json
import re
import threading
import time
import wave
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from codeatlas import layers, store
from codeatlas.web import app

playwright = pytest.importorskip("playwright.sync_api")
BROWSERS = sorted(
    Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome")
)


@pytest.fixture
def page(tmp_path, monkeypatch):
    if not BROWSERS:
        pytest.skip("Chromium is not installed")
    root = tmp_path / "src"
    (root / "pay").mkdir(parents=True)
    (root / "pay/billing.py").write_text("def charge():\n    return 1\n")
    (root / "app.py").write_text(
        "from pay.billing import charge\ndef run(): charge()\n"
    )
    monkeypatch.setattr(store, "HOME", tmp_path / "data")
    store.init()
    (store.HOME / "projects.json").write_text(f'{{"demo": "{root}"}}')
    store.scan("demo", root)
    with store.database() as db:
        store.alert(db, "demo", "Churn", "Busy", node="pay/billing.py:charge")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(BROWSERS[-1]))
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        page.locator(".node").first.wait_for()
        yield page
        browser.close()
        assert not errors
    server.shutdown()


def test_canvas(page):
    expect = playwright.expect
    canvas = page.locator(".react-flow").bounding_box()
    assert (canvas["width"], canvas["height"]) == (1200, 800)
    # A folded box pulses for an alert inside it, and arrows bundle into it.
    box = page.locator(".node", has_text="pay")
    expect(box).to_have_class(re.compile("pulse"))
    expect(page.locator(".node", has_text="charge")).to_have_count(0)
    box.hover()
    expect(page.locator(".hovercard")).to_contain_text("Churn")
    box.click()
    page.locator(".node", has_text="billing.py").click()
    page.locator(".node", has_text="charge").click()
    expect(page.locator(".panel")).to_contain_text("Technique")
    expect(page.locator(".crumbs")).to_contain_text("billing.py")
    page.locator(".panel").get_by_label("Dismiss").click()
    expect(page.locator(".pulse")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator(".panel.in")).to_have_count(0)
    page.keyboard.press("h")
    expect(page.locator(".node", has_text="charge")).to_have_count(0)
    page.keyboard.press("/")
    page.keyboard.type("charge")
    page.keyboard.press("Enter")
    expect(page.locator(".node.selected")).to_contain_text("charge")


def test_changes_code_and_links(page, tmp_path):
    expect = playwright.expect
    root = tmp_path / "src"
    (root / "pay/billing.py").write_text(
        "def charge():\n    return total()\n\ndef total():\n    return 2\n"
    )
    store.scan("demo", root)
    sid, now = store.history("demo")[0][0], time.time()
    with store.database() as db:
        db.execute(
            "insert into remarks(project,node,agent,ts,body) values('demo','app.py:run','Claude',?,'Runs `charge` once')",
            (now,),
        )
        # A callback: the trace shows it, and the parser cannot.
        db.executemany(
            "insert into spans values('demo',?,?,'t',?,?,?,?,null,0,null)",
            [
                (now, sid, "1", "", "pay/billing.py:total", 300),
                (now, sid, "2", "1", "app.py:run", 200),
            ],
        )
    page.reload()
    page.locator(".node").first.wait_for()

    # A link in a note opens the folded boxes around its target, centers it and shows its code.
    page.locator(".node", has_text="app.py").click()
    page.locator(".node", has_text="run").click()
    page.locator(".panel blockquote .ref", has_text="charge").click()
    expect(page.locator(".node.selected")).to_contain_text("charge")
    page.wait_for_timeout(1200)
    box = page.locator(".node.selected").bounding_box()
    assert abs(box["x"] + box["width"] / 2 - (1200 - 370) / 2) < 5
    assert abs(box["y"] + box["height"] / 2 - 400) < 5
    code = page.locator(".panel pre")
    expect(code.locator(".hljs-keyword").first).to_have_text("def")
    code.locator(".ref", has_text="total").click()
    expect(page.locator(".panel h2")).to_contain_text("total")

    # Line style, thickness and color each carry their own signal.
    seen = page.locator(".arrow.seen")
    expect(seen).to_have_count(1)
    expect(seen).to_have_class(re.compile("over"))
    assert seen.evaluate("e => e.style.strokeLinecap") == "round"
    expect(page.locator(".arrow.draft.unknown").first).to_be_attached()

    # Links inside a hover card can be reached with the mouse.
    page.keyboard.press("Escape")
    page.locator(".node", has_text="charge").hover()
    link = page.locator(".hovercard .ref").first
    link.wait_for()
    spot = link.bounding_box()
    page.mouse.move(spot["x"] + 3, spot["y"] + 5, steps=4)
    page.wait_for_timeout(500)
    link.click()
    expect(page.locator(".panel h2")).to_contain_text("billing.py")
    page.keyboard.press("Escape")

    # Scrubbing back lights up what changed and leaves the rest dim.
    page.locator(".track").focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".node.lit")).to_have_count(2)
    expect(page.locator(".node.unlit").first).to_be_attached()
    page.locator(".moment b").click()
    expect(page.locator(".panel .change")).to_have_count(2)
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    expect(page.locator(".node.lit")).to_have_count(0)


def rescan(page, root, files):
    """Add files to the sample project, let the adapters look at it, and load the page again."""
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    for name, folder in store.projects().items():
        store.scan(name, folder)
        layers.survey(name, folder)
    page.reload()
    page.locator(".node").first.wait_for()


def test_boxes_at_the_edge(page, tmp_path):
    expect = playwright.expect
    root, other = tmp_path / "src", tmp_path / "other"
    other.mkdir()
    (other / "tool.py").write_text("def turn(): pass\n")
    (store.HOME / "projects.json").write_text(
        json.dumps({"demo": str(root), "other": str(other)})
    )
    site = ".venv/lib/python3.12/site-packages/tinyweb"
    rescan(
        page,
        root,
        {
            f"{site}/core.py": "def serve(): route()\ndef route(): pass\ndef spare(): pass\n",
            "web/app.py": "import tinyweb\nfrom tinyweb.core import serve\n"
            f"def start():\n    serve()\n    open('{other}/tool.py')\n    show('logo.svg')\n",
            "web/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>',
        },
    )
    expect(page.locator(".outside", has_text="tinyweb")).to_have_count(0)
    page.locator(".outside", has_text="Libraries").click()
    box = page.locator(".outside", has_text="tinyweb")
    expect(box).to_contain_text("1 part used")
    # It opens to the used part, and to all of it with the rest in gray.
    box.click()
    expect(page.locator(".node", has_text="serve")).to_be_visible()
    expect(page.locator(".node", has_text="route")).to_have_count(0)
    page.get_by_label("Show the whole codebase").click()
    page.locator(".node", has_text="core.py").click()
    expect(page.locator(".node.gray")).to_have_count(2)
    expect(page.locator(".node:not(.gray)", has_text="serve")).to_be_visible()
    page.locator(".node", has_text="spare").click()
    expect(page.locator(".panel")).to_contain_text("Your code does not use this part")
    expect(page.locator(".panel pre")).to_contain_text("def spare")
    page.keyboard.press("Escape")
    page.keyboard.press("h")

    # Assets sit next to the code that loads them.
    page.locator(".node").get_by_text("web", exact=True).click()
    page.locator(".node.sheet", has_text="logo.svg").click()
    expect(page.locator(".panel h2")).to_contain_text("logo.svg")
    image = page.locator(".panel img")
    expect(image).to_be_visible()
    assert image.evaluate("i => i.naturalWidth") == 9
    page.keyboard.press("Escape")
    page.keyboard.press("h")

    # Another project opens here, and its own diagram is one click away.
    page.locator(".outside", has_text="other").click()
    expect(page.locator(".node", has_text="tool.py")).to_be_visible()
    page.get_by_label("Open the diagram of other").click()
    expect(page.locator(".crumbs > button").first).to_have_text("other")


def test_toggle_panel_and_packed_arrows(page, tmp_path):
    expect = playwright.expect
    root = tmp_path / "src"
    rescan(
        page,
        root,
        {
            "web/a.py": "from web.b import two\ndef one(): two()\n",
            "web/b.py": "def two(): pass\n",
        },
    )
    sid, now = store.history("demo")[0][0], time.time()
    with store.database() as db:
        db.executemany(
            "insert into spans values('demo',?,?,'t',?,?,?,?,null,0,null)",
            [
                (now, sid, "1", "", "web/a.py:one", 30),
                (now, sid, "2", "1", "web/b.py:two", 12),
            ],
        )
    page.reload()
    page.locator(".node", has_text="web").first.click()
    expect(page.locator(".arrow.steady")).to_have_count(1)
    expect(page.locator(".onarrow")).to_have_count(0)

    page.keyboard.press("l")
    panel = page.locator(".switches")
    page.get_by_role("switch", name="Numbers on arrows").click()
    expect(page.locator(".onarrow")).to_have_text("1×  12 ms")
    page.get_by_role("switch", name="Mini map").click()
    expect(page.locator(".react-flow__minimap")).to_have_count(0)
    page.get_by_role("switch", name="Changes by hour").click()
    expect(page.locator(".track")).to_have_count(0)
    page.get_by_role("switch", name="Alerts").click()
    expect(page.locator(".pulse")).to_have_count(0)
    page.get_by_role("switch", name="Icons").click()
    expect(page.locator(".node svg").first).to_be_hidden()
    page.get_by_role("switch", name="Live numbers").click()
    expect(page.locator(".floating")).to_be_visible()
    page.get_by_role("switch", name="Arrows", exact=True).click()
    expect(page.locator(".arrow")).to_have_count(0)
    page.get_by_role("switch", name="Arrows", exact=True).click()
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    # The choice outlives a reload.
    page.reload()
    page.locator(".node", has_text="web").first.click()
    expect(page.locator(".onarrow")).to_have_count(1)
    expect(page.locator(".react-flow__minimap")).to_have_count(0)

    # A packed box has no room for arrows, so they wait for the mouse.
    page.get_by_label("Layout", exact=True).click()
    page.get_by_label("Condensed").click()
    expect(page.locator(".arrow.steady")).to_have_count(0)
    page.locator(".node", has_text="a.py").hover()
    expect(page.locator(".arrow.steady")).to_have_count(1)
    page.mouse.move(600, 790)
    expect(page.locator(".arrow.steady")).to_have_count(0)


def test_flame_graph_fills_and_zooms(page):
    expect = playwright.expect
    sid, now = store.history("demo")[0][0], time.time()
    with store.database() as db:
        db.executemany(
            "insert into spans values('demo',?,?,'t',?,?,?,?,null,0,null)",
            [
                (now, sid, "1", "", "app.py:run", 100),
                (now, sid, "2", "1", "pay/billing.py:charge", 5),
            ],
        )
    page.reload()
    page.get_by_label("Where time goes").click()
    page.wait_for_timeout(500)
    area = page.locator(".flames").bounding_box()
    assert area["height"] > 650
    outer = page.locator(".flames button", has_text="run")
    narrow = page.locator(".flames button", has_text="charge")
    assert abs(outer.bounding_box()["height"] - area["height"] / 2) < 3
    # 5% of the width still shows its whole name, upright.
    assert (
        narrow.evaluate("b => b.querySelector('span').getBoundingClientRect().height")
        <= narrow.bounding_box()["height"]
    )
    narrow.click()
    page.wait_for_timeout(450)
    assert page.locator(".flames button").count() == 1
    assert abs(narrow.bounding_box()["width"] - area["width"]) < 3
    page.locator(".flamegraph nav button", has_text="run").click()
    expect(page.locator(".flames button")).to_have_count(2)
    page.get_by_text("Show on the map").click()
    expect(page.locator(".node.selected")).to_contain_text("run")


def test_voice_moves_the_view(page):
    expect = playwright.expect
    client = app.test_client()

    def say(tool, **arguments):
        answer = client.post(
            "/api/voice/call", json={"tool": tool, "arguments": arguments}
        ).json
        assert answer["ok"], answer
        return answer["text"]

    page.wait_for_timeout(400)
    assert "charge" in say("focus_node", node="charge")
    expect(page.locator(".node.selected")).to_contain_text("charge")
    page.keyboard.press("Escape")
    say("highlight_nodes", nodes=["charge"], also="callers")
    expect(page.locator(".node.spot")).to_have_count(2)
    expect(page.locator(".lights")).to_contain_text("2 highlighted")
    page.wait_for_timeout(1100)
    for lit in page.locator(".node.spot").all():
        at = lit.bounding_box()
        assert 0 < at["x"] < 1200 and 0 < at["y"] < 800
    page.keyboard.press("Escape")
    expect(page.locator(".node.spot")).to_have_count(0)
    say("toggle_layer", layer="minimap", on=False)
    expect(page.locator(".react-flow__minimap")).to_have_count(0)


def boxes(page, selector):
    return [e.bounding_box() for e in page.locator(selector).all()]


def apart(a, b):
    return (
        a["x"] + a["width"] <= b["x"] + 1
        or b["x"] + b["width"] <= a["x"] + 1
        or a["y"] + a["height"] <= b["y"] + 1
        or b["y"] + b["height"] <= a["y"] + 1
    )


def wide(count=9):
    """A project with enough files next to each other to fill the window."""
    files = {
        f"w{i}/m{i}.py": f"from w{i + 1}.m{i + 1} import f{i + 1}\ndef f{i}(): f{i + 1}()\n"
        for i in range(count)
    }
    return files | {f"w{count}/m{count}.py": f"def f{count}(): pass\n"}


def test_panels_push_the_diagram(page, tmp_path):
    expect = playwright.expect
    rescan(page, tmp_path / "src", wide(6))
    page.wait_for_timeout(700)
    before = boxes(page, ".node")
    for label in ("Agents and limits", "Alerts", "Where time goes"):
        page.get_by_label(label, exact=True).click()
        page.wait_for_timeout(700)
        panel = page.locator(".panel.in").bounding_box()
        for node in boxes(page, ".node") + boxes(page, ".corner.top button"):
            assert node["x"] + node["width"] <= panel["x"] + 1, label
            assert node["x"] >= 0
        page.keyboard.press("Escape")
        page.wait_for_timeout(700)
        # Closing it brings the view back to where it was.
        for old, new in zip(before, boxes(page, ".node"), strict=True):
            assert abs(old["x"] - new["x"]) < 2 and abs(old["width"] - new["width"]) < 2
    # Nothing starts out under the mini map either.
    corner = page.locator(".react-flow__minimap").bounding_box()
    assert all(apart(corner, node) for node in boxes(page, ".node"))
    expect(page.locator(".react-flow__minimap.covered")).to_have_count(0)


def test_an_arrow_card_covers_neither_end(page, tmp_path):
    rescan(page, tmp_path / "src", wide(3))
    page.wait_for_timeout(700)
    arrow = page.locator(".arrow").first
    ends = arrow.evaluate("e => e.id.split('\\n')")
    x, y = arrow.evaluate(
        "e => {const p = e.getPointAtLength(e.getTotalLength() / 2).matrixTransform(e.getScreenCTM()); return [p.x, p.y]}"
    )
    page.mouse.move(x, y)
    card = page.locator(".hovercard")
    card.wait_for()
    page.wait_for_timeout(300)
    for end in ends:
        node = page.locator(f'.react-flow__node[data-id="{end}"]').bounding_box()
        assert apart(card.bounding_box(), node)


def test_mode_name_words_and_dictionary(page):
    expect = playwright.expect
    expect(page.locator(".coloring")).to_have_text("Hot paths")
    page.get_by_label("Color by").click()
    page.get_by_label("Churn", exact=True).click()
    expect(page.locator(".coloring")).to_have_text("Churn")
    page.keyboard.press("Escape")

    page.locator(".node", has_text="app.py").click()
    expect(page.locator(".onarrow")).to_have_count(0)
    page.locator(".node", has_text="run").click()
    expect(page.locator(".onarrow")).to_have_text("calls")
    # The details end with what this node looks like, and only that.
    card = page.locator(".panel .dictionary")
    expect(card).to_contain_text("Pill: a flow starts here")
    expect(card).to_contain_text("Colored by: Churn")
    expect(card).not_to_contain_text("Hexagon")
    card.get_by_text("Every style").click()
    expect(page.locator(".panel .legend")).to_contain_text("Hexagon")
    page.keyboard.press("Escape")

    page.keyboard.press("l")
    page.get_by_role("switch", name="Words on every arrow").click()
    page.keyboard.press("Escape")
    expect(page.locator(".onarrow")).to_have_text("calls")
    page.keyboard.press("l")
    page.get_by_role("switch", name="Words on every arrow").click()
    page.get_by_role("switch", name="Words on lit arrows").click()
    page.get_by_role("switch", name="Visual dictionary").click()
    page.keyboard.press("Escape")
    page.locator(".node", has_text="run").click()
    expect(page.locator(".panel h2")).to_contain_text("run")
    expect(page.locator(".onarrow, .panel .dictionary")).to_have_count(0)


def test_the_legend_picker_shows_nothing_else(page):
    expect = playwright.expect
    page.get_by_label("What does it look like?").click()
    page.locator(".node", has_text="pay").hover()
    page.wait_for_timeout(700)
    expect(page.locator(".hovercard")).to_have_count(0)
    page.locator(".node", has_text="pay").click()
    card = page.locator(".hovercard")
    expect(card).to_contain_text("How pay looks")
    expect(card).to_contain_text("Red pulse")
    # The box did not open, and neither did its details.
    expect(page.locator(".open, .panel.in")).to_have_count(0)
    page.mouse.move(600, 780)
    page.wait_for_timeout(600)
    expect(card).to_have_count(1)
    page.keyboard.press("Escape")
    expect(card).to_have_count(0)
    page.locator(".node", has_text="pay").click()
    expect(page.locator(".open")).to_have_count(1)


def test_send_back_from_a_node(page):
    expect = playwright.expect
    page.locator(".node", has_text="app.py").click()
    page.locator(".node", has_text="run").hover()
    page.get_by_label("Send back with a note: run").click()
    page.get_by_label("What do you know about this?").fill("Made by that other tool")
    page.get_by_text("Send back with this note").click()
    sent = page.locator(".sendback li")
    expect(sent).to_contain_text("Made by that other tool")
    expect(sent).to_contain_text("You, just now. Waiting for the worker")
    expect(page.locator(".node .ask.queued")).to_have_count(1)
    page.get_by_label("Take this back").click()
    expect(page.locator(".sendback .undone")).to_have_count(1)
    expect(page.locator(".node .ask.queued")).to_have_count(0)


def test_a_tour_plays_and_steps(page):
    expect = playwright.expect
    client = app.test_client()
    page.wait_for_timeout(400)
    steps = [
        {"node": "run", "highlight": ["charge"], "caption": "It starts in run"},
        {"node": "charge", "lines": "2", "caption": "Here is the price"},
        {"node": "pay", "caption": "All of pay"},
    ]
    say = {"tool": "play_tour", "arguments": {"title": "Paying", "steps": steps}}
    assert client.post("/api/voice/call", json=say).json["ok"]
    player = page.locator(".player")
    expect(player).to_contain_text("It starts in run")
    expect(page.locator(".node.spot")).to_have_count(2)
    # It moves on by itself, and pauses when asked.
    expect(player).to_contain_text("Here is the price", timeout=6000)
    expect(page.locator(".stage .numbers .on")).to_have_text("2")
    page.get_by_label("Pause").click()
    page.wait_for_timeout(600)
    band = page.locator(".stage .band").bounding_box()
    row = page.locator(".stage .numbers .on").bounding_box()
    assert abs(band["y"] - row["y"]) < 2
    stage = page.locator(".stage").bounding_box()
    for node in boxes(page, ".node.spot"):
        assert node["x"] + node["width"] <= stage["x"]
        assert apart(node, player.bounding_box())
    page.keyboard.press("ArrowLeft")
    expect(player).to_contain_text("1 of 3")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    expect(player).to_contain_text("3 of 3")
    page.keyboard.press("Escape")
    expect(page.locator(".player, .stage, .node.spot")).to_have_count(0)


def test_previews(page, tmp_path):
    expect = playwright.expect
    root = tmp_path / "src"
    with wave.open(str(tmp_path / "beep.wav"), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", ""))
        out.writeframes(b"\0\0" * 16000)
    (root / "web").mkdir()
    (root / "web/beep.wav").write_bytes((tmp_path / "beep.wav").read_bytes())
    rescan(
        page,
        root,
        {
            "web/app.py": "def start():\n    show('logo.svg')\n    play('beep.wav')\n    load('part.obj')\n    open('set.yaml')\n",
            "web/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="400"/>',
            "web/part.obj": "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\nf 2 3 4\n",
            "web/set.yaml": "name: shop\ntoken: abcdef\n",
        },
    )
    page.locator(".node").get_by_text("web", exact=True).click()
    page.wait_for_timeout(600)
    card = page.locator(".hovercard")
    page.locator(".node", has_text="logo.svg").hover()
    expect(card.locator("img")).to_be_visible()
    page.locator(".node", has_text="logo.svg").click()
    large = page.locator(".lightbox")
    expect(large).to_contain_text("640 × 400")
    page.keyboard.press("Escape")
    expect(large).to_have_count(0)
    expect(page.locator(".panel.in img")).to_be_visible()

    page.locator(".node", has_text="set.yaml").click()
    expect(page.locator(".panel pre .hljs-attr").first).to_have_text("name:")
    expect(page.locator(".panel")).to_contain_text("1 private value is hidden")
    expect(page.locator(".panel")).not_to_contain_text("abcdef")
    page.locator(".node", has_text="part.obj").click()
    expect(page.locator(".panel .model canvas")).to_be_visible(timeout=15000)
    page.locator(".node", has_text="beep.wav").click()
    audio = page.locator(".panel audio")
    page.wait_for_function("document.querySelector('.panel audio').duration > 0")
    assert abs(audio.evaluate("a => a.duration") - 2) < 0.1

    page.keyboard.press("l")
    page.get_by_role("switch", name="Asset previews").click()
    expect(audio).to_have_count(0)


def test_compare_zooms_to_what_changed(page, tmp_path):
    root = tmp_path / "src"
    rescan(page, root, wide(12))
    (root / "w6/m6.py").write_text("from w7.m7 import f7\ndef f6(): return f7()\n")
    rescan(page, root, {})
    page.get_by_label("Compare with the snapshot before").click()
    page.wait_for_timeout(1300)
    changed = page.locator(".node", has_text=re.compile("^f6")).bounding_box()
    panel = page.locator(".panel.in").bounding_box()
    assert changed["height"] > 40  # Large enough to read
    assert changed["x"] > 0 and changed["x"] + changed["width"] < panel["x"]


def test_focus_all_busy_nodes_and_labels(page, tmp_path):
    """Exercise the actual SVG and React Flow stacking contexts, including hover and focus."""
    rescan(page, tmp_path / "src", wide(11))
    page.emulate_media(reduced_motion="reduce")
    page.keyboard.press("l")
    page.get_by_role("switch", name="Words on every arrow").click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(450)
    failures = page.evaluate("""async () => {
      const nodes = [...document.querySelectorAll('.react-flow__node-leaf')];
      const failures = [];
      if (nodes.length < 12) return ['not enough nodes'];
      const hits = (a,b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      for (const n of nodes) {
        n.focus();
        await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
        const id = n.dataset.id;
        const rank = Number(n.style.zIndex);
        if (rank < 500) failures.push([id,'not raised',rank]);
        for (const path of document.querySelectorAll('.arrow')) {
          const g = path.parentElement;
          const z = Number(path.closest('svg').style.zIndex);
          if (!path.id.split('\\n').includes(id) && (z>=rank || !g.classList.contains('faint')))
            failures.push([id,path.id,z]);
          if (!g.getAttribute('clip-path')) failures.push([id,'not clipped']);
        }
        const drawn = nodes.map(node=>node.getBoundingClientRect());
        for (const label of document.querySelectorAll('.onarrow')) {
          const where = label.getBoundingClientRect();
          if (drawn.some(r => hits(r,where))) failures.push([id,'text overlap']);
          drawn.push(where);
        }
      }
      return failures;
    }""")
    assert not failures


def test_sketch_explainer_and_feedback(page, tmp_path, monkeypatch):
    from codeatlas import analyze

    calls = []

    def model(project, prompt, wanted):
        calls.append(prompt)
        return {k: "high" if k == "confidence" else f"Group {k}" for k in wanted}

    monkeypatch.setattr(analyze, "complete", model)
    with store.database() as db:
        store.alert(db, "demo", "Latency regression", "Slower", node="app.py:run")
    rescan(page, tmp_path / "src", wide(8))
    expect = playwright.expect
    page.keyboard.press("l")
    page.get_by_role("switch", name="Rough architecture").click()
    expect(page.locator(".sketch-heading")).to_contain_text("Rough sketch")
    assert len(calls) == 1
    page.get_by_role("button", name="Expand", exact=True).first.click()
    expect(page.locator(".sketch-heading button").first).to_contain_text("Group")
    assert len(calls) == 2
    page.locator(".node .name").first.click()
    expect(page.locator(".node.selected")).to_be_visible()
    expect(page.locator(".panel.in")).to_contain_text("Technique")
    assert len(calls) == 2
    page.keyboard.press("l")
    page.get_by_role("switch", name="Explainer on focus").click()
    page.keyboard.press("Escape")
    page.get_by_text("Explain anyway").click()
    note = page.get_by_label("Explanation", exact=True)
    expect(note).to_contain_text("Group explanation")
    page.wait_for_timeout(800)
    assert apart(page.locator(".node.selected").bounding_box(), note.bounding_box())
    assert len(calls) == 3
    page.get_by_label("Alerts", exact=True).click()
    page.locator(".panel .alert .disagree").first.click()
    page.get_by_text("Right, but doesn’t matter here").click()
    page.get_by_label("Optional note").fill("Local script")
    page.get_by_role("button", name="Mute", exact=True).click()
    expect(page.locator(".muted summary")).to_contain_text("1 muted")
    page.locator(".muted summary").click()
    page.get_by_role("button", name="Unmute", exact=True).click()
    expect(page.locator(".muted summary")).to_contain_text("0 muted")


def test_model_retry_and_readable_zoom(page, monkeypatch):
    from codeatlas import analyze

    attempts = []

    def model(project, prompt, wanted):
        attempts.append(prompt)
        if len(attempts) == 1:
            raise OSError("Local model offline")
        return {k: "Overview" for k in wanted}

    monkeypatch.setattr(analyze, "complete", model)
    expect = playwright.expect
    page.emulate_media(reduced_motion="reduce")
    page.locator(".node", has_text="pay").hover()
    page.wait_for_timeout(450)
    assert not attempts
    page.keyboard.press("l")
    page.get_by_role("switch", name="Rough architecture").click()
    expect(page.locator(".progress").first).to_contain_text("Local model offline")
    page.get_by_role("button", name="Retry").click()
    expect(page.locator(".sketch-heading")).to_be_visible()
    page.reload()
    expect(page.locator(".sketch-heading")).to_be_visible()
    assert len(attempts) == 2
    page.get_by_role("button", name="Exact map").click()
    for _ in range(6):
        page.keyboard.press("-")
        page.wait_for_timeout(210)
    size = page.locator(
        ".node .name"
    ).first.evaluate("""e=>parseFloat(getComputedStyle(e).fontSize)*
      new DOMMatrix(getComputedStyle(e.closest('.react-flow__viewport')).transform).a""")
    assert size >= 11.99
    expect(page.locator(".node .count").first).to_be_hidden()


def crowd(page, root):
    """One folder whose files fill the window, with an alert to make its cards tall."""
    names = [f"part{i}" for i in range(16)]
    files = {
        f"core/{name}.py": "".join(
            f"from core.{other} import {other}\n" for other in names[i + 1 : i + 4]
        )
        + f"def {name}():\n"
        + "".join(f"    {other}()\n" for other in names[i + 1 : i + 4])
        + "    return 1\n"
        for i, name in enumerate(names)
    }
    with store.database() as db:
        for name in names[:8]:
            text = "p95 increased after this revision, most of all in this one"
            node = f"core/{name}.py:{name}"
            store.alert(db, "demo", "Latency regression", text, node=node)
    rescan(page, root, files)
    page.set_viewport_size({"width": 1400, "height": 875})
    page.locator(".node", has_text=re.compile("^core")).click()
    page.wait_for_timeout(1200)


def test_hover_cards_shrink_to_fit_between_nodes(page, tmp_path):
    crowd(page, tmp_path / "src")
    for name in ("part0.py", "part5.py", "part7.py"):
        page.mouse.move(700, 870)
        page.wait_for_timeout(500)
        page.locator(".node", has_text=re.compile("^" + re.escape(name))).hover()
        page.locator(".hovercard").wait_for()
        page.wait_for_timeout(300)
        card = page.locator(".hovercard").bounding_box()
        covered = [b for b in boxes(page, ".node") if not apart(card, b)]
        assert not covered, name


def test_explainer_leaves_the_controls_alone(page, tmp_path, monkeypatch):
    from codeatlas import analyze

    def model(project, prompt, wanted):
        return {k: "high" if k == "confidence" else "Calls part3. " * 9 for k in wanted}

    monkeypatch.setattr(analyze, "complete", model)
    store.configure(lambda s: s["layers"].update(explainer=True))
    crowd(page, tmp_path / "src")
    note = page.get_by_label("Explanation", exact=True)
    for name in ("part0.py", "part9.py", "part15.py"):
        page.locator(".crumbs button", has_text="core").click()
        page.wait_for_timeout(900)
        page.locator(".node", has_text=re.compile("^" + re.escape(name))).click()
        playwright.expect(note).to_contain_text(re.compile("Calls|anyway"))
        page.wait_for_timeout(1300)
        for control in (".corner.bottom", ".react-flow__minimap", ".corner.top"):
            around = page.locator(control).bounding_box()
            assert apart(note.bounding_box(), around), (name, control)


def test_arrows_do_not_blink(page, tmp_path):
    """Every change of highlight redraws the nodes. The arrows must stay drawn meanwhile."""
    crowd(page, tmp_path / "src")
    page.evaluate("""() => {
      window.counts = [];
      const look = () => {
        counts.push(document.querySelectorAll('.arrow').length);
        requestAnimationFrame(look);
      };
      look();
    }""")
    for name in ("part0.py", "part5.py"):
        page.locator(".node", has_text=re.compile("^" + re.escape(name))).hover()
        page.wait_for_timeout(600)
    fewest, most = page.evaluate("[Math.min(...counts), Math.max(...counts)]")
    assert fewest == most > 20


def test_a_panel_opened_in_flight_does_not_strand_the_view(page, tmp_path):
    crowd(page, tmp_path / "src")
    view = "document.querySelector('.react-flow__viewport').style.transform"
    seen = []
    for wait in (1200, 60):
        page.keyboard.press("Escape")
        page.locator(".crumbs button", has_text="demo").click()
        page.wait_for_timeout(1400)
        page.locator(".node", has_text=re.compile("^core")).click()
        page.locator('.react-flow__node[data-id="core/part3.py"]').wait_for()
        page.wait_for_timeout(wait)
        page.get_by_label("Alerts", exact=True).click()
        page.wait_for_timeout(1000)
        seen.append([float(n) for n in re.findall(r"-?[\d.]+", page.evaluate(view))])
    assert seen[0] == pytest.approx(seen[1], abs=0.5)
