# The driver behind the walkthrough

These scripts ran [the walkthrough](../README.md) against a live local canopy and produced its run logs and
screenshots. They are evidence and a way to run it again, not a product feature: nothing in `backend/`,
`frontend/` or `plugin/` depends on them, and CI does not run them.

## What runs for real, and what is stood in

| For real | Stood in |
|---|---|
| canopy's API and database (SQLite, the seeded `ecommerce` demo dataset) | Jira, GitHub and Drive: canopy's own offline demo connectors |
| The dashboard, for every screenshot (Chromium through Playwright) | A person clicking: each person's act is the REST call the dashboard makes at that place, with that person's login |
| canopy's plugin: its real MCP server over stdio, one per session, with that person's agent token | Claude: no model runs. What a model would write is fixed content: the PRD, the design and the code in `fixture/`, a review's findings and the validation cases' steps in `walk.py` |
| The learning suite's hub: its real scripts and its real hooks, called as Claude Code calls them (`SessionStart`, a `PreToolUse` and a `PostToolUse` event around each MCP call the hub prints, `UserPromptSubmit` for what the person says) | Claude Code itself: the driver plays the session, makes each call the hub prints, and gives the hooks their events. The house checker's finish is its `SubagentStop` event alone |
| git, in a small repository made for the run; the stories' tests, with pytest | The pull requests: there is no GitHub repository. A pull request's state (open, merged, approved or not, and by whom) is what the script gives canopy's `ingest_github_pull_requests` tool: nobody reviews or merges anything |
| | The suite's Google Drive context store: a local folder (`RULEBOOK_CACHE`). Nobody's Drive is read or written |

So the run shows what the two products do with each other's calls and answers, and what people are asked and
refused. It does not show how well a model follows the suite's instructions.

Not every call has the hub's hooks around it. `live.py` puts them around each call the hub prints
(`through`): the `PreToolUse` event where the suite's `hooks.json` routes one to the tool (no read has one,
and not every write), then the call, then `PostToolUse`. These go to canopy's MCP server without them
(`canopy`, `saved`): each session's handshake and its reads of canopy's levels, the reads that open the
feature in a session (the four at the start of act 4.2 and the second person's first in act 5.8: the script
gives the hub each answer with `--answer`), `link_repository`, the pull requests' state, the session of act 7
(which has no suite), and four tries that show canopy refusing a session (`set_dev_profile` in act 2,
`transition_adr` in 4.4, `finalize_draft_plan` in 4.6, `update_outcome` in 6.6).
[RUN-LOG-after.md](../RUN-LOG-after.md) has what a session with the suite meets at each of those four: the
suite routes no hook to two of them, its hook lets a third pass, and it holds the last itself.

## What you need

- canopy running locally in demo mode: the backend on `:8000` with `DEMO_MODE=true` in `.env`, and for the
  screenshots the frontend on `:5173` (the root [README](../../../README.md), "Quickstart": option B, with
  option A's `DEMO_MODE=true` line added to `.env`).
  **Use a throwaway database: `all` and `variation` replace everything in that canopy with the demo dataset.**
- The plugin's Python environment (`plugin/.venv`, `pip install -r plugin/mcp_server/requirements.txt`), with
  `pytest` added to it (`pip install pytest`): the sessions' calls go through the plugin's own MCP server, and
  the stories' tests run with the same Python.
- The learning suite checked out beside this repository (`../learning` from the repository's root), or anywhere
  with `LEARNING_SUITE=<path>`. It is only read. The run was made at its commit `21236e6` (every plugin at
  0.37.0).
- For screenshots: Node with the `playwright` package and its Chromium. `DEMO_SHOTS=0` runs without them.
- For `publish`: any Python 3; with Pillow installed the screenshots are saved with a 128-colour palette (a
  third of the size).

## Run it

```bash
cd docs/demo/driver
../../../plugin/.venv/bin/python go.py all         # the walkthrough: 40 steps, about five minutes
../../../plugin/.venv/bin/python go.py after       # five checks on the data `all` left, each put back as it was (see below)
../../../plugin/.venv/bin/python go.py variation   # the variation: a second person reviews; a merge with no approval
python3 go.py publish                              # ../RUN-LOG.md, ../RUN-LOG-variation.md, ../RUN-LOG-after.md, ../../images/demo/*.png
```

`go.py from <step>` goes on from a step on the data as it stands, and `go.py <step> …` runs single steps.
The steps' names are `walk.ALL`: 40 of them, which make up the walkthrough's eight acts.

| Setting | Default | What it is |
|---|---|---|
| `DEMO_WORK` | `canopy-demo` in the temp folder | Where a run keeps its files: logins, each person's checkout and plugin cache, the transcript, the screenshots. **It must be outside every git repository**: the suite's hub keeps a feature's files out of code repositories, and with its cache inside one it moves to a temp folder of its own. `go.py` refuses such a folder |
| `DEMO_RUN` | `run` (`run-variation` for the variation) | The run's folder inside it |
| `DEMO_SHOTS` | on (`0` for the variation) | Screenshots |
| `CANOPY_API_BASE_URL`, `CANOPY_DASHBOARD_URL` | `http://127.0.0.1:8000`, `http://127.0.0.1:5173` | Where canopy is |
| `CANOPY_PLUGIN_PYTHON` | `plugin/.venv/bin/python` | The Python that runs the plugin's MCP server |
| `LEARNING_SUITE` | `../learning` beside the repository | The suite's checkout |

## The files

| File | What it is |
|---|---|
| `walk.py` | The steps, in order: who acts, the calls, and what is shown. `ALL` is the walkthrough, `VARIATION` the variation, `AFTER` the checks made after the main run. It also holds the stood-in reviews' findings and the validation cases' steps |
| `live.py` | A session: the plugin's MCP server, the hub's scripts and hooks around each call, the transcript |
| `api.py` | canopy's REST API as a named person (`python api.py --as=<email> METHOD /path '{json}'`) |
| `cmcp.py` | One call of canopy's MCP server as a person's agent token, for trying a tool by hand |
| `shot.js` | A screenshot of a dashboard page as a person |
| `runlog.py` | The transcript as Markdown, and `publish` |
| `go.py` | The runner |
| `fixture/` | What the model would have written: the stories and criteria, the PRD, the design, the code and tests of both stories, the run recipe, the lessons |

Every step lands in the run's `transcript.jsonl` with all of each answer; the published logs cut answers
short and name a session's reads without their answers.

The place named beside a person's act (for example *Team → Sprints → Add*) is the script's own note of where
the dashboard makes that call; canopy does not send it. Ten of those notes were corrected in the published
logs after the run (eight in `RUN-LOG.md`, two in `RUN-LOG-variation.md`), to the labels the dashboard uses,
and `walk.py` carries the corrected ones. Nothing else in the logs differs from what `runlog.py` renders
from the run's transcripts.

`go.py after` makes five checks that the walkthrough and the gap register cite and the acts do not make: what
a session with the suite meets at the four tries above, a task linked to its decision, where the rule from a
lesson reaches, the outcome's check alert, and who may plan the project. It needs the data and the run folder
that `all` left, so it runs after `all` and before `variation`, which resets the dataset. Three of the checks
change something and put it back at their end, so `after` can be run again. One has the hub record canopy's
rules, on a copy of the plugin cache that it removes, so the run's own cache stays as the run left it. Each
time `after` starts its transcript afresh (`transcript-after.jsonl` in the main run's folder), and `publish`
renders that as [RUN-LOG-after.md](../RUN-LOG-after.md). The published checks were made on a copy of the main
run's database all the same: canopy was started on the copy for them.
