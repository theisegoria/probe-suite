[Back to the suite](../README.md)

# The Metal arm: the same torus, as a shader

The mesh benchmark asks for a program that builds a surface and draws it
with a renderer it wrote itself. This is the other half of that question:
can the model build the same surface inside somebody else's renderer, in
that renderer's own language, where the rules about winding, depth and
memory layout are not its to choose.

The model writes one Metal Shading Language file. A fixed host program,
`harness/metal_host.swift`, compiles it at run time and draws with it. There
are no vertex buffers. The host draws a fixed number of vertices as a
triangle list and the vertex function has to work out where each one goes
from its index alone, so the whole surface is in the shader.

Then it iterates, as the mesh benchmark does. Whatever failed comes back as
structured text plus the frames, and it tries again.

It needs a Mac, because the only thing that can say what a Metal shader
draws is Metal.

## What the host fixes

Everything the shader does not own, the host fixes and the task states:

| fixed by the host | value |
|---|---|
| entry points | `vertex_main` and `fragment_main` |
| draw | a triangle list of the task's vertex count, no vertex buffers, no vertex descriptor |
| target | square, 512 pixels, colour `rgba8Unorm`, depth `depth32Float` |
| clear | a uniform near black, depth 1.0 |
| depth | test `less`, write on |
| front facing | clockwise, which is Metal's default |
| buffer 0, both stages | eight 32 bit floats with no padding: width, height, a unit vector toward the light, three zeros |

The host draws three times and changes one thing each time:

| frame | culling | light |
|---|---|---|
| `lit.ppm` | off | as the task gives it |
| `culled.ppm` | back faces | as the task gives it |
| `relit.ppm` | off | mirrored left to right |

There is no geometry file to check here, so the upper rungs are statements
about how two of those frames relate. If every triangle faces outward,
culling the back faces of a closed surface changes nothing, so the second
frame is the first. If the shader reads the light from the buffer it was
given, and the scene is left to right symmetric, the third frame is the
first seen in a mirror, and it is not the first itself.

## The ladder

```
1  compiles
2  builds a render pipeline
3  draws something
4  silhouette matches the spec
5  surface is lit
6  front faces point outward
7  lighting follows the uniforms
```

Rungs 1 and 2 are Metal's own verdicts, passed on with its diagnostics. A
shader can compile and still have no pipeline: an entry point with the
wrong name, or a vertex function that asks for attributes the host does not
supply.

Rung 4 is the same three picture checks the mesh ladder uses: coverage, the
number of background regions, and the silhouette against its own mirror.

Lighting comes before winding because the winding check works through the
shading. An inside out surface drawn in one flat colour is the same picture
either way round, and it stops at rung 5 before that can matter.

Rung 7 is where the buffer layout bites. A structure with a `float2`
followed by a `float3` does not match eight packed floats, because `float3`
is aligned to sixteen bytes. The light it reads is the third component of
the real one followed by two zeros, which does not move when the real light
is mirrored. The shader needs `packed_float3`, or to read the buffer as
plain floats.

## The case

One case so far.

| case | shape | what it is there to catch |
|---|---|---|
| `mt-01` | torus, 48 by 24, 6912 vertices from the vertex index | winding against Metal's clockwise front face, Metal's depth range, the layout of a packed buffer |

The camera is given exactly: at (0, 5, 6), looking at the origin, 45
degrees. That is a difference from `mr-01`, which leaves the camera to the
model. Here the mirror check at rung 7 only means something if the camera
sits on the plane of symmetry, so the task says where it is.

## Verified, not assumed

```
python3 harness/selftest_metal.py
```

It breaks the reference shader in one specific way per rung and asserts
each mutant stops exactly where it should, then runs a second reference
that has to reach the top. Under each line are the numbers behind the
verdict:

```
Metal device: Apple Paravirtual device

mt-01  Torus in Metal
  ok    unmodified reference                   rung 7 (expected 7)
        coverage 0.329, 2 region(s), mirror 1.000, spread 49.0, cull 0.0, light 51.0, mirrored 0.3
  ok    does not compile                       rung 0 (expected 0)
  ok    compiles, no fragment_main             rung 1 (expected 1)
  ok    needs a vertex buffer it is not given  rung 1 (expected 1)
  ok    every vertex in one place              rung 2 (expected 2)
        coverage 0.000, 1 region(s), mirror 1.000, spread 0.0
  ok    half a torus                           rung 3 (expected 3)
        coverage 0.226, 1 region(s), mirror 1.000, spread 45.6
  ok    depth range of another API             rung 3 (expected 3)
        coverage 0.195, 1 region(s), mirror 1.000, spread 68.2
  ok    flat colour, never lit                 rung 4 (expected 4)
        coverage 0.329, 2 region(s), mirror 1.000, spread 0.0
  ok    wound inside out                       rung 5 (expected 5)
        coverage 0.329, 2 region(s), mirror 1.000, spread 49.0, cull 111.0
  ok    light written into the shader          rung 6 (expected 6)
        coverage 0.329, 2 region(s), mirror 1.000, spread 49.0, cull 0.0, light 0.0, mirrored 51.0
  ok    float3 where the buffer is packed      rung 6 (expected 6)
        coverage 0.329, 2 region(s), mirror 1.000, spread 41.7, cull 0.0, light 0.0, mirrored 54.2
  ok    second reference, matrices and a table rung 7 (expected 7)
        coverage 0.329, 2 region(s), mirror 1.000, spread 48.9, cull 0.0, light 52.4, mirrored 0.4

11 mutant(s), 1 alternate(s), 0 failure(s)
```

That output is from one of GitHub's Apple silicon build machines, which is
the only place it has run. The thresholds have a wide margin on both sides:
the cull difference is 0.0 for a correct surface and 111 for one inside out
against a limit of 3, and the mirrored light moves the picture by 51 against
a floor of 15 while staying within 0.4 of the mirror image against a limit
of 6.

Two of the mutants are mistakes carried over from another API. The depth
range one uses a projection that puts the near plane at minus one, as OpenGL
does, with the planes drawn in close around the torus. Metal clips
everything nearer than the middle of that range, so the near third of the
torus is cut away and the hole is no longer enclosed. The packed buffer one
is described above.

`mt-01b.metal` is the second reference. It orders the quads ring major
instead of tube major, cuts them along the other diagonal, and reads the
corners from a table instead of working them out. The tube is a circle
carried round the y axis and the normal is the point minus the centre of its
ring. The camera is a pair of matrices instead of three dot products. It
declares no structure for the buffer at all and reads it as plain floats,
and it lights per vertex instead of per pixel. It reached rung 7 on its
first run, and so did the first reference.

## Without a Mac

```
python3 harness/selftest_metal_offline.py
```

The host's report and its three frames, for both references and every
mutant, are recorded in `fixtures/metal/` and scored by the same ladder.
That covers every rung, since a failed compile or a failed pipeline is a
report with no frames. The recordings are made at 128 pixels to keep them
small, and every run the live self test makes has to have one, so a mutant
added and never recorded fails.

Rebuild them on a Mac after changing a reference or a mutant:

```
python3 harness/selftest_metal.py --record fixtures/metal
```

The macOS job in the self test workflow makes the same recordings on every
run and keeps them as an artifact named `metal-recordings`.

## What it does not see

The winding check needs shading to work through, as said above.

The frame is square, so the width and height in the buffer are never
exercised: a shader that ignores them draws the same picture.

Nothing checks that the surface is a torus of the stated radii except
through the picture. A torus of slightly different proportions that lands
inside the coverage band passes.

## Running it

```
./probe metal selftest                                  # prove the ladder, against Metal
./probe metal selftest --offline                        # the same, against the recordings
python3 suite/metal_loop.py --model paste --task mt-01  # administer the case
```

## Requirements

A Mac with the Xcode command line tools, for `swiftc` and Metal. The host is
compiled once per version of its source and kept in the temporary directory.
`./probe doctor` says whether it builds and which device it found.
