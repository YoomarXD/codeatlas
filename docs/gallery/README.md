# CodeAtlas gallery

A live map of your code: what runs, what is slow, and what your agents changed. All pictures use sample projects.

Every picture below comes from `make.py`, which runs the real app on sample projects. Back to the [project README](../../README.md).


![Opening two boxes, following a name to its function, then going back hour by hour](clip.webp)

### A quick tour

![A quick tour of Code Atlas, played on its own code, with a caption for each stop](quick-tour.webp)

Four stops on Code Atlas's own code, each with a caption. Pause it or step through it.

## Read an arrow at a glance

### Three signals, one job each

![Three signals, one job each](hotspots.webp)

Thick runs often. Solid is committed, dotted was only seen running, dashed is not committed yet. Blue is fast, and it warms to red as calls get slow.

### Point at one to have it explained

![Point at one to have it explained](arrow.webp)

How often it ran, where the call was found, and how slow it is. The card never covers either end.

### Numbers on the arrows

![Numbers on the arrows](numbers.webp)

Calls and latency, when you want them.

### Repeated words share a label

![Repeated words share a label](words.webp)

Click a node to see what its arrows do and how many share each word.

### Calls the code doesn't show

![Calls the code doesn't show](dotted.webp)

Callbacks, events and web routes appear as dotted lines when a trace reveals them.

## Around your code

### Everything your code depends on

![Everything your code depends on](around.webp)

Docker services hold their code and show live status. Third-party packages share one Libraries box. Services, other projects and binaries keep their own boxes.

### System services

![System services](running.webp)

What the project runs and needs on this computer, with timers and live status. It finds them by watching ports.

### Your code, apart from its packages

![Your code, apart from its packages](stack.webp)

A virtual environment inside the project never counts as yours.

### Game assets on the map

![Game assets on the map](assets.webp)

Scenes, images, sounds and models, with arrows from the code that loads them.

### Previews

![Previews](model.webp)

Pictures, sounds and 3D models show up when you point at them.

### Inside a config file

![Inside a config file](config.webp)

Highlighted, and without the values of passwords and keys.

### Third-party code

![Third-party code](library.webp)

Opens to the parts you use. One click shows all of it, with the rest in gray.

### Binaries from Ghidra

![Binaries from Ghidra](binary.webp)

Names update while agents work. Fresh ones have a purple edge.

### Ask out loud

![Ask out loud](voice.webp)

"Who uses attribution?" A voice assistant lights up the answer.

## Explain it, or have it explained

### Rough architecture

![Rough architecture](rough.webp)

See the major blocks, expand one on demand, or jump straight to its code and notes.

### Explainer on focus

![Explainer on focus](explainer.webp)

A short explanation appears next to the map when you select a function.

### Tours from an agent

![Tours from an agent](walkthrough.webp)

Ask how something works, and an agent walks you through it on the map, down to the lines. Pause it or step through.

### Send it back with a note

![Send it back with a note](sendback.webp)

A question mark means nobody knows what this is. Write what you know, and the local model looks again.

### What does this style mean?

![What does this style mean?](dictionary.webp)

With the legend picker on, a click only explains the look of one thing.

## What changed while you were away

### Go back hour by hour

![Go back hour by hour](time.webp)

Each bar is an hour, colored by agent. What changed lights up: green for added, purple for changed, red for removed.

### The full list

![The full list](step.webp)

Who changed what in that hour, and when. Every name is a link.

### Before and after

![Before and after](compare.webp)

Compare any version with the one before it. The map zooms to what changed.

## Look inside

### Names are links, code is highlighted

![Names are links, code is highlighted](panel.webp)

Click any function, file or folder that is mentioned, and the map flies there.

### Function card

![Function card](hover.webp)

What it does, its cost, its timing, who changed it, and notes from agents.

### Box card

![Box card](box.webp)

A preview of what is inside, with its alerts and its busiest function.

### Inside a file

![Inside a file](open.webp)

Each node names the agent that changed it last. A warm glow marks a hot spot.

### Guided tour

![Guided tour](tour.webp)

Walks through the code in reading order, starting where a flow begins.

## Color it, arrange it

### Six ways to color

**Hot paths**

![Hot paths](color-hot.webp)

**Changes**

![Changes](color-changes.webp)

**Churn**

![Churn](color-churn.webp)

**Test coverage**

![Test coverage](color-coverage.webp)

**Uncalled code**

![Uncalled code](color-code.webp)

**Agents**

![Agents](color-agents.webp)

### Four layouts

**Left to right**

![Left to right](layout-LR.webp)

**Top to bottom**

![Top to bottom](layout-TB.webp)

**Condensed**

![Condensed](layout-condensed.webp)

**Grouped**

![Grouped](layout-grouped.webp)

### Tight layouts stay readable

![Tight layouts stay readable](packed.webp)

Where boxes are packed, arrows wait until you point at one.

### Big projects stay calm

![Big projects stay calm](big.webp)

Thousands of functions start as a handful of boxes.

### Suggested split

![Suggested split](split.webp)

Crowded files get a suggestion based on who calls whom. You decide.

## Keep an eye on things

### Disagree with a finding

![Disagree with a finding](feedback.webp)

Give a reason and choose what to mute. Review or undo the decision from Alerts.

### Alerts

![Alerts](alerts.webp)

Click one to fly to the problem. It closes itself once fixed.

### Agents and limits

![Agents and limits](agents.webp)

How often each agent's work was redone, and how much of its week is used.

### Where time goes

![Where time goes](flame.webp)

Wider means more time. Click a box to zoom in.

### Live numbers

![Live numbers](stats.webp)

Hidden until you ask for them.

### All charts

![All charts](charts.webp)

The standard Grafana page, one click away.

### Quiet by default

![Quiet by default](settings.webp)

Only a possible secret interrupts you, unless you switch on more.

## Get around

### What to show

![What to show](switches.webp)

Every layer in one panel. Press L.

### Search

![Search](search.webp)

Press / and type. The map opens the way there.

### Mini map

![Mini map](minimap.webp)

Drag to move, click to jump, point to preview. It steps back when a node lies under it.

### Projects

![Projects](projects.webp)

A red dot means open alerts.
