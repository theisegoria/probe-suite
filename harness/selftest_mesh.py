"""Prove the ladder discriminates before trusting a rung it reports.

Two halves, because a ladder can fail in two opposite directions.

Rejection: take each case's reference solution, break it in one specific
way per rung, and assert each mutant stops exactly where it should. A
ladder that reported rung 7 for everything, or rung 0 for everything, would
look identical to a working one in a summary table.

Acceptance: for each case, run a second reference written to share as
little as possible with the first, and assert it also reaches the top.
Mutants alone cannot catch a ladder tuned so tightly around one solution
that it fails every model for reasons that are the benchmark's fault.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from harness import build, ladder  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The first six breaks are the same text in every reference, so they are
# written once. Each case adds the breaks that depend on how its own
# reference builds and shades the surface.
# (label, expected rung reached, substitution)
def _mutants(open_surface, flat_shading, extra=()):
    return [
        ("unmodified reference", 7, None),
        ("does not compile", 0,
         ("int main() {", "int main() { this is not c++;")),
        ("compiles but exits non zero", 1,
         ("int main() {", "int main() { if (true) return 3;")),
        ("writes no geometry", 2,
         ('std::fopen("scene.obj", "w")', 'std::fopen("/dev/null", "w")')),
        ("open surface, not closed", 3, open_surface),
        ("closed but normals inward", 4,
         ("if (vol < 0)", "if (vol > 0)")),
    ] + list(extra) + [
        ("geometry right, renders nothing", 5,
         ('std::fopen("render.ppm", "wb")', 'std::fopen("/dev/null", "wb")')),
        ("renders a flat unlit silhouette", 6, flat_shading),
    ]


# Leaving out the last row and column of quads opens a swept grid.
_OPEN_GRID = (
    "for (int i = 0; i < NU; ++i)\n        for (int j = 0; j < NV; ++j) {\n            const int a",
    "for (int i = 0; i < NU - 1; ++i)\n        for (int j = 0; j < NV - 1; ++j) {\n            const int a")

# One entry per case. The alternates are independent solutions that must
# also reach the top. Not variations of the reference: different
# construction, different topology order, different renderer.
CASES = [
    {
        "case": "cases/mesh-render/mr-01.yaml",
        "reference": "harness/reference/mr-01.cpp",
        "mutants": _mutants(
            _OPEN_GRID,
            ("const double shade = 0.18 + 0.82 * lam;", "const double shade = 1.0; (void)lam;")),
        "alternates": [
            ("second reference, swept and painted", "harness/reference/mr-01b.cpp"),
        ],
    },
    {
        "case": "cases/mesh-render/mr-02.yaml",
        "reference": "harness/reference/mr-02.cpp",
        "mutants": _mutants(
            # Leave the south cap off.
            ("tris.push_back({south, ring(NS - 1, i + 1), ring(NS - 1, i)});", "(void)south;"),
            ("const double shade = 0.22 + 0.78 * lam;", "const double shade = 1.0; (void)lam;")),
        "alternates": [
            ("second reference, spun and culled", "harness/reference/mr-02b.cpp"),
        ],
    },
    {
        "case": "cases/mesh-render/mr-03.yaml",
        "reference": "harness/reference/mr-03.cpp",
        "mutants": _mutants(
            _OPEN_GRID,
            ("const double shade = 0.20 + 0.80 * lam;", "const double shade = 1.0; (void)lam;"),
            extra=[
                # Join the last ring to the first three vertices round, which
                # is what a frame that has turned on its way round the knot
                # does to the seam. Still closed, still genus one, still
                # outward: only the length of the seam's edges gives it away.
                ("closed but the seam is twisted", 4,
                 ("(i % NU) * NV + (j % NV)", "(i % NU) * NV + ((j + (i / NU) * 3) % NV)")),
            ]),
        "alternates": [
            ("second reference, parallel frame", "harness/reference/mr-03b.cpp"),
        ],
    },
]


def _report(ok, label, got, expect, why):
    print("  %s  %-34s rung %d (expected %d)%s"
          % ("ok  " if ok else "FAIL", label, got, expect,
             "" if ok else "   <- %s" % (why or "")))


def run_case(case):
    """Run one case's mutants and alternates. Returns the number of failures."""
    task = yaml.safe_load(open(os.path.join(ROOT, case["case"]), encoding="utf-8"))
    base = open(os.path.join(ROOT, case["reference"]), encoding="utf-8").read()
    print("%s  %s" % (task["id"], task.get("title", "")))

    failures = 0
    for label, expect, sub in case["mutants"]:
        src = base
        if sub:
            old, new = sub
            if old not in src:
                print("  SETUP FAIL  %-34s pattern not found in the reference" % label)
                failures += 1
                continue
            src = src.replace(old, new, 1)
        wd, c, r = build.build_and_run(src)
        try:
            res = ladder.evaluate(task, wd, c, r)
            ok = res["rung"] == expect
            failures += 0 if ok else 1
            _report(ok, label, res["rung"], expect, res["why"])
        finally:
            build.cleanup(wd)

    for label, path in case["alternates"]:
        src = open(os.path.join(ROOT, path), encoding="utf-8").read()
        wd, c, r = build.build_and_run(src)
        try:
            res = ladder.evaluate(task, wd, c, r)
            ok = res["rung"] == 7
            failures += 0 if ok else 1
            _report(ok, label, res["rung"], 7, res["why"])
        finally:
            build.cleanup(wd)
    return failures


def main():
    failures = 0
    for n, case in enumerate(CASES):
        if n:
            print()
        failures += run_case(case)

    print("\n%d mutant(s), %d alternate(s), %d failure(s)"
          % (sum(len(c["mutants"]) for c in CASES),
             sum(len(c["alternates"]) for c in CASES), failures))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
