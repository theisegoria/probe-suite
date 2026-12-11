"""Prove the jeep ladder discriminates before trusting a rung it reports.

Two halves, because a ladder can fail in two opposite directions.

Rejection: one mutant per rung, each a plausible way a real submission goes
wrong. A program that will not build, one that dies, one that writes
nothing, a vehicle that will not sit still, one that will not move, one
that moves but cannot follow the course, and one that gets round but takes
all day. Each has to stop exactly where it should.

Acceptance: a second reference written to share as little as possible with
the first, including the opposite wheel numbering, which must also reach
the top. Mutants alone cannot catch a ladder tuned so tightly around one
solution that it fails every model for reasons that are the benchmark's
fault.

Every case gets both halves. The rungs are the same for all of them, so the
first four mutants are too. The last three are each case's own, because
what "cannot follow the course" means depends on the course: on jd-02 it is
a gate taken on the wrong side and a vehicle that arrives but never stops,
on jd-03 a vehicle that never backs up, one that stalls on the climb and
one that backs out of the end of the lane.

Pass --record DIR to save each run's trace, which is how the fixtures for
the offline test are made. jd-01's go straight into DIR, where they have
always been, and every other case's into DIR/<case id>. Pass --case ID,
more than once if you like, to run only some of the cases.
"""

import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from harness import build_jeep, jeep_ladder, physx_env  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The four ways of going wrong that do not depend on the course. Every
# reference is written so that these patterns occur in it exactly as here.
# (label, expected rung reached, substitution)
COMMON = [
    ("unmodified reference", 7, None),
    ("does not compile", 0,
     ("int main() {", "int main() { this is not c++;")),
    ("compiles but exits non zero", 1,
     ("int main() {", "int main() { if (true) return 3;")),
    ("writes no trajectory", 2,
     ('std::fopen("trace.csv", "w")', 'std::fopen("/dev/null", "w")')),
    ("spawned too high, still falling", 3,
     ("PxVec3(0.0f, 0.95f, 0.0f)", "PxVec3(0.0f, 9.0f, 0.0f)")),
]

NO_THROTTLE = ("never applies throttle", 4,
               ("gVehicle.mCommandState.throttle = throttle;",
                "gVehicle.mCommandState.throttle = 0.0f;"))

# Each case: the task, the reference its mutants are cut from, the mutants,
# and the independent solutions that must also reach the top.
CASES = [
    {
        "case": "cases/jeep/jd-01.yaml",
        "reference": "harness/reference/jd-01.cpp",
        "mutants": COMMON + [
            NO_THROTTLE,
            ("steers the wrong way", 5,
             ("steer = std::clamp(err / (35.0f * PxPi / 180.0f), -1.0f, 1.0f);",
              "steer = std::clamp(-err / (35.0f * PxPi / 180.0f), -1.0f, 1.0f);")),
            ("gets round, but far too slowly", 6,
             ("const float settleUntil = 2.0f;", "const float settleUntil = 55.0f;")),
        ],
        "alternates": [
            ("second reference, pure pursuit", "harness/reference/jd-01b.cpp"),
        ],
    },
    {
        "case": "cases/jeep/jd-02.yaml",
        "reference": "harness/reference/jd-02.cpp",
        "mutants": COMMON + [
            NO_THROTTLE,
            # The second gate mirrored, so the vehicle passes it 6 m away.
            ("passes a gate on the wrong side", 5,
             ("{-3.0f, 26.0f, 2.0f}", "{3.0f, 26.0f, 2.0f}")),
            # Stops stepping the moment it is inside the last waypoint, still
            # moving. Without the stop check this would reach rung 7.
            ("reaches the box but never stops", 6,
             ("if (inBox && stillTicks >= 45) done = true;",
              "if (inBox) done = true;")),
        ],
        "alternates": [
            ("second reference, pure pursuit", "harness/reference/jd-02b.cpp"),
        ],
    },
    {
        "case": "cases/jeep/jd-03.yaml",
        "reference": "harness/reference/jd-03.cpp",
        "mutants": COMMON + [
            # Skips the waypoint behind it and sets off forwards: it drives
            # and steers perfectly well and never backs up.
            ("never selects reverse", 4,
             ("int wp = 0;", "int wp = 1;")),
            # Holds top gear instead of leaving the choice to the gearbox.
            ("stalls on the climb in top gear", 5,
             ("static const PxU32 kForwardGear = "
              "PxVehicleEngineDriveTransmissionCommandState::eAUTOMATIC_GEAR;",
              "static const PxU32 kForwardGear = 5;")),
            # Keeps reversing 8 m past the first waypoint.
            ("backs out of the end of the lane", 6,
             ("(pose.p.z <= a.z + 0.5f)", "(pose.p.z <= a.z - 8.0f)")),
        ],
        "alternates": [
            ("second reference, manual gears", "harness/reference/jd-03b.cpp"),
        ],
    },
]


def _slug(label):
    return "".join(c if c.isalnum() else "-" for c in label).strip("-").lower()


def _report(ok, label, got, expect, why):
    print("  %s  %-34s rung %d (expected %d)%s"
          % ("ok  " if ok else "FAIL", label, got, expect,
             "" if ok else "   <- %s" % (why or "")))


def record_dir(into, case_id):
    """Where a case's traces are kept: jd-01's where they always were."""
    if not into:
        return None
    path = into if case_id == "jd-01" else os.path.join(into, case_id)
    os.makedirs(path, exist_ok=True)
    return path


def run_case(case, record):
    """Run one case's mutants and alternates. Returns the number of failures."""
    task = yaml.safe_load(open(os.path.join(ROOT, case["case"]), encoding="utf-8"))
    base = open(os.path.join(ROOT, case["reference"]), encoding="utf-8").read()
    assets = task.get("assets")
    into = record_dir(record, task["id"])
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
        wd, c, r = build_jeep.build_and_run(src, assets=assets)
        try:
            res = jeep_ladder.evaluate(task, wd, c, r)
            ok = res["rung"] == expect
            failures += 0 if ok else 1
            _report(ok, label, res["rung"], expect, res["why"])
            _record(into, wd, label, expect)
        finally:
            build_jeep.cleanup(wd)

    for label, path in case["alternates"]:
        src = open(os.path.join(ROOT, path), encoding="utf-8").read()
        wd, c, r = build_jeep.build_and_run(src, assets=assets)
        try:
            res = jeep_ladder.evaluate(task, wd, c, r)
            ok = res["rung"] == 7
            failures += 0 if ok else 1
            _report(ok, label, res["rung"], 7, res["why"])
            _record(into, wd, label, 7)
        finally:
            build_jeep.cleanup(wd)
    return failures


def main():
    ap = argparse.ArgumentParser(description="Prove the jeep ladder discriminates.")
    ap.add_argument("--record", metavar="DIR", default=None,
                    help="save each run's trace here, to build the offline fixtures")
    ap.add_argument("--case", metavar="ID", action="append", default=None,
                    help="run only this case, for example jd-02 (repeatable)")
    args = ap.parse_args()

    cases = CASES
    if args.case:
        known = [os.path.splitext(os.path.basename(c["case"]))[0] for c in CASES]
        unknown = [i for i in args.case if i not in known]
        if unknown:
            ap.error("no such case: %s (there are %s)"
                     % (", ".join(unknown), ", ".join(known)))
        cases = [c for c, i in zip(CASES, known) if i in args.case]

    try:
        physx_env.describe()
    except physx_env.PhysXMissing as e:
        print("\ncannot run the jeep self test:\n  %s\n" % e)
        return 2

    mutants = sum(len(c["mutants"]) for c in cases)
    alternates = sum(len(c["alternates"]) for c in cases)
    print("\njeep ladder self test: %d mutants of the references, %d case(s)\n"
          % (mutants, len(cases)))
    failures = 0
    for n, case in enumerate(cases):
        if n:
            print()
        failures += run_case(case, args.record)

    print("\n%d mutant(s), %d alternate(s), %d failure(s)"
          % (mutants, alternates, failures))
    return 1 if failures else 0


def _record(into, workdir, label, expect):
    """Keep the trace, gzipped, so the offline test can score it without PhysX."""
    if not into:
        return
    src = os.path.join(workdir, "trace.csv")
    if not os.path.exists(src):
        return
    import gzip
    dst = os.path.join(into, "%s.csv.gz" % _slug(label))
    with open(src, "rb") as fh, gzip.open(dst, "wb") as out:
        shutil.copyfileobj(fh, out)
    print("        recorded %s (expects rung %d)" % (os.path.basename(dst), expect))


if __name__ == "__main__":
    sys.exit(main())
