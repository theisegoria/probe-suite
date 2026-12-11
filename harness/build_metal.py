"""Hand one Metal shader to the fixed host and collect what it drew.

The host is harness/metal_host.swift. It is compiled once per version of
its source and kept in the temporary directory, so the first render on a
machine takes a few seconds longer than the rest.

Nothing here judges anything. It reports what the host reported, and adds
one thing the host cannot say about itself: that it did not finish.
"""

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOST_SOURCE = os.path.join(HERE, "metal_host.swift")

HOST_BUILD_TIMEOUT = 300
RENDER_TIMEOUT = 90

# The frames the host writes, in the order it writes them.
FRAMES = ("lit", "culled", "relit")


class HostError(Exception):
    """The host could not be built or run. Never the shader's fault."""


def host():
    """Path to the compiled host, building it the first time it is asked for."""
    if sys.platform != "darwin":
        raise HostError("Metal needs macOS, and this is %s" % sys.platform)
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise HostError("swiftc not found: install the Xcode command line tools")
    with open(HOST_SOURCE, "rb") as fh:
        digest = hashlib.sha1(fh.read()).hexdigest()[:12]
    exe = os.path.join(tempfile.gettempdir(), "probe-metal-host-" + digest)
    if os.path.exists(exe):
        return exe
    scratch = "%s.%d" % (exe, os.getpid())
    cmd = [swiftc, "-O", "-swift-version", "5", HOST_SOURCE, "-o", scratch]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=HOST_BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise HostError("building the host timed out after %ds" % HOST_BUILD_TIMEOUT)
    if p.returncode != 0 or not os.path.exists(scratch):
        raise HostError("the host did not build:\n%s" % ((p.stderr or "") + (p.stdout or "")).strip())
    os.replace(scratch, exe)
    return exe


def available():
    """Can this machine render with Metal at all. Returns (yes, detail)."""
    try:
        exe = host()
    except HostError as e:
        return False, str(e).splitlines()[0]
    try:
        p = subprocess.run([exe, "--probe"], capture_output=True, text=True, timeout=30)
    except (subprocess.TimeoutExpired, OSError) as e:
        return False, "the host did not answer: %s" % e
    if p.returncode != 0:
        return False, (p.stderr or "no Metal device").strip().splitlines()[-1]
    return True, p.stdout.strip() or "a Metal device"


def light_of(task):
    """The unit vector the task's light points along."""
    x, y, z = (float(v) for v in task["draw"]["light"])
    n = math.sqrt(x * x + y * y + z * z)
    if n <= 0:
        raise ValueError("%s: draw.light has no length" % task.get("id", "task"))
    return x / n, y / n, z / n


def render(shader_text, task, keep_dir=None, size=None):
    """Run the host on one shader. Returns (workdir, result).

    The result is what the host wrote to result.json, with host_ok added.
    When the host did not finish, host_ok is false and host_why says how,
    and whatever stages it had already reported are still there.
    """
    exe = host()
    workdir = keep_dir or tempfile.mkdtemp(prefix="probe-metal-")
    os.makedirs(workdir, exist_ok=True)
    shader = os.path.join(workdir, "shader.metal")
    with open(shader, "w", encoding="utf-8") as fh:
        fh.write(shader_text)
    report = os.path.join(workdir, "result.json")
    if os.path.exists(report):
        os.remove(report)

    draw = task["draw"]
    cmd = [exe, shader, workdir, str(int(draw["vertices"])),
           str(int(size or draw.get("size", 512)))] + ["%.9g" % v for v in light_of(task)]
    why = None
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=RENDER_TIMEOUT)
        if p.returncode != 0:
            last = ((p.stderr or "") + (p.stdout or "")).strip().splitlines()
            why = "the host exited with status %d%s" % (
                p.returncode, ": " + last[-1] if last else "")
            if p.returncode < 0:
                why = "the host was killed by signal %d while it had the shader" % -p.returncode
            elif p.returncode in (2, 3):
                # The host's own complaints: bad arguments, no device.
                raise HostError(why)
    except subprocess.TimeoutExpired:
        why = "the host did not finish within %ds" % RENDER_TIMEOUT

    result = {}
    if os.path.exists(report):
        try:
            with open(report, encoding="utf-8") as fh:
                result = json.load(fh)
        except ValueError:
            result = {}
    result["host_ok"] = why is None and bool(result)
    if why is None and not result:
        why = "the host wrote no report"
    if why:
        result["host_why"] = why
    return workdir, result


def cleanup(workdir):
    shutil.rmtree(workdir, ignore_errors=True)
