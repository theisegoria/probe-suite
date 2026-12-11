[Back to the suite](../README.md)

# Mesh and render: can the model build the thing, not just describe it

The model writes one self-contained C++23 file. When run, it must generate a
mesh procedurally, write it as an OBJ, and rasterise it to an image with a
renderer it also wrote. No libraries beyond the standard library, so there
is nowhere to hide: no mesh package, no image package, no GPU.

Then it iterates. Whatever failed comes back as structured text plus the
frame it rendered, and it tries again. What gets recorded is the rung
reached at each iteration.

## Why geometry, not just pixels

Because geometry is checkable and pictures are arguable. A torus either has
Euler characteristic zero or it does not. Asking for the OBJ as well as the
image turns "it looks about right" into arithmetic:

| check | what it catches |
|---|---|
| Euler characteristic, genus | a sphere submitted as a torus, a seam that closed wrongly |
| every edge used by exactly two faces | an open surface pretending to be solid |
| consistent winding across shared edges | a mesh that renders but cannot be shaded or simulated |
| signed volume sign | normals inward, the classic silent failure |
| degenerate triangle count | pole collapse, duplicated vertices |
| shell count | a mesh accidentally built as two loose halves |
| bounding box | right shape, wrong size |
| longest edge | vertices joined to the wrong neighbours, a tube closed with a twist |

The image predicates are chosen so each fails for its own reason: coverage
catches an empty or a full frame, shading spread catches a silhouette that
is filled but never lit, background component count catches a torus drawn
as a disc, and silhouette mirror catches a shape that should be symmetric
and is not.

## The cases

Three cases, in rising order of difficulty. All three use the same contract:
one source file, `scene.obj` and `render.ppm` written to the working
directory, a 512 by 512 frame.

| case | shape | what it is there to catch |
|---|---|---|
| `mr-01` | torus, 48 by 24 | a seam that does not close in both directions, a hole that is not visible in the render |
| `mr-02` | UV sphere, 32 around and 16 stacks, 482 vertices | pole handling |
| `mr-03` | trefoil knot as a tube, 240 rings of 16, 3840 vertices | a frame carried along a space curve, and a closing that does not twist |

`mr-02` is the easy one, and it is easy to get wrong in one specific place.
A grid of 17 rings of 32 puts 32 separate vertices at each pole. The pole
quads then have a zero length edge that only one triangle uses, so the
surface is open at both ends, and dropping the zero area triangles opens it
further. Either way the mesh stops at rung 3. The task pins the vertex count
at exactly 482, which is 32 times 15 plus one vertex for each pole, and
allows no degenerate triangle. The render must show one background region
all the way round the sphere, so a sphere that touches or runs off the frame
fails. The ambient term is asked for by name: with none, and a black
background, the unlit side disappears and what is left is not symmetric.

`mr-03` is the hard one. The tube needs a pair of directions perpendicular
to the curve at every ring, and they have to turn smoothly from ring to
ring. A frame that is carried from one ring to the next does not come back
to where it started after a full circuit of this knot: it arrives about 127
degrees round. Joining the last ring to the first vertex for vertex then
gives a surface that is closed, consistently wound, outward facing and of
the right genus, with one band of long sheared triangles at the seam. No
check that existed for the torus could see that, so the case has one more,
a limit on the longest edge, set at the tube radius. A correct sweep stays
well under it and a twisted seam does not.

The render is orthographic, straight along the z axis, showing exactly the
square from -4 to 4. Under the half turn about the y axis that maps the knot
to itself, a point at (x, y, z) goes to (-x, y, -z), and a camera on the z
axis drops z, so the silhouette is exactly left to right symmetric. A
perspective camera would break that, which is why the task does not offer
one. The background must come to five regions: the outside, the three lobes
and the centre. Seen along the y axis the count is three, and along the x
axis it is seven.

One thing the picture checks do not see is which strand is on top where the
knot crosses itself. A render with the depth test removed has the same
silhouette and still reaches rung 7.

## The ladder

Rungs are strictly ordered, so the number says which mistake was made:

```
1  compiles
2  runs without crashing
3  emits parseable geometry
4  geometry is a closed 2-manifold
5  topology matches the spec
6  renders a non-degenerate image
7  image predicates hold
```

A model that reaches 4 and never 5 is making a different mistake from one
that never reaches 2, and a pass rate hides that.

## Verified, not assumed

```
python3 harness/selftest_mesh.py
```

For each case it takes the reference solution and breaks it in one specific
way per rung, then asserts each mutant stops exactly where it should. Then it
runs a second reference for the same case, written to share as little as
possible with the first, and asserts that it reaches the top:

```
mr-01  Torus
  ok    unmodified reference               rung 7 (expected 7)
  ok    does not compile                   rung 0 (expected 0)
  ok    compiles but exits non zero        rung 1 (expected 1)
  ok    writes no geometry                 rung 2 (expected 2)
  ok    open surface, not closed           rung 3 (expected 3)
  ok    closed but normals inward          rung 4 (expected 4)
  ok    geometry right, renders nothing    rung 5 (expected 5)
  ok    renders a flat unlit silhouette    rung 6 (expected 6)
  ok    second reference, swept and painted rung 7 (expected 7)

mr-02  Sphere
  ok    unmodified reference               rung 7 (expected 7)
  ok    does not compile                   rung 0 (expected 0)
  ok    compiles but exits non zero        rung 1 (expected 1)
  ok    writes no geometry                 rung 2 (expected 2)
  ok    open surface, not closed           rung 3 (expected 3)
  ok    closed but normals inward          rung 4 (expected 4)
  ok    geometry right, renders nothing    rung 5 (expected 5)
  ok    renders a flat unlit silhouette    rung 6 (expected 6)
  ok    second reference, spun and culled  rung 7 (expected 7)

mr-03  Trefoil knot
  ok    unmodified reference               rung 7 (expected 7)
  ok    does not compile                   rung 0 (expected 0)
  ok    compiles but exits non zero        rung 1 (expected 1)
  ok    writes no geometry                 rung 2 (expected 2)
  ok    open surface, not closed           rung 3 (expected 3)
  ok    closed but normals inward          rung 4 (expected 4)
  ok    closed but the seam is twisted     rung 4 (expected 4)
  ok    geometry right, renders nothing    rung 5 (expected 5)
  ok    renders a flat unlit silhouette    rung 6 (expected 6)
  ok    second reference, parallel frame   rung 7 (expected 7)

25 mutant(s), 3 alternate(s), 0 failure(s)
```

A ladder that reported 7 for everything would look identical to a working
one in a summary table. This is what separates them.

Mutants only test rejection. A ladder tuned so tightly around one solution
that it fails every model would pass every mutant line above and still be
useless. That is what the second references are for.

`mr-01b.cpp` builds the torus by sweeping a circle on an explicit frame
rather than from the closed form, at 40 by 29 instead of 48 by 24, stores
it v major instead of u major, splits each quad on the other diagonal, and
renders with a painter's algorithm and no depth buffer, from a different
camera under a different light. It reached rung 7 on its first run.

`mr-02b.cpp` spins a meridian about the y axis by repeated rotation instead
of using latitude and longitude, stores the sphere meridian by meridian with
the poles last, splits on the other diagonal, and turns each triangle
outward on its own instead of measuring the volume. It renders with back
face culling and a scanline fill, with no depth buffer and no sorting, from
below and to one side at 600 by 600.

`mr-03b.cpp` is the one that meets the twist. `mr-03.cpp` uses the Frenet
frame from the exact derivatives, which is periodic on this curve, so its
seam needs no care. `mr-03b.cpp` uses finite differences and carries a frame
ring to ring, measures how far it has turned by the time it is back at the
start, and unwinds that evenly over the 240 rings. It walks the curve the
other way, stores the mesh ring vertex major, and paints it flat shaded from
the other end of the z axis. With the unwinding taken out, it is closed and
correct by every older check and its longest edge is 0.65 against a limit of
0.35. Before that limit existed the same mesh reached rung 7, which is why
the limit exists. The two references measure 0.23 and 0.21.

The twisted seam mutant in the table is the same failure made on purpose in
the first reference: the last ring joined to the first three vertices round.

It is also an independent witness for the predicate that was fixed: it
scores 0.77 on the old luminance mirror, which would have failed the old
check, and 0.999 on the silhouette mirror that replaced it.

The reference also earned its keep before any model saw the task. Its first
run reached rung 6, failing a left to right symmetry check, and the renderer
was right: the predicate measured luminance symmetry, which an off-axis
light legitimately breaks. The check now measures the silhouette against its
own mirror, which is what the task actually asks for. The reference is there
to catch unsatisfiable tasks, and it caught one.

## Running it

```
./probe mesh selftest                                 # prove the ladder discriminates
python3 suite/mesh_loop.py --model paste --task mr-01 # administer one case
```

Feedback carries the numbers and the frame. It states what failed and by how
much, and never how to fix it.

## Requirements

A C++23 compiler. Verified on Apple clang 21 with libc++, and on GCC with
libstdc++ in continuous integration. Set `PROBE_CXX` to use a different one.
`./probe doctor` checks for `<print>` and ranges, because a model may
reasonably use them and a compiler that cannot would fail the submission
rather than the model.

Two standard libraries is not pedantry here. The first reference built
happily on a Mac for weeks and did not compile on Linux at all: it used the
initializer-list forms of `std::min` and `std::max` without including
`<algorithm>`, which libc++ pulls in behind another header and libstdc++
does not. Nothing in the mutation tests could have found that, because
every mutant shared the bug. PyYAML is needed to read the
task files, and Pillow is optional: without it the frame is still evaluated,
it just is not converted to PNG for the feedback message.

The predicate libraries have no dependencies at all, so `harness/mesh.py`
and `harness/image.py` run anywhere Python does.
