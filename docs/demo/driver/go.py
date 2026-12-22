"""Run the walkthrough against a local canopy in demo mode (see README.md beside this file).

    python go.py all               # the walkthrough, act by act (walk.ALL), from a fresh demo dataset
    python go.py variation         # the second pass (walk.VARIATION), from a fresh dataset, into its own folder
    python go.py after             # five checks on the main run's data (walk.AFTER), each put back as it was
    python go.py from <act>        # go on from an act of the walkthrough, on the data as it stands
    python go.py <act> [<act> …]   # these acts only
    python go.py reseed            # only reset canopy's demo dataset
    python go.py publish           # render the run logs and copy the screenshots into docs/

`all` and `variation` start by resetting canopy's demo dataset (POST /admin/demo/reseed: everything in that canopy
is replaced by the seed) and their own run folder. Run it with the plugin's Python (plugin/.venv/bin/python): the
sessions' calls go through the plugin's own MCP server, which needs fastmcp.
"""
from __future__ import annotations

import os
import shutil
import sys
import time


def reseed() -> int:
    import api

    status, out = api.reseed()
    if status != 200:
        print(f"reseed refused ({status}): {out}\nIs canopy running with DEMO_MODE=true?")
        return 1
    print("canopy's demo dataset is reset.")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "reseed":
        return reseed()
    if argv[0] == "publish":
        import runlog

        return runlog.publish()
    if argv[0] == "variation":
        os.environ.setdefault("DEMO_RUN", "run-variation")
        os.environ.setdefault("DEMO_SHOTS", "0")
    import walk

    names = {"all": list(walk.ALL), "variation": list(walk.VARIATION), "after": list(walk.AFTER)}.get(argv[0]) or (
        list(walk.ALL[walk.ALL.index(argv[1]):]) if argv[0] == "from" else argv)
    if any((folder / ".git").exists() for folder in (walk.PLACE, *walk.PLACE.parents)):
        print(f"{walk.PLACE} is inside a git repository, where the learning suite's hub keeps no feature's files: "
              "set DEMO_WORK to a folder outside every repository.")
        return 1
    if argv[0] in ("all", "variation"):
        if reseed():
            return 1
        shutil.rmtree(walk.PLACE, ignore_errors=True)
    if argv[0] == "after":
        if not (walk.PLACE / "transcript.jsonl").exists():
            print(f"no run in {walk.PLACE}: `python go.py all` first")
            return 1
        (walk.PLACE / walk.AFTER_LOG).unlink(missing_ok=True)  # the checks' log starts afresh each time
    run = walk.live()
    try:
        for name in names:
            started = time.time()
            print(f"\n================ {name}")
            getattr(walk, name)(run)
            run.state.setdefault("done", []).append(name)
            run.save()
            print(f"================ {name}: ok ({time.time() - started:.0f}s)")
    finally:
        run.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
