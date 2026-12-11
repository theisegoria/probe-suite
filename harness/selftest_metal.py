"""Prove the Metal ladder discriminates, against Metal itself.

The same two halves as the mesh self test. Rejection: break the reference
shader in one specific way per rung and assert each mutant stops exactly
where it should. Acceptance: a second reference, written to share as little
as possible with the first, has to reach the top as well.

This one needs a Mac, because the only thing that can say what a Metal
shader draws is Metal. harness/selftest_metal_offline.py scores recordings
of these same runs on any machine. Rebuild them with:

    python3 harness/selftest_metal.py --record fixtures/metal

Recordings are made at 128 pixels to keep them small. The live run draws at
the size the task asks for.
"""

import argparse
import gzip
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from harness import build_metal, metal_ladder  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD_SIZE = 128

# (label, expected rung reached, substitution)
CASES = [
    {
        "case": "cases/metal/mt-01.yaml",
        "reference": "harness/reference/mt-01.metal",
        "mutants": [
            ("unmodified reference", 7, None),
            ("does not compile", 0,
             ("using namespace metal;", "using namespace metal;\nthis is not a shader;")),
            ("compiles, no fragment_main", 1,
             ("fragment float4 fragment_main(", "fragment float4 fragment_shader(")),
            ("needs a vertex buffer it is not given", 1,
             ("vertex VertexOut vertex_main(uint vid [[vertex_id]],",
              "struct VertexIn { float3 unused [[attribute(0)]]; };\n\n"
              "vertex VertexOut vertex_main(VertexIn extra [[stage_in]], uint vid [[vertex_id]],"),
             ("const float3 world = radial * MAJOR + normal * MINOR;",
              "const float3 world = radial * MAJOR + normal * MINOR + extra.unused;")),
            ("every vertex in one place", 2,
             ("const float3 world = radial * MAJOR + normal * MINOR;",
              "const float3 world = float3(0.0);")),
            ("half a torus", 3,
             ("const float u = TAU * float(i) / float(NU);",
              "const float u = 0.5 * TAU * float(i) / float(NU);")),
            ("depth range of another API", 3,
             # A projection that puts the near plane at -1, as OpenGL does,
             # with the planes drawn in close around the torus. Metal clips
             # everything nearer than the middle of that range, which with
             # these planes is 7.33 from the camera: the near third of the
             # torus, well past the inner edge of the hole.
             ("const float near = 0.1;\n    const float far = 50.0;",
              "const float near = 5.5;\n    const float far = 11.0;"),
             ("(view.z - near) * far / (far - near),",
              "((far + near) * view.z - 2.0 * far * near) / (far - near),")),
            ("flat colour, never lit", 4,
             ("const float shade = 0.2 + 0.8 * lam;", "const float shade = 1.0 + 0.0 * lam;")),
            ("wound inside out", 5,
             ("const int di = (corner == 1 || corner == 2 || corner == 4) ? 1 : 0;\n"
              "    const int dj = (corner == 2 || corner == 4 || corner == 5) ? 1 : 0;",
              "const int dj = (corner == 1 || corner == 2 || corner == 4) ? 1 : 0;\n"
              "    const int di = (corner == 2 || corner == 4 || corner == 5) ? 1 : 0;")),
            ("light written into the shader", 6,
             ("const float3 l = normalize(float3(uniforms.light));",
              "const float3 l = normalize(float3(0.5, 0.8, 0.35));")),
            ("float3 where the buffer is packed", 6,
             ("packed_float3 light;", "float3 light;")),
        ],
        "alternates": [
            ("second reference, matrices and a table", "harness/reference/mt-01b.metal"),
        ],
    },
]


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def mutate(base, subs):
    """Apply a mutant's substitutions. Returns (source, missing pattern)."""
    src = base
    for old, new in subs:
        if old not in src:
            return None, old
        src = src.replace(old, new, 1)
    return src, None


def _report(ok, label, res, expect):
    print("  %s  %-38s rung %d (expected %d)%s"
          % ("ok  " if ok else "FAIL", label, res["rung"], expect,
             "" if ok else "   <- %s" % (res["why"] or "")))
    numbers = metal_ladder.measurements(res)
    if numbers:
        print("        %s" % numbers)
    d = res.get("detail") or {}
    if not ok and d.get("diagnostics"):
        for line in d["diagnostics"].strip().splitlines()[:12]:
            print("        | %s" % line)


def _record(root, task_id, label, workdir, result):
    """Keep one run's report and frames, small enough to live in the repo."""
    dest = os.path.join(root, task_id, slug(label))
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    kept = {k: v for k, v in result.items() if k not in ("device", "host_why")}
    with open(os.path.join(dest, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(kept, fh, indent=1, sort_keys=True)
    for name in (result.get("frames") or {}).values():
        src = os.path.join(workdir, name)
        if os.path.exists(src):
            with open(src, "rb") as fin, gzip.GzipFile(
                    os.path.join(dest, name + ".gz"), "wb", mtime=0) as fout:
                fout.write(fin.read())


def run_case(case, record=None):
    task = yaml.safe_load(open(os.path.join(ROOT, case["case"]), encoding="utf-8"))
    base = open(os.path.join(ROOT, case["reference"]), encoding="utf-8").read()
    print("%s  %s" % (task["id"], task.get("title", "")))
    size = RECORD_SIZE if record else None

    runs = []
    for mutant in case["mutants"]:
        label, expect, subs = mutant[0], mutant[1], [s for s in mutant[2:] if s]
        src, missing = mutate(base, subs)
        if src is None:
            print("  SETUP FAIL  %-38s pattern not found in the reference: %r" % (label, missing[:40]))
            runs.append(False)
            continue
        runs.append((label, expect, src))
    for label, path in case["alternates"]:
        runs.append((label, 7, open(os.path.join(ROOT, path), encoding="utf-8").read()))

    failures = 0
    for run in runs:
        if run is False:
            failures += 1
            continue
        label, expect, src = run
        wd, result = build_metal.render(src, task, size=size)
        try:
            res = metal_ladder.evaluate(task, wd, result)
            ok = res["rung"] == expect
            failures += 0 if ok else 1
            _report(ok, label, res, expect)
            if record and ok:
                _record(record, task["id"], label, wd, result)
        finally:
            build_metal.cleanup(wd)
    return failures


def main():
    ap = argparse.ArgumentParser(description="Self test the Metal ladder against Metal.")
    ap.add_argument("--record", metavar="DIR",
                    help="keep each run's report and frames under DIR, at %d pixels" % RECORD_SIZE)
    ap.add_argument("--case", action="append", default=[], help="only this case id")
    a = ap.parse_args()

    ok, detail = build_metal.available()
    if not ok:
        print("cannot run the Metal self test here: %s" % detail)
        sys.exit(2)
    print("Metal device: %s\n" % detail)

    cases = [c for c in CASES
             if not a.case or os.path.splitext(os.path.basename(c["case"]))[0] in a.case]
    if not cases:
        sys.exit("no case matched")
    failures = 0
    for n, case in enumerate(cases):
        if n:
            print()
        failures += run_case(case, record=a.record)

    print("\n%d mutant(s), %d alternate(s), %d failure(s)"
          % (sum(len(c["mutants"]) for c in cases),
             sum(len(c["alternates"]) for c in cases), failures))
    if a.record:
        print("recordings written under %s" % a.record)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
