"""Tests for the parts of the harness that are not ladders.

The ladder self tests prove the scoring discriminates. Nothing proved the
supporting code works, and it is the supporting code that decides whether
a submission is even reachable: a trace predicate that measures tilt wrongly
fails everybody, and an SDK finder that gives up on a valid checkout means
the benchmark simply does not run.

    python3 harness/selftest_tools.py
"""

import contextlib
import datetime as dt
import io
import math
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import fit_jeep, image, mesh, metal_ladder, physx_env, trace as tr  # noqa: E402
from suite import refresh, sources  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

results = []


def check(label, got, want, tol=None):
    if tol is None:
        ok = got == want
    else:
        ok = abs(got - want) <= tol
    results.append((label, ok, got, want))
    return ok


def near(label, got, want, tol):
    return check(label, got, want, tol)


# ------------------------------------------------------------ fit_jeep

def write_obj(path, verts, faces):
    with open(path, "w", encoding="utf-8") as fh:
        for v in verts:
            fh.write("v %.6f %.6f %.6f\n" % tuple(v))
        for f in faces:
            fh.write("f %s\n" % " ".join(str(i + 1) for i in f))


def unit_box(sx, sy, sz):
    """A box, as eight corners and twelve triangles."""
    v = [(x * sx / 2, y * sy / 2, z * sz / 2)
         for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    f = []
    for q in quads:
        f.append((q[0], q[1], q[2]))
        f.append((q[0], q[2], q[3]))
    return v, f


def test_fit_jeep(tmp):
    # The shipped asset is already fitted, so fitting it again must be a
    # fixed point. If this drifts, every future re-fit drifts with it.
    verts, faces = fit_jeep.read_obj(os.path.join(ROOT, "assets", "jeep.obj"))
    out, scale, _ = fit_jeep.fit(verts, fit_jeep.DEFAULT_AXES, False)
    lo0, hi0, size0 = fit_jeep.extent(verts)
    lo1, hi1, size1 = fit_jeep.extent(out)
    near("fit is a fixed point: scale", scale, 1.0, 1e-4)
    for i, name in enumerate("xyz"):
        near("fit is a fixed point: %s extent" % name, size1[i], size0[i], 1e-4)
    near("tyres land on the ground", lo1[1], fit_jeep.GROUND_Y, 1e-4)

    # Same mesh at a silly scale and offset has to fit to the same thing.
    moved = [[v[0] * 7.3 + 40.0, v[1] * 7.3 - 12.0, v[2] * 7.3 + 5.0] for v in verts]
    out2, scale2, _ = fit_jeep.fit(moved, fit_jeep.DEFAULT_AXES, False)
    lo2, hi2, size2 = fit_jeep.extent(out2)
    near("scale and offset are removed", scale2, 1.0 / 7.3, 1e-6)
    for i, name in enumerate("xyz"):
        near("refit matches: %s extent" % name, size2[i], size0[i], 1e-3)
    near("refit lands on the ground", lo2[1], fit_jeep.GROUND_Y, 1e-4)

    # Length always ends up at the target, whatever came in.
    v3, f3 = unit_box(0.9, 0.4, 1.9)
    p = os.path.join(tmp, "box.obj")
    write_obj(p, v3, f3)
    bv, bf = fit_jeep.read_obj(p)
    check("read_obj sees every triangle", len(bf), 12)
    bout, _, _ = fit_jeep.fit(bv, fit_jeep.DEFAULT_AXES, False)
    _, _, bsize = fit_jeep.extent(bout)
    near("length is scaled to the target", bsize[2], fit_jeep.TARGET_LENGTH, 1e-6)

    # Flipping turns it round without mirroring it: a right handed mesh
    # stays right handed, so z negates and x negates with it.
    fl, _, _ = fit_jeep.fit(bv, fit_jeep.DEFAULT_AXES, True)
    check("flip reverses z", all(abs(a[2] + b[2]) < 1e-6 for a, b in zip(bout, fl)), True)
    check("flip reverses x too, so it is not a mirror",
          all(abs(a[0] + b[0]) < 1e-6 for a, b in zip(bout, fl)), True)

    # A z-up mesh fits identically once you say so.
    zup = [[v[0], v[2], v[1]] for v in bv]
    zout, _, _ = fit_jeep.fit(zup, fit_jeep.parse_axes("x,z,y"), False)
    _, _, zsize = fit_jeep.extent(zout)
    for i, name in enumerate("xyz"):
        near("axes override: %s extent" % name, zsize[i], bsize[i], 1e-6)

    # The extent guesser ranks shortest as up, longest as length.
    g = fit_jeep.guess_axes([0.4, 1.9, 0.9])
    check("guess_axes finds the up axis", g["up"], 0)
    check("guess_axes finds the length axis", g["lng"], 1)

    # Negative OBJ indices are relative to the end of the vertex list.
    p2 = os.path.join(tmp, "neg.obj")
    with open(p2, "w", encoding="utf-8") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n")
    nv, nf = fit_jeep.read_obj(p2)
    check("negative indices resolve", nf, [(0, 1, 2)])

    # An n-gon is fanned, not dropped.
    p3 = os.path.join(tmp, "quad.obj")
    with open(p3, "w", encoding="utf-8") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1/1/1 2/2/2 3/3/3 4/4/4\n")
    _, qf = fit_jeep.read_obj(p3)
    check("a quad becomes two triangles", len(qf), 2)


# ------------------------------------------------------------ physx_env

def test_physx_env(tmp):
    old_root = os.environ.get("PROBE_PHYSX_ROOT")
    old_lib = os.environ.get("PROBE_PHYSX_LIBDIR")
    try:
        os.environ["PROBE_PHYSX_ROOT"] = os.path.join(tmp, "nowhere")
        try:
            physx_env.find_root()
            check("a missing checkout raises", False, True)
        except physx_env.PhysXMissing as e:
            check("a missing checkout raises", True, True)
            check("and the message names the variable that is wrong",
                  "PROBE_PHYSX_ROOT" in str(e), True)
            check("and does not silently fall back to the bundled checkout",
                  "engines/PhysX" in str(e) or "unset" in str(e), True)

        # A checkout that exists but was never built.
        root = os.path.join(tmp, "px", "physx")
        os.makedirs(os.path.join(root, "include", "vehicle"))
        os.environ["PROBE_PHYSX_ROOT"] = root
        check("a real checkout is found", physx_env.find_root(), root)
        try:
            physx_env.find_libdir(root)
            check("an unbuilt checkout raises", False, True)
        except physx_env.PhysXMissing as e:
            check("an unbuilt checkout raises", True, True)
            check("and says it is unbuilt, not missing", "not built" in str(e), True)

        # Two builds present: release wins over debug.
        for flavour in ("debug", "release"):
            d = os.path.join(root, "bin", "mac.arm64", flavour)
            os.makedirs(d)
            open(os.path.join(d, "libPhysXVehicle_static_64.a"), "w").close()
        check("release is preferred over debug",
              physx_env.find_libdir(root).endswith("release"), True)

        os.makedirs(os.path.join(root, "snippets", "snippetvehiclecommon", "base"))
        os.makedirs(os.path.join(root, "snippets", "snippetvehiclecommon", "enginedrivetrain"))
        os.makedirs(os.path.join(root, "snippets", "snippetvehiclecommon", "physxintegration"))
        for s in physx_env.SNIPPET_SOURCES:
            open(os.path.join(root, "snippets", "snippetvehiclecommon", s), "w").close()
        d = physx_env.describe()
        check("the static lib macro is defined",
              "-DPX_PHYSX_STATIC_LIB" in d["cxxflags"], True)
        check("the include path is passed",
              any(f.endswith("include") for f in d["cxxflags"]), True)
        # This fake SDK has only the vehicle archive, like PhysX 5.12 and
        # later it has no separate cooking library, so cooking is left out
        # and the other six are linked.
        check("the six libraries every SDK has are linked",
              sum(1 for f in d["ldflags"] if f.startswith("-lPhysX")), 6)
        check("a cooking library the SDK does not ship is not asked for",
              "-lPhysXCooking_static_64" in d["ldflags"], False)
        libdir = physx_env.find_libdir(root)
        open(os.path.join(libdir, "libPhysXCooking_static_64.a"), "w").close()
        d = physx_env.describe()
        check("and one it does ship is linked, seven in all",
              sum(1 for f in d["ldflags"] if f.startswith("-lPhysX")), 7)
        os.remove(os.path.join(libdir, "libPhysXCooking_static_64.a"))
        d = physx_env.describe()
        check("extensions links before the core, as the linker needs",
              d["ldflags"].index("-lPhysXExtensions_static_64")
              < d["ldflags"].index("-lPhysXFoundation_static_64"), True)
        check("all three snippet sources are compiled in", len(d["sources"]), 3)
    finally:
        for k, v in (("PROBE_PHYSX_ROOT", old_root), ("PROBE_PHYSX_LIBDIR", old_lib)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ------------------------------------------------------------ trace

HEADER = "t,px,py,pz,qx,qy,qz,qw,speed,wheels_grounded,throttle,brake,steer\n"


def row(t, px=0.0, py=0.9, pz=0.0, q=(0, 0, 0, 1), speed=0.0, g=4):
    return "%.4f,%.4f,%.4f,%.4f,%.5f,%.5f,%.5f,%.5f,%.4f,%d,0,0,0\n" % (
        t, px, py, pz, q[0], q[1], q[2], q[3], speed, g)


MIN_ROWS = 10          # trace.py refuses anything shorter, so pad to it


def write_trace(path, rows):
    """Write a trace, padded to the minimum length trace.py accepts.

    Padding repeats the last row at later timestamps, which changes nothing
    the predicates under test measure: tilt, drift and bounds are already at
    their extremes, and a repeated position adds no distance."""
    rows = list(rows)
    while len(rows) < MIN_ROWS:
        last = rows[-1]
        fields = last.split(",")
        fields[0] = "%.4f" % (float(fields[0]) + 0.1)
        rows.append(",".join(fields))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(HEADER)
        for r in rows:
            fh.write(r)


def test_trace(tmp):
    # Upright is zero tilt; rolled a quarter turn about z is ninety degrees.
    p = os.path.join(tmp, "t1.csv")
    roll90 = (0.0, 0.0, math.sin(math.pi / 4), math.cos(math.pi / 4))
    write_trace(p, [row(0.0), row(0.1, q=roll90)])
    t = tr.Trace.load(p)
    near("upright reads as no tilt", t.tilt_deg(t.rows[0]), 0.0, 1e-6)
    near("a quarter roll reads as ninety degrees", t.tilt_deg(t.rows[1]), 90.0, 1e-4)

    # Upside down is 180, which must not wrap round to 0.
    flip = (0.0, 0.0, 1.0, 0.0)
    p = os.path.join(tmp, "t2.csv")
    write_trace(p, [row(0.0), row(0.1, q=flip)])
    near("upside down reads as one eighty", tr.Trace.load(p).max_tilt(), 180.0, 1e-4)

    # Drift is measured from the first row of the window, in three dimensions.
    p = os.path.join(tmp, "t3.csv")
    write_trace(p, [row(0.0, py=1.0), row(1.0, py=0.7), row(3.0, py=0.0)])
    near("rest drift ignores rows past the window",
         tr.Trace.load(p).rest_drift(2.0), 0.3, 1e-6)
    near("rest drift over the whole run sees the lot",
         tr.Trace.load(p).rest_drift(10.0), 1.0, 1e-6)

    # Waypoints must be reached in order. A trace that drives past the
    # second one first has still only reached one.
    wps = [{"x": 0.0, "z": 10.0, "radius": 2.0}, {"x": 0.0, "z": 4.0, "radius": 2.0}]
    p = os.path.join(tmp, "t4.csv")
    write_trace(p, [row(0.0, pz=0.0), row(1.0, pz=4.0), row(2.0, pz=10.0)])
    hits = tr.Trace.load(p).waypoint_progress(wps)
    check("out of order does not count", [h is not None for h in hits], [True, False])

    # And in order it does.
    wps2 = [{"x": 0.0, "z": 4.0, "radius": 2.0}, {"x": 0.0, "z": 10.0, "radius": 2.0}]
    hits2 = tr.Trace.load(p).waypoint_progress(wps2)
    check("in order counts both", [h is not None for h in hits2], [True, True])
    near("and reports when, not just whether", hits2[0], 1.0, 1e-6)

    # Bounds are checked on all three axes.
    b = {"xmin": -1.0, "xmax": 1.0, "zmin": -1.0, "zmax": 20.0, "ymin": 0.0, "ymax": 5.0}
    p = os.path.join(tmp, "t5.csv")
    write_trace(p, [row(0.0), row(1.0, px=3.0)])
    check("leaving sideways is caught", tr.Trace.load(p).out_of_bounds(b) is not None, True)
    p = os.path.join(tmp, "t6.csv")
    write_trace(p, [row(0.0), row(1.0, py=-2.0)])
    check("falling through is caught", tr.Trace.load(p).out_of_bounds(b) is not None, True)
    p = os.path.join(tmp, "t7.csv")
    write_trace(p, [row(0.0), row(1.0, pz=5.0)])
    check("staying inside is not", tr.Trace.load(p).out_of_bounds(b), None)

    # Reversing is read from where the vehicle went against where it faces,
    # not from the speed column. Facing +z and moving towards -z is reverse.
    p = os.path.join(tmp, "t8.csv")
    write_trace(p, [row(i * 0.1, pz=-0.1 * i) for i in range(21)])
    near("backing up two metres reads as two metres of reverse",
         tr.Trace.load(p).reverse_distance(), 2.0, 1e-3)
    p = os.path.join(tmp, "t9.csv")
    write_trace(p, [row(i * 0.1, pz=0.1 * i) for i in range(21)])
    near("driving forward is no reverse at all", tr.Trace.load(p).reverse_distance(), 0.0, 1e-9)
    # Turned to face -z, the same motion towards -z is forward.
    about = (0.0, 1.0, 0.0, 0.0)
    p = os.path.join(tmp, "t10.csv")
    write_trace(p, [row(i * 0.1, pz=-0.1 * i, q=about) for i in range(21)])
    near("and it follows the way the vehicle faces, not the world axis",
         tr.Trace.load(p).reverse_distance(), 0.0, 1e-9)
    # A parked vehicle settling on its springs creeps, and that is not reversing.
    p = os.path.join(tmp, "t11.csv")
    write_trace(p, [row(i * 0.1, pz=-0.005 * i) for i in range(21)])
    near("creeping slower than the floor is ignored",
         tr.Trace.load(p).reverse_distance(), 0.0, 1e-9)

    # Final speed is the fastest tick in the closing window, from positions.
    p = os.path.join(tmp, "t12.csv")
    moving = [row(i * 0.1, pz=0.5 * i) for i in range(11)]            # 5 m/s to t=1.0
    parked = [row(1.0 + i * 0.1, pz=5.0) for i in range(1, 11)]       # still to t=2.0
    write_trace(p, moving + parked)
    near("stopped for the last half second reads as stopped",
         tr.Trace.load(p).final_speed(0.5), 0.0, 1e-6)
    near("a window that reaches back into the drive sees the drive",
         tr.Trace.load(p).final_speed(1.5), 5.0, 1e-3)
    p = os.path.join(tmp, "t13.csv")
    write_trace(p, moving)
    near("a trace that ends while moving reads as moving",
         tr.Trace.load(p).final_speed(0.5), 5.0, 1e-3)

    # A trace that is malformed has to say so rather than score as zero.
    for label, body in [
        ("a missing column is rejected", "t,px,py\n0,0,0\n1,0,0\n"),
        ("a non numeric cell is rejected",
         HEADER + "0,0,0,0,0,0,0,1,0,4,0,0,0\n1,x,0,0,0,0,0,1,0,4,0,0,0\n"),
        ("a trace too short to mean anything is rejected",
         HEADER + "".join("%.1f,0,0,0,0,0,0,1,0,4,0,0,0\n" % (i * 0.1) for i in range(4))),
    ]:
        p = os.path.join(tmp, "bad.csv")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body)
        try:
            tr.Trace.load(p)
            check(label, False, True)
        except tr.TraceError:
            check(label, True, True)


# ------------------------------------------------------------ mesh

def test_mesh(tmp):
    # The longest edge is what catches a tube closed with a twist: every
    # other check passes, and the seam is bridged by long diagonal faces.
    p = os.path.join(tmp, "tri.obj")
    write_obj(p, [(0, 0, 0), (3, 0, 0), (0, 4, 0)], [(0, 1, 2)])
    near("the longest edge of a 3, 4, 5 triangle is 5", mesh.Mesh.load(p).longest_edge(), 5.0, 1e-9)
    v, f = unit_box(1.0, 1.0, 1.0)
    p = os.path.join(tmp, "box.obj")
    write_obj(p, v, f)
    near("and of a unit cube in triangles, the face diagonal",
         mesh.Mesh.load(p).longest_edge(), math.sqrt(2.0), 1e-9)


# ------------------------------------------------------------ refresh
#
# The refresh reads three vendors. These are cut-down copies of what each
# one serves, small enough to read, so the parsing is tested with no
# network: what the code makes of a registry, a documentation page and a
# vehicle guide, and what it does when the vendor has moved or is not there.

VK_XML = """<registry>
 <types>
  <type category="struct" name="VkOldInfo"/>
  <type category="struct" name="VkNewInfo"/>
  <type category="struct" name="VkNewFeatures" structextends="VkDeviceCreateInfo"/>
  <type category="enum" name="VkNewEnum"/>
 </types>
 <feature api="vulkan,vulkansc" name="VK_VERSION_1_3" number="1.3">
  <require><type name="VkOldInfo"/><command name="vkOld"/></require>
 </feature>
 <feature api="vulkan" name="VK_BASE_VERSION_1_4" number="1.4">
  <require><type name="VkNewInfo"/><type name="VkNewFeatures"/><type name="VkNewEnum"/></require>
 </feature>
 <feature api="vulkan" name="VK_VERSION_1_4" number="1.4">
  <require><command name="vkNew"/></require>
 </feature>
 <feature api="vulkansc" name="VKSC_VERSION_1_0" number="1.0">
  <require><command name="vkScOnly"/></require>
 </feature>
 <extensions>
  <extension name="VK_KHR_old" supported="vulkan" promotedto="VK_VERSION_1_3"/>
  <extension name="VK_KHR_new" supported="vulkan,vulkansc" promotedto="VK_VERSION_1_4"/>
  <extension name="VK_KHR_off" supported="disabled" promotedto="VK_VERSION_1_4"/>
  <extension name="VK_EXT_to_khr" supported="vulkan" promotedto="VK_KHR_new"/>
 </extensions>
</registry>"""

VK_SNAP = {
    "domain": "vulkan", "checked": "2026-01-15", "sources": {"vk_xml": "https://vk/xml"},
    "promoted_to_core": {"1.3": ["VK_KHR_old"], "1.4": ["VK_KHR_new"]},
    "new_commands": {"1.4": ["vkNew"]},
    "new_structures": {"1.4": ["VkNewInfo"]},
}

APPLE_PAGE = """{
 "identifier": {"url": "doc://x/documentation/Metal/MTLThing"},
 "metadata": {"symbolKind": "protocol", "platforms": [
   {"name": "iOS", "introducedAt": "18.0"}, {"name": "macOS", "introducedAt": "15.0"}]},
 "references": {
  "doc://x/documentation/Metal/MTLThing/make(_:)": {"title": "make(_:)"},
  "doc://x/documentation/Metal/MTLOther/gone(_:)": {"title": "gone(_:)"}}
}"""

MTL_SNAP = {
    "domain": "metal", "checked": "2026-01-15",
    "symbols": [
        {"name": "MTLThing", "kind": "protocol", "min_macos": "15.0", "url": "https://a/thing",
         "members": [{"name": "make(_:)", "does": "makes one"}]},
        {"exists": False, "name": "MTLFake", "url": "https://a/fake", "question": "?"},
    ],
}

GUIDE_41 = "<html><body><p>Use <code>PxVehicleDrive4W</code> and PxVehicleWheelsSimData.</p></body></html>"
GUIDE_53 = ("<html><head><style>.PxVehicleHidden{}</style></head><body>"
            "<p>The legacy <b>PxVehicleDrive4W</b> remains. Populate "
            "<code>PxVehicleEngineParams</code>.</p>"
            "<table><tr><td>EngineDrivetrain</td><td>MultiwheelDriveDifferentialState</td></tr></table>"
            "</body></html>")

PX_SNAP = {
    "domain": "physx", "checked": "2026-01-15",
    "sources": {"4.1": "https://p/41", "5.3": "https://p/53"},
    "symbols": {
        "PxVehicleDrive4W": {"versions": ["4.1", "5.3"], "deprecated_in": "5.3"},
        "PxVehicleWheelsSimData": {"versions": ["4.1"]},
        "PxVehicleEngineParams": {"versions": ["5.3"]},
        "PxVehicleEngineDrivetrainComponent": {"versions": ["5.3"]},
        "PxVehicleMultiWheelDriveDifferentialStateComponent": {"versions": ["5.3"]},
    },
}


def served(pages):
    """A fetch that answers from a dict. Anything not in it is a 404."""
    def fetch(url):
        got = pages.get(url, (404, ""))
        return got if isinstance(got, tuple) else (200, got)
    return fetch


def kinds(findings):
    return sorted(set(k for k, _ in findings))


def clone(snap):
    import json
    return json.loads(json.dumps(snap))


def test_refresh(tmp):
    live = refresh.vulkan_from_xml(VK_XML)
    check("promotions to core are read per version",
          live["promoted_to_core"], {"1.3": ["VK_KHR_old"], "1.4": ["VK_KHR_new"]})
    check("a disabled extension and a promotion to another extension are not",
          "VK_KHR_off" in str(live) or "VK_EXT_to_khr" in str(live), False)
    check("commands come from every feature block of the version",
          live["new_commands"]["1.4"], ["vkNew"])
    check("a structure that extends another is not a new top level structure",
          live["new_structures"]["1.4"], ["VkNewInfo"])
    check("the safety critical profile is not Vulkan", "vkScOnly" in str(live), False)
    check("the versions the registry defines are listed", live["versions"], ["1.3", "1.4"])

    f, out, _ = refresh.check_vulkan(clone(VK_SNAP), served({"https://vk/xml": VK_XML}))
    check("a snapshot that matches the registry has nothing to report", f, [])
    stale = clone(VK_SNAP)
    stale["promoted_to_core"]["1.4"] = ["VK_KHR_gone"]
    f, out, _ = refresh.check_vulkan(stale, served({"https://vk/xml": VK_XML}))
    check("one that does not is told what was added and what went",
          sorted(t.split(": ")[1] for _, t in f),
          ["the registry adds VK_KHR_new", "the registry no longer lists VK_KHR_gone"])
    check("and the corrected list is what would be written",
          out["promoted_to_core"]["1.4"], ["VK_KHR_new"])
    newer = VK_XML.replace(" <extensions>",
                           ' <feature api="vulkan" name="VK_VERSION_1_5" number="1.5"/>\n <extensions>')
    f, _, _ = refresh.check_vulkan(clone(VK_SNAP), served({"https://vk/xml": newer}))
    check("a newer Vulkan version is pointed out, and is not a difference",
          kinds(f), [refresh.NOTE])
    f, out, _ = refresh.check_vulkan(clone(VK_SNAP), served({"https://vk/xml": (503, "")}))
    check("a registry that does not answer is unreachable, not unchanged",
          (kinds(f), out), ([refresh.UNREACHABLE], None))
    f, out, _ = refresh.check_vulkan(clone(VK_SNAP), served({"https://vk/xml": "<html>"}))
    check("and so is one that is not XML", kinds(f), [refresh.UNREACHABLE])
    f, out, _ = refresh.check_vulkan(clone(VK_SNAP), served({"https://vk/xml": "<registry/>"}))
    check("and XML with no versions in it, which would otherwise empty every list",
          kinds(f), [refresh.UNREACHABLE])

    thing, fake = MTL_SNAP["symbols"]
    check("a symbol the feed still describes the same way is confirmed",
          refresh.metal_symbol(thing, 200, APPLE_PAGE), [])
    check("a fabricated symbol that still 404s is confirmed",
          refresh.metal_symbol(fake, 404, ""), [])
    check("a fabricated symbol that now exists is the vendor moving",
          kinds(refresh.metal_symbol(fake, 200, APPLE_PAGE)), [refresh.MOVED])
    check("a real symbol that now 404s is too",
          kinds(refresh.metal_symbol(thing, 404, "")), [refresh.MOVED])
    check("a server error on a fabricated symbol proves nothing either way",
          kinds(refresh.metal_symbol(fake, 500, "")), [refresh.UNREACHABLE])
    check("no answer at all is unreachable",
          kinds(refresh.metal_symbol(thing, None, "timed out")), [refresh.UNREACHABLE])
    later = dict(thing, min_macos="26.0")
    check("a changed macOS availability is reported",
          kinds(refresh.metal_symbol(later, 200, APPLE_PAGE)), [refresh.MOVED])
    check("15 and 15.0 are the same version",
          refresh.metal_symbol(dict(thing, min_macos="15"), 200, APPLE_PAGE), [])
    other = dict(thing, members=[{"name": "gone(_:)", "does": "x"}])
    check("a member documented under some other symbol does not count",
          kinds(refresh.metal_symbol(other, 200, APPLE_PAGE)), [refresh.MOVED])
    check("a page that is not a documentation page is unreachable",
          kinds(refresh.metal_symbol(thing, 200, "<html>")), [refresh.UNREACHABLE])

    check("tags, and the names inside style blocks, are not the page's words",
          "PxVehicleHidden" in refresh.page_text(GUIDE_53), False)
    text = refresh.page_text(GUIDE_53)
    check("a name written out is found", refresh.physx_names("PxVehicleEngineParams", text), True)
    check("a name that only begins another is not",
          refresh.physx_names("PxVehicleEngine", text), False)
    check("a component is found by its short name in the component table",
          refresh.physx_names("PxVehicleEngineDrivetrainComponent", text), True)
    check("whatever the table does with capitals",
          refresh.physx_names("PxVehicleMultiWheelDriveDifferentialStateComponent", text), True)
    check("a component the table does not have is not found",
          refresh.physx_names("PxVehicleMultiWheelDriveDifferentialComponent", text), False)

    both = {"https://p/41": GUIDE_41, "https://p/53": GUIDE_53}
    f, _, _ = refresh.check_physx(clone(PX_SNAP), served(both))
    check("an index that matches both guides has nothing to report", f, [])
    wrong = clone(PX_SNAP)
    wrong["symbols"]["PxVehicleEngineParams"]["versions"] = ["4.1", "5.3"]
    wrong["symbols"]["PxVehicleDrive4W"]["versions"] = ["4.1"]
    f, _, _ = refresh.check_physx(wrong, served(both))
    check("a symbol listed for a release whose guide lacks it, and one missing "
          "from a release whose guide has it, are both reported",
          len([1 for k, _ in f if k == refresh.MOVED]), 2)
    f, _, _ = refresh.check_physx(clone(PX_SNAP), served({"https://p/53": GUIDE_53}))
    check("one guide missing is unreachable, and the other is still checked",
          kinds(f), [refresh.UNREACHABLE])
    f, _, _ = refresh.check_physx(clone(PX_SNAP),
                                  served({"https://p/41": GUIDE_41, "https://p/53": "<html>moved</html>"}))
    check("a page that answers but is not the guide is unreachable, not empty",
          kinds(f), [refresh.UNREACHABLE])

    # The driver: what gets written, and what the exit status says.
    snaps = {"vulkan": clone(VK_SNAP), "metal": clone(MTL_SNAP), "physx": clone(PX_SNAP)}
    web = dict(both)
    web.update({"https://vk/xml": VK_XML, "https://a/thing": APPLE_PAGE})
    day = dt.date(2026, 6, 1)
    wrote = {}

    def run(pages, write, only=None):
        wrote.clear()
        return refresh.refresh(only or ["vulkan", "metal", "physx"], write=write,
                               fetch=served(pages), today=day, out=lambda *_: None,
                               load=lambda d: clone(snaps[d]),
                               store=lambda d, s: wrote.__setitem__(d, s))

    check("all three agreeing exits 0", run(web, False), 0)
    check("and a check writes nothing", wrote, {})
    check("writing then exits 0 too", run(web, True), 0)
    check("and dates all three", sorted((d, s["checked"]) for d, s in wrote.items()),
          [("metal", "2026-06-01"), ("physx", "2026-06-01"), ("vulkan", "2026-06-01")])

    down = dict(web)
    down["https://p/41"] = (None, "timed out")
    check("an unreachable vendor exits 2", run(down, False), 2)
    check("and is still 2 when asked to write", run(down, True), 2)
    check("the snapshot that could not be read keeps its old date",
          sorted(wrote), ["metal", "vulkan"])

    moved = dict(web)
    moved["https://a/fake"] = APPLE_PAGE
    check("a vendor that moved exits 1", run(moved, False), 1)
    check("a difference that needs a person is not written over", run(moved, True), 1)
    check("while the snapshots that agree are", sorted(wrote), ["physx", "vulkan"])

    snaps["vulkan"]["new_commands"]["1.4"] = []
    check("a Vulkan difference is a difference when only checking", run(web, False, ["vulkan"]), 1)
    check("and is applied when writing, since the registry is the answer",
          (run(web, True, ["vulkan"]), wrote["vulkan"]["new_commands"]["1.4"]), (0, ["vkNew"]))


# ------------------------------------------------------------ freshness

# ---------------------------------------------- frame comparison, Metal ladder

BACKGROUND = (5, 5, 10)


def write_frame(path, size, paint):
    """A square P6 frame: paint(x, y) gives a colour, or None for background."""
    body = bytearray()
    for y in range(size):
        for x in range(size):
            body.extend(paint(x, y) or BACKGROUND)
    with open(path, "wb") as fh:
        fh.write(b"P6\n%d %d\n255\n" % (size, size))
        fh.write(bytes(body))


def ring(size, lit_from):
    """A ring centred in the frame, brighter toward one side.

    lit_from is +1 for the right, -1 for the left, 0 for flat grey, and
    None for a ring with the left half missing.
    """
    c = (size - 1) / 2.0

    def paint(x, y):
        d = math.hypot(x - c, y - c)
        if not (0.2 * size <= d <= 0.4 * size):
            return None
        if lit_from is None:
            return (200, 200, 200) if x > c else None
        level = int(140 + lit_from * 100 * (x - c) / (0.4 * size))
        return (level, level, level)
    return paint


def metal_run(tmp, name, lit, culled, relit, size=48):
    """A working directory as the Metal host would leave it."""
    wd = os.path.join(tmp, "metal-" + name)
    os.makedirs(wd)
    frames = {}
    for key, paint in (("lit", lit), ("culled", culled), ("relit", relit)):
        if paint is not None:
            frames[key] = key + ".ppm"
            write_frame(os.path.join(wd, frames[key]), size, paint)
    return wd, {"host_ok": True, "compiled": True, "pipeline": True, "frames": frames}


def test_metal(tmp):
    a = os.path.join(tmp, "a.ppm")
    b = os.path.join(tmp, "b.ppm")
    write_frame(a, 48, ring(48, +1))
    write_frame(b, 48, ring(48, -1))
    right, left = image.Image.load(a), image.Image.load(b)
    check("a frame is no different from itself", right.difference(right), 0.0)
    check("lit from the other side is a different frame", right.difference(left) > 40, True)
    near("but it is the first frame in a mirror", right.difference(left, mirrored=True), 0.0, 1.0)
    check("a frame is not its own mirror when lit from one side",
          right.difference(right, mirrored=True) > 40, True)
    small = os.path.join(tmp, "small.ppm")
    write_frame(small, 24, ring(24, +1))
    try:
        right.difference(image.Image.load(small))
        check("frames of two sizes cannot be compared", "compared", "refused")
    except image.ImageError:
        check("frames of two sizes cannot be compared", "refused", "refused")

    task = {"image": {"coverage": {"min": 0.2, "max": 0.5}, "background_components": 2,
                      "min_silhouette_mirror": 0.97, "min_shading_spread": 8.0,
                      "max_cull_difference": 3.0, "min_light_difference": 15.0,
                      "max_mirror_difference": 6.0}}

    def rung(name, lit, culled, relit, **report):
        wd, result = metal_run(tmp, name, lit, culled, relit)
        result.update(report)
        return metal_ladder.evaluate(task, wd, result)

    good = ring(48, +1)
    check("a ring that follows the light reaches the top",
          rung("good", good, good, ring(48, -1))["rung"], 7)
    check("a compile error stops at the first rung",
          rung("nocompile", None, None, None, compiled=False, pipeline=False,
               compile_error="error: unknown type name")["rung"], 0)
    check("a shader with no pipeline stops at the second",
          rung("nopipe", None, None, None, pipeline=False,
               pipeline_error="there is no function named fragment_main")["rung"], 1)
    check("a pipeline that draws no frame stops at the third",
          rung("noframe", None, None, None)["rung"], 2)
    empty = rung("empty", lambda x, y: None, lambda x, y: None, lambda x, y: None)
    check("an empty frame stops at the third", empty["rung"], 2)
    check("half a ring stops at the silhouette",
          rung("half", ring(48, None), ring(48, None), ring(48, None))["rung"], 3)
    flat = ring(48, 0)
    check("a flat grey ring stops at the lighting", rung("flat", flat, flat, flat)["rung"], 4)
    check("a picture that changes when back faces are culled stops at the winding",
          rung("inside-out", good, flat, ring(48, -1))["rung"], 5)
    stuck = rung("stuck", good, good, good)
    check("a light that does not move stops at the last rung", stuck["rung"], 6)
    check("and the reason says so", "moving the light" in stuck["why"], True)
    wrong = rung("wrong", good, good, flat)
    check("a light that moves the wrong way stops there too", wrong["rung"], 6)
    check("and the reason is the mirror", "mirror image" in wrong["why"], True)
    gone = rung("hung", good, None, None, host_ok=False,
                host_why="the host did not finish within 90s")
    check("a host that stopped part way keeps the rungs it reached", gone["rung"], 5)
    check("and says why it stopped", gone["why"], "the host did not finish within 90s")
    check("feedback for a failure names the rung",
          metal_ladder.feedback(stuck, task).startswith("Reached rung 6 of 7. Failed at rung 7"), True)


def quietly(fn, *a):
    """report_freshness talks to the operator. Here we only want its verdict."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a)


def test_freshness(tmp):
    """The snapshot clock has to actually tick, or it protects nothing.

    This runs on snapshots written here, with a date chosen here. It used to
    read the shipped ones and assert they were current, which made the test
    fail on the day they crossed the warning age: the clock was right and
    the test of the clock was what broke. Whether the shipped snapshots are
    too old is suite/selftest.py's question, and it asks it.
    """
    real = sources.DIR
    d = os.path.join(tmp, "sources")
    os.makedirs(d)
    day = dt.date(2026, 1, 15)
    for name in ("one", "two", "three"):
        with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as fh:
            fh.write('{"domain": "%s", "checked": "%s"}' % (name, day.isoformat()))
    old = os.environ.get(sources.OVERRIDE)
    os.environ.pop(sources.OVERRIDE, None)
    try:
        sources.DIR = d
        states = {n: s for n, _, s in sources.freshness(day + dt.timedelta(days=10))}
        check("a snapshot checked ten days ago is current", set(states.values()), {"ok"})
        check("and counts as no failure",
              quietly(sources.report_freshness, day + dt.timedelta(days=10)), 0)

        warn = day + dt.timedelta(days=sources.WARN_DAYS + 1)
        states = {n: s for n, _, s in sources.freshness(warn)}
        check("past the warning age they warn", set(states.values()), {"warn"})
        check("a warning is not a failure", quietly(sources.report_freshness, warn), 0)

        fail = day + dt.timedelta(days=sources.FAIL_DAYS + 1)
        states = {n: s for n, _, s in sources.freshness(fail)}
        check("past the limit they are stale", set(states.values()), {"stale"})
        check("and staleness fails", quietly(sources.report_freshness, fail), len(states))

        os.environ[sources.OVERRIDE] = "1"
        check("unless you say you have checked by hand",
              quietly(sources.report_freshness, fail), 0)
        os.environ.pop(sources.OVERRIDE, None)

        with open(os.path.join(d, "two.json"), "w", encoding="utf-8") as fh:
            fh.write('{"domain": "two"}')
        states = {n: s for n, _, s in sources.freshness(day)}
        check("a snapshot with no date is unknown, not current", states["two"], "unknown")
        check("and unknown fails", quietly(sources.report_freshness, day), 1)
    finally:
        sources.DIR = real
        if old is None:
            os.environ.pop(sources.OVERRIDE, None)
        else:
            os.environ[sources.OVERRIDE] = old


def main():
    tmp = tempfile.mkdtemp(prefix="probe-tools-")
    print("\nharness tools: the code the ladders stand on\n")
    try:
        test_fit_jeep(tmp)
        test_physx_env(tmp)
        test_trace(tmp)
        test_mesh(tmp)
        test_metal(tmp)
        test_refresh(tmp)
        test_freshness(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [r for r in results if not r[1]]
    for label, ok, got, want in results:
        if not ok:
            print("  FAIL  %-46s got %r, wanted %r" % (label, got, want))
    print("  %d check(s) over fit_jeep, physx_env, trace, mesh, the Metal ladder,\n"
          "  source refresh and freshness"
          % len(results))
    print("\n%d check(s), %d failure(s)" % (len(results), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
