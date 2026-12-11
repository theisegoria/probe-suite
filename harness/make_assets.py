"""Generate the jeep course terrains, and a fallback vehicle mesh.

Each terrain is produced from code rather than shipped as an opaque binary,
so it is reproducible, reviewable in a diff, and small. Every calibrated
number in a task reads off it: the ramp, the cross slope, the climb, the
waypoints and the bounds. Regenerate with `python3 harness/make_assets.py`;
the output is deterministic.

There is one terrain per case. jd-01 reads assets/terrain.obj, which is the
file this script has always written and still writes byte for byte. jd-02
and jd-03 have their own, and their task files map them onto the name the
program is told to open.

The jeep is different. It is decorative, so a nicer mesh is a free upgrade
and the shipped one was fitted from a generated model by
harness/fit_jeep.py. The box stack here is the fallback, and it is only
written when you ask for it with --jeep.
"""

import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets")

# The course runs along +z, matching the axis convention PhysX's own vehicle
# snippets use: z longitudinal, x lateral, y vertical. The first stretch is
# flat so a vehicle has somewhere to settle and prove it is stable before
# anything is asked of it.
FLAT_UNTIL = 12.0
RAMP_START, RAMP_PEAK, RAMP_END = 26.0, 32.0, 38.0
RAMP_HEIGHT = 1.4


def height(x, z):
    """x is lateral, z runs along the course."""
    h = 0.0
    if z > FLAT_UNTIL:
        # gentle rolling ground, small enough not to unsettle a sane vehicle
        t = (z - FLAT_UNTIL)
        h += 0.18 * math.sin(t * 0.22) + 0.12 * math.sin(x * 0.31 + 1.1)
    if RAMP_START <= z <= RAMP_END:
        # a symmetric ramp: up, over, down
        if z <= RAMP_PEAK:
            u = (z - RAMP_START) / (RAMP_PEAK - RAMP_START)
        else:
            u = (RAMP_END - z) / (RAMP_END - RAMP_PEAK)
        h += RAMP_HEIGHT * (u * u * (3 - 2 * u))
    if 48.0 <= z <= 62.0:
        # a cross slope, so a vehicle that corners badly rolls here
        h += 0.10 * (x + 9.0)
    return h


# ---------------------------------------------------------------- jd-02
# Slalom and stop. Gentle ground and no ramp, because this course is about
# placing the vehicle, not about surviving the terrain: gates two metres in
# radius, alternating either side of the centreline, then a circle to come
# to rest in. The ground is flat where the vehicle settles and flat again
# where it has to stand still, so a vehicle that creeps there is creeping
# because of its brake and not because of a slope.
SLALOM_EXTENT = dict(x0=-12.0, x1=12.0, z0=-8.0, z1=88.0)
SLALOM_FLAT_UNTIL = 8.0
SLALOM_FLAT_FROM = 72.0
SLALOM_FADE = 6.0
SLALOM_GATE_X = 3.0
SLALOM_GATE_Z0, SLALOM_GATE_DZ, SLALOM_GATES = 14.0, 12.0, 5
SLALOM_GATE_RADIUS = 2.0
SLALOM_STOP = (0.0, 76.0, 2.5)
SLALOM_BOUNDS = dict(xmin=-8.0, xmax=8.0, zmin=-6.0, zmax=82.0, ymin=-5.0, ymax=12.0)


def _smooth(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3.0 - 2.0 * u)


def slalom_height(x, z):
    fade = (_smooth((z - SLALOM_FLAT_UNTIL) / SLALOM_FADE)
            * (1.0 - _smooth((z - (SLALOM_FLAT_FROM - SLALOM_FADE)) / SLALOM_FADE)))
    if fade <= 0.0:
        return 0.0
    return fade * (0.12 * math.sin((z - SLALOM_FLAT_UNTIL) * 0.20)
                   + 0.08 * math.sin(x * 0.45 + 0.6))


def slalom_waypoints():
    """(x, z, radius) in order: the gates, then the circle to stop in."""
    wps = []
    for k in range(SLALOM_GATES):
        side = 1.0 if k % 2 == 0 else -1.0
        wps.append((side * SLALOM_GATE_X, SLALOM_GATE_Z0 + k * SLALOM_GATE_DZ,
                    SLALOM_GATE_RADIUS))
    wps.append(SLALOM_STOP)
    return wps


# ---------------------------------------------------------------- jd-03
# Reverse out and climb. The whole course is a lane six metres wide. The
# vehicle's tightest turn is a circle about 7.7 m across (2.70 m wheelbase,
# 35 degrees of lock), so it cannot be turned round in the lane and the
# first waypoint, which is behind it, can only be reached in reverse. The
# ground is dead flat up to the climb, then rises at a constant grade with
# a short blend at the foot and the crest, then is flat again on top.
LANE_EXTENT = dict(x0=-8.0, x1=8.0, z0=-26.0, z1=72.0)
LANE_HALF_WIDTH = 3.0
CLIMB_START = 28.0
CLIMB_BLEND = 3.0
CLIMB_STRAIGHT = 6.0
CLIMB_GRADE = 0.60
CLIMB_END = CLIMB_START + 2.0 * CLIMB_BLEND + CLIMB_STRAIGHT
CLIMB_RISE = CLIMB_GRADE * (CLIMB_BLEND + CLIMB_STRAIGHT)
# The two gates before the climb sit far enough either side of the centreline
# that a straight line down the middle of the lane misses both, by 0.3 m.
# The lane is too tame to demand much steering, but it should demand some.
LANE_GATE_X, LANE_GATE_RADIUS = 1.8, 1.5
LANE_WAYPOINTS = [
    (0.0, -13.0, 2.5),      # behind the spawn: reverse to it
    (LANE_GATE_X, 10.0, LANE_GATE_RADIUS),
    (-LANE_GATE_X, 22.0, LANE_GATE_RADIUS),
    (0.0, CLIMB_END + 4.0, 2.0),     # just over the crest
    (0.0, CLIMB_END + 16.0, 2.5),
]
LANE_BOUNDS = dict(xmin=-LANE_HALF_WIDTH, xmax=LANE_HALF_WIDTH, zmin=-20.0, zmax=64.0,
                   ymin=-5.0, ymax=12.0)


def lane_height(x, z):
    u = z - CLIMB_START
    b, g = CLIMB_BLEND, CLIMB_GRADE
    if u <= 0.0:
        return 0.0
    if u < b:
        return g * u * u / (2.0 * b)
    if u < b + CLIMB_STRAIGHT:
        return g * b / 2.0 + g * (u - b)
    if u < 2.0 * b + CLIMB_STRAIGHT:
        v = 2.0 * b + CLIMB_STRAIGHT - u
        return CLIMB_RISE - g * v * v / (2.0 * b)
    return CLIMB_RISE


def terrain(path, x0=-10.0, x1=10.0, z0=-8.0, z1=76.0, step=0.8, fn=None, name="course"):
    fn = fn or height
    nx = int(round((x1 - x0) / step)) + 1
    nz = int(round((z1 - z0) / step)) + 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# probe suite jeep %s terrain, generated by harness/make_assets.py\n" % name)
        fh.write("# %d by %d grid, %.2f m spacing, y is up\n" % (nx, nz, step))
        for i in range(nx):
            x = x0 + i * step
            for j in range(nz):
                z = z0 + j * step
                # adding 0.0 turns a negative zero into a plain one
                fh.write("v %.4f %.4f %.4f\n" % (x, fn(x, z) + 0.0, z))
        for i in range(nx - 1):
            for j in range(nz - 1):
                a = i * nz + j + 1
                b = (i + 1) * nz + j + 1
                c = (i + 1) * nz + (j + 1) + 1
                d = i * nz + (j + 1) + 1
                # counter-clockwise seen from above, so the surface normals
                # point up. PhysX culls backfaces in mesh raycasts, and the
                # suspension is raycast, so a flipped grid is invisible to it.
                fh.write("f %d %d %d\n" % (a, c, b))
                fh.write("f %d %d %d\n" % (a, d, c))
    return nx * nz, (nx - 1) * (nz - 1) * 2


def box(fh, base, cx, cy, cz, sx, sy, sz):
    pts = []
    for dx in (-1, 1):
        for dy in (-1, 1):
            for dz in (-1, 1):
                pts.append((cx + dx * sx / 2, cy + dy * sy / 2, cz + dz * sz / 2))
    for p in pts:
        fh.write("v %.4f %.4f %.4f\n" % p)
    q = [base + i for i in range(1, 9)]
    # 0:(-,-,-) 1:(-,-,+) 2:(-,+,-) 3:(-,+,+) 4:(+,-,-) 5:(+,-,+) 6:(+,+,-) 7:(+,+,+)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    for f in faces:
        fh.write("f %d %d %d\n" % (q[f[0]], q[f[1]], q[f[2]]))
        fh.write("f %d %d %d\n" % (q[f[0]], q[f[2]], q[f[3]]))
    return base + 8


def jeep(path):
    """A boxy jeep for the picture. The physics uses the dimensions, not this."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# probe suite jeep, generated by harness/make_assets.py\n")
        fh.write("# origin at the chassis centre of mass, +z forward, +y up\n")
        n = 0
        n = box(fh, n, 0.0, 0.0, 0.0, 1.80, 0.80, 3.80)      # body
        n = box(fh, n, 0.0, 0.62, -0.30, 1.70, 0.62, 1.70)   # cabin
        for wz in (1.35, -1.35):
            for wx in (0.86, -0.86):
                n = box(fh, n, wx, -0.62, wz, 0.30, 0.72, 0.72)  # wheels
    return n


def main():
    # The jeep is NOT regenerated by default. assets/jeep.obj is a fitted
    # mesh, and overwriting it with the box stack below would quietly
    # downgrade the asset. Pass --jeep if that is what you want: the box
    # stack is the fallback when you have no mesh to fit, and it is the
    # same vehicle to the physics either way, because the simulation reads
    # its dimensions from the task and never from this file.
    os.makedirs(OUT, exist_ok=True)
    v, f = terrain(os.path.join(OUT, "terrain.obj"))
    print("assets/terrain.obj  %d vertices, %d triangles" % (v, f))
    if "--jeep" in sys.argv:
        n = jeep(os.path.join(OUT, "jeep.obj"))
        print("assets/jeep.obj     %d vertices  (box stack, overwrote what was there)" % n)
    else:
        print("assets/jeep.obj     left alone, pass --jeep to replace it with the box stack")
    print("\nheight along the course centreline:")
    for z in (0, 10, 20, 29, 32, 35, 44, 55, 70):
        print("  z=%-4d y=%.3f" % (z, height(0.0, float(z))))

    v, f = terrain(os.path.join(OUT, "terrain-jd-02.obj"), fn=slalom_height,
                   name="slalom", **SLALOM_EXTENT)
    print("\nassets/terrain-jd-02.obj  %d vertices, %d triangles" % (v, f))
    _report(slalom_waypoints(), SLALOM_BOUNDS, slalom_height)

    v, f = terrain(os.path.join(OUT, "terrain-jd-03.obj"), fn=lane_height,
                   name="lane and climb", **LANE_EXTENT)
    print("\nassets/terrain-jd-03.obj  %d vertices, %d triangles" % (v, f))
    _report(LANE_WAYPOINTS, LANE_BOUNDS, lane_height)
    print("  climb from z=%.1f to z=%.1f, rising %.2f m, steepest grade %.0f percent "
          "(%.1f degrees)" % (CLIMB_START, CLIMB_END, CLIMB_RISE, CLIMB_GRADE * 100.0,
                              math.degrees(math.atan(CLIMB_GRADE))))


def _report(waypoints, bounds, fn):
    """Print what the task file has to say, so the two can be read side by side."""
    for n, (x, z, r) in enumerate(waypoints, 1):
        print("  waypoint %d  z = %5.1f  x = %4.1f  radius %.1f   ground y=%.3f"
              % (n, z, x, r, fn(x, z)))
    print("  bounds %s" % ", ".join("%s %.1f" % (k, bounds[k]) for k in
                                    ("xmin", "xmax", "zmin", "zmax", "ymin", "ymax")))


if __name__ == "__main__":
    main()
