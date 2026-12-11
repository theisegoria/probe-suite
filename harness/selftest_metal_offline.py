"""Score the Metal ladder against recorded frames, with no Mac.

The live self test needs Metal. So what the host reported and the frames it
drew, for the reference, the second reference and every mutant, are recorded
once on a machine that has it, and this scores them. That covers every
rung: a failed compile or a failed pipeline is a report with no frames, and
the ladder reads it the same way live.

The recordings are in fixtures/metal/<case>/<run>/. Rebuild them with:

    python3 harness/selftest_metal.py --record fixtures/metal

Every run the live self test makes has to have a recording, and the other
way round, so a mutant added there and never recorded fails here.
"""

import gzip
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from harness import metal_ladder, selftest_metal  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "fixtures", "metal")


def unpack(folder, workdir):
    """Lay one recording out the way the host leaves a working directory."""
    with open(os.path.join(folder, "result.json"), encoding="utf-8") as fh:
        result = json.load(fh)
    for name in (result.get("frames") or {}).values():
        with gzip.open(os.path.join(folder, name + ".gz"), "rb") as fin, \
                open(os.path.join(workdir, name), "wb") as fout:
            fout.write(fin.read())
    return result


def main():
    failures = total = 0
    for n, case in enumerate(selftest_metal.CASES):
        task = yaml.safe_load(open(os.path.join(ROOT, case["case"]), encoding="utf-8"))
        if n:
            print()
        print("%s  %s" % (task["id"], task.get("title", "")))
        expected = [(m[0], m[1]) for m in case["mutants"]] + \
                   [(label, 7) for label, _path in case["alternates"]]
        base = os.path.join(FIXTURES, task["id"])
        wanted = {selftest_metal.slug(label) for label, _ in expected}
        have = set(os.listdir(base)) if os.path.isdir(base) else set()
        for stray in sorted(have - wanted):
            print("  FAIL  %-38s a recording no run asks for" % stray)
            failures += 1

        for label, expect in expected:
            total += 1
            folder = os.path.join(base, selftest_metal.slug(label))
            if not os.path.exists(os.path.join(folder, "result.json")):
                print("  FAIL  %-38s no recording" % label)
                failures += 1
                continue
            wd = tempfile.mkdtemp(prefix="probe-metal-offline-")
            try:
                result = unpack(folder, wd)
                res = metal_ladder.evaluate(task, wd, result)
            finally:
                shutil.rmtree(wd, ignore_errors=True)
            ok = res["rung"] == expect
            failures += 0 if ok else 1
            print("  %s  %-38s rung %d (expected %d)%s"
                  % ("ok  " if ok else "FAIL", label, res["rung"], expect,
                     "" if ok else "   <- %s" % (res["why"] or "")))

    print("\n%d recorded run(s), %d failure(s)" % (total, failures))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
