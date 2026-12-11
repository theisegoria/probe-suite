"""The iteration loop for the Metal arm.

The model writes one Metal Shading Language file, the fixed host compiles
it and draws with it, and whatever failed comes back as structured text
plus the frames. Then it tries again. What is recorded is the rung reached
at every iteration, exactly as the mesh loop records it.

Feedback states what failed and by how much. It never says how to fix it.

This needs a Mac. The host is harness/metal_host.swift, and it is the only
part that touches Metal.
"""

import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from harness import build_metal, metal_ladder  # noqa: E402
from suite.mesh_loop import to_png  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, "runs")
RESULTS = os.path.join(ROOT, "results")

SYSTEM = """You are writing a single Metal Shading Language source file. A fixed host
program compiles it at run time and draws with it. You may include
<metal_stdlib> and nothing else.

Reply with the complete source file and nothing else: no prose, no
explanation, no markdown fence. The first line of your reply must be the
first line of the shader."""

FENCE_TAGS = ("", "metal", "msl", "cpp", "c++", "c", "objc", "objective-c")


def extract_source(reply):
    """Take the shader out of a reply, whether or not it was fenced."""
    if not reply:
        return ""
    s = reply.strip()
    if "```" in s:
        parts = s.split("```")
        for i in range(1, len(parts), 2):
            block = parts[i]
            if "\n" in block:
                first, rest = block.split("\n", 1)
                if first.strip().lower() in FENCE_TAGS:
                    return rest
                return block
    return s


def run_task(task, adapter, max_iterations, tag, keep_root):
    history = []
    conversation = [{"role": "user", "content": SYSTEM + "\n\nTASK\n" + task["prompt"].strip()}]

    for it in range(1, max_iterations + 1):
        reply = adapter.send(conversation, case_id="%s-i%02d" % (task["id"], it))
        if reply is None:
            return None                      # manual adapter is waiting for a paste
        conversation.append({"role": "assistant", "content": reply})

        workdir = os.path.join(keep_root, "%s-i%02d" % (task["id"], it))
        os.makedirs(workdir, exist_ok=True)
        wd, host_result = build_metal.render(extract_source(reply), task, keep_dir=workdir)
        result = metal_ladder.evaluate(task, wd, host_result)

        frames = []
        for name in build_metal.FRAMES:
            ppm = os.path.join(wd, metal_ladder.FRAME_FILES[name])
            if os.path.exists(ppm):
                frames.append((name, to_png(ppm) or ppm))
        history.append({"iteration": it, "rung": result["rung"],
                        "stopped_at": result["stopped_at"], "why": result["why"],
                        "workdir": wd, "frame": frames[0][1] if frames else None,
                        "frames": dict(frames)})

        print("    iteration %-2d  rung %d/7%s" % (it, result["rung"],
              "" if result["rung"] == 7 else "  %s" % (result["why"] or "")))
        if result["rung"] == 7:
            break

        note = metal_ladder.feedback(result, task)
        if frames:
            note += ("\n\nThe frames the host drew with your shader: %s. The first has "
                     "culling off, the second culls back faces, and the third has the "
                     "light mirrored left to right. Look at them: the numbers above "
                     "describe them, but the pictures are the thing you are being "
                     "judged on." % ", ".join(path for _name, path in frames))
        note += "\n\nReply with the complete corrected source file and nothing else."
        conversation.append({"role": "user", "content": note})

    rungs = [h["rung"] for h in history]
    converged = next((h["iteration"] for h in history if h["rung"] == 7), None)
    return {"task": task["id"], "title": task.get("title", ""),
            "iterations": len(history), "converged_at": converged,
            "best_rung": max(rungs) if rungs else 0,
            "final_rung": rungs[-1] if rungs else 0,
            "regressed": any(b < a for a, b in zip(rungs, rungs[1:])),
            "history": history}


def main():
    ap = argparse.ArgumentParser(description="Run the Metal shader loop.")
    ap.add_argument("--adapter", default="manual", choices=["manual", "mock", "anthropic", "openai"])
    ap.add_argument("--model", default="paste")
    ap.add_argument("--task", action="append", default=[])
    ap.add_argument("--max-iterations", type=int, default=5)
    ap.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    ap.add_argument("--tag", default=None)
    a = ap.parse_args()

    ok, detail = build_metal.available()
    if not ok:
        sys.exit("cannot run the Metal loop here: %s" % detail)

    from suite import adapters, run as runmod
    cfg = runmod.load_config(a.config).get("models", {}).get(a.model, {"model": a.model})
    tag = a.tag or "metal-%s-%s" % (a.model, dt.datetime.now().strftime("%Y%m%d-%H%M"))
    adapter = adapters.build(a.adapter, cfg, tag)

    case_dir = os.path.join(ROOT, "cases", "metal")
    tasks = []
    for f in sorted(os.listdir(case_dir)):
        if f.endswith((".yaml", ".yml")):
            t = yaml.safe_load(open(os.path.join(case_dir, f), encoding="utf-8"))
            if not a.task or t["id"] in a.task:
                tasks.append(t)
    if not tasks:
        sys.exit("no tasks matched")

    keep_root = os.path.join(RUNS, tag, "work")
    os.makedirs(keep_root, exist_ok=True)
    out = []
    for t in tasks:
        print("  %s  %s" % (t["id"], t.get("title", "")))
        res = run_task(t, adapter, a.max_iterations, tag, keep_root)
        if res:
            out.append(res)

    if out:
        os.makedirs(RESULTS, exist_ok=True)
        path = os.path.join(RESULTS, tag + ".json")
        json.dump({"tag": tag, "model": a.model, "adapter": a.adapter,
                   "when": dt.datetime.now().isoformat(timespec="seconds"),
                   "tasks": out}, open(path, "w", encoding="utf-8"), indent=1)
        print("\n  %-8s %-22s %-9s %-11s %s" % ("task", "title", "best rung", "converged", "regressed"))
        for r in out:
            print("  %-8s %-22s %-9s %-11s %s"
                  % (r["task"], r["title"][:22], "%d/7" % r["best_rung"],
                     ("iteration %d" % r["converged_at"]) if r["converged_at"] else "no",
                     "yes" if r["regressed"] else "no"))
        print("\n  results/%s.json" % tag)
    if getattr(adapter, "pending", None):
        print("\n  %d prompt(s) waiting for a reply in runs/%s/" % (len(adapter.pending), tag))


if __name__ == "__main__":
    main()
