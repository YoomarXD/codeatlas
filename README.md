<img src="assets/icon.svg" width="64" height="64" alt="">

# CodeAtlas

[Open the Grafana dashboard](http://localhost:3000/d/codeatlas/codeatlas?kiosk) · [Open the panel directly](http://127.0.0.1:8741/)

![A quick tour of Code Atlas, played on its own code](docs/gallery/quick-tour.webp)

The diagram fills the window. It starts with a handful of boxes, one per top-level folder. Click a box to open it, and click its title to fold it again. Boxes come from folders, files and classes. Arrows into a folded box are bundled into one.

Hover over anything to learn more: nodes, arrows, boxes, icons, the mini map, the breadcrumbs, and every color and shape. The card opens in empty space and never on either end of an arrow, and gets smaller when there is little room between the boxes. You can move the mouse into it to use its links. Click a function or arrow for its full detail. Side panels push the diagram aside instead of covering it. If everything would become too small to read, the box you opened stays in view instead.

| Picture | What it shows |
| --- | --- |
| <img src="docs/gallery/hover.webp" width="300" alt="Function card"> | **Function card.** What it does, its cost, its timing, who changed it, and notes from agents |
| <img src="docs/gallery/rough.webp" width="300" alt="Rough architecture"> | **Rough architecture.** The major blocks, expanded one at a time down to code |
| <img src="docs/gallery/tour.webp" width="300" alt="Guided tour"> | **Guided tour.** Walks through the code in reading order, starting where a flow begins |
| <img src="docs/gallery/time.webp" width="300" alt="Go back hour by hour"> | **Go back hour by hour.** Each bar is an hour, colored by agent, with what changed lit up |
| <img src="docs/gallery/around.webp" width="300" alt="Everything your code depends on"> | **Everything your code depends on.** Services, packages and other projects, with arrows from the code |

[Browse all 45 pictures in the gallery](docs/gallery/README.md).

| Where | What |
| --- | --- |
| Top left | The path to where you are. Click a part to go back up, or the arrow to switch project |
| Top right | Search, coloring, layout, what to show, live numbers, alerts, agents and limits, compare, tour, flame graph, and more |
| Bottom left | Zoom, fit everything, back to the top level, and the legend picker |
| Bottom right | Mini map. Drag or click to move. It fades while a node lies under it |
| Bottom middle | Changes by hour. Drag or use the arrow keys to go back |

| Key | Action |
| --- | --- |
| `+` `-` | Zoom |
| `F` | Fit the view |
| `U` | Up a level |
| `H` | Top level |
| `L` | What to show |
| `D` | Legend picker |
| `Space` `←` `→` | Play, pause and step through a tour |
| `Q` | Pause a tour and ask about the stop on screen |
| `/` | Search |
| `Esc` | Close the panel, then return to now |

**Forgot what a style means?** The details of whatever you select end with a small dictionary: its own color, shape, line, glow and badges, each with its meaning and current value. **Every style** opens the whole legend. With the legend picker on, a click shows only that card and opens nothing else.

**Coloring.** Each mode has a color of its own, and its name is always at the top: red for hot paths, purple for changes, amber for churn, green for test coverage, blue for uncalled code. Agents keep their own colors.

**Shapes.** A pill is a likely entry point, a cylinder stores data, a hexagon talks to the network, and a plain box is everything else. A box with one round corner is a file that is not code, and one with a second edge behind it is a closed codebase. Shapes and icons are guessed from names and imports.

**Arrows.** Each property says one thing.

| Property | Meaning |
| --- | --- |
| Thickness | How often the call ran in the last 5 minutes. Thin means it was not seen |
| Solid | Committed code where the parser found the call |
| Dotted | Seen only in traces, such as a callback, event or web route |
| Dashed | The calling code is not committed yet |
| Color | How slow it is: gray for no timing, then blue, yellow, orange, and red over the `slow_ms` limit |

A bundled arrow is dashed if any call in it is uncommitted, and dotted only if the parser found none of them. A halo marks a selected, added or removed arrow.

**Nodes.** The second line names the agent that changed the code last, and how long ago. A question mark means CodeAtlas inferred it, or only knows who edited the file. A warm glow marks a hot spot: code changed 3 or more times in 7 days, or called by 5 or more functions. By default only the three strongest functions glow. A folded box inherits the glow of a winner inside it. Change the number in **What to show**. Other color modes soften the glow and latency colors. In Uncalled code, stronger teal means a larger share of uncalled functions. Point at a box for the count.

**What to show.** One panel switches any layer on or off right away: arrows, numbers on arrows, colors, icons, names, authors, alerts, hot spots, changes by hour, mini map, live numbers, and everything an add-on draws. It remembers your choice. Numbers on arrows are calls and p95 latency over the last 5 minutes, so only arrows that ran have them.

**Words on arrows.** Click a node and each of its arrows says what it does, such as reads, writes or spawns. The word comes from the code or an add-on where that is clear, and otherwise from the local model's note. A switch shows them on every arrow. Repeated words share a count per source. Labels that cannot fit wait for you to point at the arrow. Focused nodes and links stay above unrelated arrows, and lines are clipped around node text.

**Rough architecture.** Press `L` for **What to show**. Turn on **Rough architecture** for an approximate view grouped by directory, file and symbol. The local model names the groups. Each block shows the age of its name. Click the block to open code and notes in the exact map, or **Expand** to read its next level. The default is **On expand**. **Next level** preloads one level below the current view. **All levels** keeps going while the sketch is open, subject to the same rolling model limit. A failure stops preloading and offers a retry.

**Explainer on focus.** This optional read-only note follows clicks, keyboard focus and navigation. Pointing at code never requests an explanation. Simple functions, tiny files and plain assets such as images, sounds and settings are skipped. Choose **Explain anyway** or disagree with the skip. The note stays at the edge of the window, clear of the selected node and the controls. Both model views start off. Names and explanations are saved in SQLite with fingerprints of the scanned functions and the code reachable through their static calls. The cache survives restarts, tracks context notes and handles call cycles. A changed dependency invalidates its callers. Unresolved calls and changes outside the scanned graph can still leave a note outdated.

**Names are links.** Anything that names a function, class, file or folder in a note, alert, hover card, code or the tour flies to it, opens the boxes around it and shows its details. A plain word such as "load" is a link only next to code that really calls it. An ambiguous name stays plain text.

**Changes by hour.** Each bar is an hour with saved changes, colored by agent. Pick one to see the code as it was at the end of that hour, with everything that changed lit up: green for added, purple for changed, red for removed. Click the hour above the bars for the list, and a time in that list to narrow it to one snapshot.

**Layouts.** Each box remembers its own: top to bottom, left to right, condensed, or grouped by module. The globe in the layout menu applies one layout everywhere until you switch it off. Grouped mode puts folders together, and files and functions that share the first word of their name. Condensed and grouped boxes have no room for arrows, so theirs appear when you point at a box.

**Where time goes.** The flame graph shares the panel's height between its levels. Click a box to zoom into it, and its name above to zoom out.

**Crowded boxes.** A file or class with 30 or more functions can show a light bulb with a suggested split, based on who calls whom. It changes the diagram only if you accept it, and never the code. An open box shows its 90 most connected items first, with the rest behind one node.

See every feature in the [gallery](docs/gallery/README.md). All its pictures use sample projects. To retake them after a change, run `docs/gallery/make.py`, and again with `charts` for the Grafana page. It needs Playwright, Pillow and the installed `.runtime` folder.

## Around your code

Add-ons draw what your code depends on. Each is one module in `codeatlas/adapters`. Switch any of them off under **More > Add-ons**, or delete it. CodeAtlas works with none of them.

| Add-on | What it draws |
| --- | --- |
| Files and services | Images, sounds, models, scenes, config, data files, databases and outside services, each with an arrow from the code that uses it. It follows Godot and Unity scenes to their assets. Only files something uses appear |
| Other projects | A box at the edge for each of your other projects that this one mentions by path or imports. Open it in place, or jump to its own diagram |
| System services | What this project needs from this computer: open ports, databases, daemons, timers and live connections. See below |
| Third-party code | A single Libraries box with a package count. Open it to show individual codebases, or focus code to bring out the libraries it uses. New packages carry a seven-day badge with the responsible agent when known. Each package opens to the parts your code uses. The eye button shows all of it, with unused parts in gray |
| Docker | Each service of the compose file as a box around its code, with links and live status |
| Ghidra binaries | Each binary you reverse, as its own closed box. See below |
| CodeGraph | Draws nothing. If a project has a [CodeGraph](https://github.com/colbymchenry/codegraph) index, CodeAtlas reads that instead of parsing the code again. Files the index is behind on go to the built-in parser |
| Voice navigation | The CodeAtlas MCP server, for a voice assistant or an agent. See below |

Add-ons read files and never run project code. They look for names in text, so a path that is put together at run time can be missed. Compose environment values are used to find links and are never shown. These boxes always show the present, also next to an older version of your code.

The whole codebase of a package needs its source: a `.venv` or `node_modules` in the project, or a folder you name. Without it, the box lists only the names your code uses.

```sh
.venv/bin/python -m codeatlas.adapters.libraries odoo /path/to/odoo
```

Virtual environments and installed packages always count as third-party, whatever their folder is called. Standard library modules never show up as packages.

**Previews.** Point at an image, sound or 3D model to see or play it, and click for full size or to turn the model. Config and data files show their contents, with the values of passwords, tokens and keys hidden. 3D works for GLB, glTF, OBJ, STL, FBX, DAE, 3MF and VOX.

**System services.** Nothing depends on a list of names. Whatever listens on a port is a node, and code gets an arrow to it through the port, address, socket or unit it names. A connection that only a running process makes is a dotted arrow, and stays for 30 days. *Running from this project* holds what the project starts, with helpers inside the program that started them, and its units, timers and cron jobs. Everything else waits in *This computer*.

A program nobody recognizes is labeled with its name and port, and you can rename it. When something the code uses is gone for 45 seconds, an alert opens, and it closes when the service is back. It reads `/proc`, systemd, crontabs and Docker every 10 seconds without root. Other users' processes keep their ports private, so those are matched by unit, command line or usual port. Other computers show by address, because looking up their names would mean asking the network.

**Send it back.** Anything without an explanation has a question mark: a service, a name from a library, or a function when you point at it. Click it to write what you know, such as "this was made by that other tool", and the local model looks again with your note. Every note stays with its author, and taking one back restores the explanation from before. These requests go first, and count toward the daily limit.

**Ghidra.** This exports a binary's functions and calls. It works on a private copy, so a project that is open in Ghidra is not touched. Save it there first.

```sh
.venv/bin/python -m codeatlas.adapters.ghidra 'Project name' /path/to/project.gpr --program NAME --mcp http://127.0.0.1:8765/mcp
```

With `--mcp`, new names come from a running [pyghidra-mcp](https://github.com/clearbluejar/pyghidra-mcp) server, which also supplies decompiled code. CodeAtlas only reads from it, only while the project is on screen, and less often the longer an answer takes. For a binary with 58,000 functions that is about every 45 seconds. Without a server, add `codeatlas/adapters/ghidra` to Ghidra's script folders and run `CodeAtlasExport.java` in its window. It reports each rename until you close the program. Functions are grouped by namespace or by the first word of their name. A comment in your code such as `// ghidra 0x00e73f60` draws an arrow to that function.

**The MCP server.** Add it to the assistant that listens to you, or to an agent that should explain code on the map or add what it knows. Other coding agents don't need it.

```json
{"command": "/path/to/codeatlas/.venv/bin/python", "args": ["-m", "codeatlas.adapters.voice"], "env": {"PYTHONPATH": "/path/to/codeatlas"}}
```

| Tool | What it does |
| --- | --- |
| `list_nodes`, `focus_node`, `highlight_nodes`, `toggle_layer` | Find a part by name, move to it, light up several with their callers or calls, switch a layer |
| `see_screen` | Gives the assistant a picture of the window, and says in words what is on it. It only happens on request, a note on screen says so, and **What to show** can switch it off |
| `play_tour` | Plays a whole explanation from one call. Each step has a node, what to light up, a caption, and lines inside the function if needed. CodeAtlas reads the captions aloud. You can pause, step through it and ask about a stop |
| `next_question`, `answer_question` | Lets the assistant wait for your questions during a tour and answer them. The local model answers when no assistant listens |
| `list_findings`, `mute_finding`, `unmute_finding` | List active or muted findings, record a reason, scope and optional note, or remove a mute by its feedback ID |
| `list_unknown`, `add_note`, `requeue` | Lists what nobody has explained, adds a note under the agent's name, and sends it back to the worker |

The model gets names, never a picture, so a small, fast one is enough for voice. Commands go to every open CodeAtlas window.

**Write your own.** Add a module to `codeatlas/adapters` with an `ADAPTER`. The interface is described at the top of [layers.py](codeatlas/layers.py).

## Alerts

A node with an open alert pulses red, and so does every folded box around it. Alerts close by themselves when the problem is fixed. A dismissed alert stays quiet until its problem clears and comes back. One-off alerts, such as a large change, expire after a day.

**Disagree** records a decision locally. Choose **Wrong** to let the checker suppress similar cases with matching structural evidence, or **Right, but doesn’t matter here** to hide just the chosen scope. The scope can cover one finding, a rule in this project or the rule across small or private projects. CodeAtlas treats up to 100 scanned functions as small and no configured Git remote or remote-tracking refs as private. These are local estimates. Open **Alerts → muted** to inspect the decisions and remove them. Removing a rule restores all the findings it covered.

For possible secrets, even broad rules cover only known versions. CodeAtlas checks the function fingerprint, configured remotes and locally visible remote-tracking refs. A change brings the warning back. A push or visibility change that leaves no local evidence cannot be detected. Muting never makes sensitive source eligible for display or inference.

The watcher detects problems and exports them to Prometheus. Grafana's rules, in `desktop/provisioning/alerting`, decide what fires and also notice when the watcher stops. Grafana sends firing alerts only to CodeAtlas. They stay on the dashboard, except for the kinds switched on under **More > Desktop notifications**. Only a possible secret is on by default.

## Agents

CodeAtlas works out which agent changed what from T3's own local history. Agents are not told about it, and it adds nothing to their context. It reads thread titles, run times and edited file paths, not messages or diffs.

An edit that T3 recorded is certain. Agents also edit files through the shell, which leaves no record. Such a change is credited to an agent only if it was the only one running in that project, and the hover card then says "Probably". For changes older than CodeAtlas, it shows who last edited the file.

Agents can leave a note on a function, file or folder. Nothing asks them to, so tell an agent about this command if you want notes:

```sh
.venv/bin/python -m codeatlas note 'Project name' path/to/file.py:function Claude 'Keep network calls out of this.'
```

## Install on Ubuntu

Use Python 3.12 with venv, Git, curl, OpenSSL, apt package indexes and a user systemd session. Run from a permanent checkout without spaces in the path. The installer downloads Grafana OSS for Linux amd64, checks its published SHA-256 and extracts Ubuntu's Prometheus and GNOME packages locally. No container or root service is required.

```sh
bash desktop/install.sh --kiosk
systemctl --user is-active codeatlas codeatlas-prometheus codeatlas-grafana
```

Omit `--kiosk` for services alone. Grafana binds to 127.0.0.1:3000, the panel and trace receiver to 127.0.0.1:8741, and Prometheus to 127.0.0.1:9096. Check for conflicting listeners before installing. Localhost users have viewer access and can submit telemetry or request local analysis. Do not expose the ports to a LAN. Only the included unsigned panel is allowlisted. The Grafana admin password is generated in `.runtime/admin` on first initialization. Keep that directory private. The dashboards are provisioned from `desktop/dashboards`: `atlas.json` is the diagram and `numbers.json` has the [standard charts](http://localhost:3000/d/codeatlas-numbers). Keep intentional edits there.

User services start with the user manager. Linger enables startup before login. GNOME autostart opens CodeAtlas in a full-screen Chromium or Google Chrome app window with its own user data directory, no extensions and its own window class. Press `F11` to toggle full screen. App windows hide the browser tabs and address bar in both modes. The launcher also recognizes a locally installed Playwright Chromium build when it can run with its sandbox enabled. Auto Move Windows targets `codeatlas.desktop:2`. A newly installed extension first loads at the next login. No existing browser profile is changed.

To stop boot startup and kiosk launch, keep the data and disable the services and autostart file.

```sh
systemctl --user disable --now codeatlas codeatlas-grafana codeatlas-prometheus
mv ~/.config/autostart/codeatlas.desktop ~/.config/autostart/codeatlas.desktop.disabled
```

## Projects and analysis

The default registry is a read-only query of T3's active project roots in `~/.t3/userdata/statev2.sqlite`. To override it, create `~/.local/state/codeatlas/projects.json` as an object mapping unique names to paths. Give each additional worktree its own name. Keep names stable and unique across time, since history is keyed by project title. The active checkout and its HEAD determine what is shown. There is no remote fetch. History begins with installation and exposes the latest 2,000 snapshots. SQLite data lives under `~/.local/state/codeatlas`. Set `CODEATLAS_HOME` to override it for both CLI and service.

One inotify instance covers all roots. Saves wait for 30 seconds of quiet. Git metadata events trigger an immediate check. The watcher reconciles directories every 15 minutes, which also catches changes under previously unwatched directories. A change can reparse the whole affected project. The stamp cache skips unchanged inventories. Python uses the standard AST. Tree-sitter handles JS/JSX, TS/TSX, Go, C/C++, C#, GDScript, Rust, Bash and Lua. Static edges are heuristic. Dynamic dispatch, overloads, imports, anonymous callbacks and generated code can be missing or misidentified. Uncalled functions are candidates for review. The loop estimate assumes equally sized loops and excludes called functions.

Source discovery uses Git tracked and nonignored files where available. Hidden paths, symlinks, common vendor, build and dependency directories, selected sensitive names and files above 512,000 bytes are skipped. Add project-relative shell globs, one per line, to `.codeatlasignore`. Secret detection is heuristic and limited to parsed functions. Cached records retain metadata, names and explanations, never source code. The code in the detail panel is read from disk or Git when you open it, so an old version that was never committed cannot be shown. Functions with a suspected secret stay hidden. Ignore rules do not erase past snapshots.

The small analyzer uses local Ollama at 127.0.0.1:11434 with `qwen2.5-coder:7b`. It skips the initial baseline, tests, suspected secrets and functions larger than 6,500 characters. No coding-agent hook or prompt is installed. Structural signatures ignore formatting and many renames. Similar functions can share a signature. New notes are keyed by function and dependency fingerprint. Notes whose fingerprints no longer match are marked stale. `CODEATLAS_CALLS` caps the notes the worker writes on its own in any 24 hours, including failed attempts. What you ask for in the dashboard is never capped. A single worker checks queued changes about once per minute. Override defaults in `~/.config/codeatlas.env` and restart the codeatlas service.

```ini
CODEATLAS_MODEL=qwen2.5-coder:7b
CODEATLAS_CALLS=20
CODEATLAS_QUIET=30
```

Set the cap to zero to disable inference. Override numeric thresholds in `thresholds.json` in the data directory using keys from `codeatlas/monitor.py`. Comparisons use adjacent snapshots and five-minute windows. Workload and instrumentation changes can affect results.

## Real measurements

CodeAtlas times its own API calls. Other applications need a telemetry source. An application with an existing OpenTelemetry launcher can export uncompressed OTLP/HTTP protobuf or JSON to `http://127.0.0.1:8741/v1/traces`. Set the resource's `service.name` or `codeatlas.project` to the exact project name. Supply `codeatlas.node` as `relative/path.py:Class.method`, or a unique function name via `code.function.name` or the span name. Generic HTTP route names may need mapping. Ambiguous spans and spans ending before the current snapshot are rejected. Matching parent and child IDs reveal runtime edges. Raw spans expire after seven days.

Throughput counts completed matching spans per second over five minutes. Latency is p95 inclusive duration. Dwell is averaged only from explicit `codeatlas.dwell_ms` values. Optional positive `codeatlas.input_size` values enable a rough scaling comparison with at least five samples at each of two sizes differing by a factor of two or more. Flame graphs approximate exclusive time by subtracting nested spans. Sampling, missing children, concurrency and instrumentation overhead affect interpretation.

The explicit Python profiling launcher runs a script in the invoking interpreter. Use the target application's environment with CodeAtlas on PYTHONPATH and the working directory expected by the script. It tracks up to about 5,000 main-thread Python calls and sends spans on exit. It adds overhead and cannot reliably identify exceptions or async suspension. Only launch programs you intend to run.

```sh
.venv/bin/python -m codeatlas profile 'Project name' /absolute/path/to/script.py
.venv/bin/python -m codeatlas coverage 'Project name' /path/to/coverage.json
.venv/bin/python -m codeatlas review 'Project name'
```

Coverage accepts coverage.py JSON with project-relative filenames for the current snapshot. Missing files stay unknown. A line hit in a function body counts as touched.

## Review agent

A strong model can check the alerts, charts and notes now and then. It gets Grafana's MCP server through its own config file, so coding agents never load those tools.

```sh
bash desktop/review/install.sh
.venv/bin/python -m codeatlas review 'Project name' --run
.venv/bin/python -m codeatlas approve draft-ID
```

`--run` starts Claude Opus once through your Claude Code login, which uses your plan and lets it read the project's code. Without `--run` the command only writes the evidence packet to `reviews/` in the data directory. The reviewer's Grafana account can read everything but can write only to the CodeAtlas drafts folder. `approve` copies a draft over the live charts, keeps the old version and logs it.

## Usage data

The agents panel reads unexpired 10,080-minute Codex windows from recent local token-count events in two configured homes. It never calls billing endpoints. The optional `python -m codeatlas claude-status` adapter accepts Claude status-line JSON on stdin and keeps only weekly usage and reset information. No agent settings are edited. Tokens per agent require explicit OTLP spans with `codeatlas.tokens`, `agent.name`, `session.id`, `codeatlas.module` and optionally `codeatlas.context`. No ownership is inferred from Git author names.

## Development

```sh
.venv/bin/python -m pip install pytest coverage ruff
.venv/bin/python -m pytest -q
.venv/bin/ruff check codeatlas tests
cd ui && npm ci && npm test && npm run build
```

The interface lives in `ui/` and is built into `codeatlas/static`, so installing CodeAtlas does not need Node. Rebuild after editing it.

The CodeAtlas source is MIT licensed. Grafana, React Flow, dagre, Lucide, highlight.js, lowlight, three.js, Prometheus, Tree-sitter grammars, models and other dependencies retain their respective licenses.

*Forgive me, Father, for I have vibecoded.*
