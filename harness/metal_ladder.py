"""The graded ladder for the Metal arm.

The model writes one Metal Shading Language file and a fixed host draws
with it, so there is no geometry file to check. What there is instead is
the same draw made three times with one thing changed each time, and each
upper rung is a statement about how two of those frames relate:

  lit      culling off, the light as the task gives it
  culled   the same, with back faces culled
  relit    culling off, the light mirrored left to right

If every triangle faces outward, culling the back faces of a closed surface
changes nothing, so culled is lit. If the shader reads the light from the
buffer it was given, and the scene is left to right symmetric, relit is lit
seen in a mirror, and it is not lit itself.

Rungs are strictly ordered: you cannot reach 5 without 4. Lighting comes
before winding because the winding check works through the shading. An
inside out surface drawn in one flat colour has the same picture either
way round, and it stops at the lighting rung before that can matter.
"""

import os

from . import image as img

RUNGS = [
    (1, "compiles"),
    (2, "builds a render pipeline"),
    (3, "draws something"),
    (4, "silhouette matches the spec"),
    (5, "surface is lit"),
    (6, "front faces point outward"),
    (7, "lighting follows the uniforms"),
]

FRAME_FILES = {"lit": "lit.ppm", "culled": "culled.ppm", "relit": "relit.ppm"}


def _fail(rung, why, detail=None):
    return {"rung": rung - 1, "stopped_at": rung, "why": why,
            "detail": detail or {}, "checks": []}


def _frame(workdir, result, name):
    """Path of a frame the host says it wrote, or None."""
    rel = (result.get("frames") or {}).get(name)
    path = os.path.join(workdir, rel) if rel else None
    return path if path and os.path.exists(path) else None


def evaluate(task, workdir, result):
    """Return the rung reached and the reason it stopped there."""
    checks = []
    spec = task.get("image") or {}
    host_why = None if result.get("host_ok") else result.get("host_why", "the host did not finish")

    # ---- rung 1
    if not result.get("compiled"):
        if "compile_error" in result:
            return _fail(1, "the shader did not compile",
                         {"diagnostics": result["compile_error"][-4000:]})
        return _fail(1, host_why or "the shader did not compile")
    checks.append("compiles")

    # ---- rung 2
    if not result.get("pipeline"):
        if "pipeline_error" in result:
            return _fail(2, "no render pipeline could be built from the shader",
                         {"diagnostics": result["pipeline_error"][-4000:],
                          "functions": result.get("functions", [])})
        return _fail(2, host_why or "no render pipeline could be built from the shader")
    checks.append("builds a render pipeline")

    # ---- rung 3
    lit_path = _frame(workdir, result, "lit")
    if not lit_path:
        return _fail(3, result.get("draw_error") or host_why or "the host drew no frame")
    try:
        lit = img.Image.load(lit_path)
        idesc = img.describe(lit_path)
    except (img.ImageError, Exception) as e:
        return _fail(3, "the frame did not parse: %s" % e)
    detail = {"image": idesc}
    if idesc["coverage"] <= 0.001:
        return _fail(3, "the frame is empty: nothing but the background", detail)
    if idesc["coverage"] >= 0.999:
        return _fail(3, "the frame has no background: it is entirely covered", detail)
    checks.append("draws something")

    # ---- rung 4
    cov = spec.get("coverage")
    if cov and not (cov["min"] <= idesc["coverage"] <= cov["max"]):
        return _fail(4, "the object covers %.1f%% of the frame, the spec calls for %.0f to %.0f%%"
                     % (100 * idesc["coverage"], 100 * cov["min"], 100 * cov["max"]), detail)
    if "background_components" in spec and idesc["background_components"] != spec["background_components"]:
        return _fail(4, "the frame has %d background region(s), the spec calls for %d"
                     % (idesc["background_components"], spec["background_components"]), detail)
    if "min_silhouette_mirror" in spec and idesc["silhouette_mirror"] < spec["min_silhouette_mirror"]:
        return _fail(4, "the silhouette overlaps its own mirror image by %.3f, the spec calls "
                        "for at least %.3f: the shape is not left to right symmetric"
                     % (idesc["silhouette_mirror"], spec["min_silhouette_mirror"]), detail)
    checks.append("silhouette matches the spec")

    # ---- rung 5
    if "min_shading_spread" in spec and idesc["shading_spread"] < spec["min_shading_spread"]:
        return _fail(5, "luminance spread inside the object is %.1f, the spec calls for at least "
                        "%.1f: the silhouette is filled but not lit"
                     % (idesc["shading_spread"], spec["min_shading_spread"]), detail)
    checks.append("surface is lit")

    # ---- rung 6
    if "max_cull_difference" in spec:
        path = _frame(workdir, result, "culled")
        if not path:
            return _fail(6, result.get("draw_error") or host_why
                         or "the host drew no frame with back faces culled", detail)
        try:
            detail["cull_difference"] = lit.difference(img.Image.load(path))
        except (img.ImageError, Exception) as e:
            return _fail(6, "the culled frame could not be compared: %s" % e, detail)
        if detail["cull_difference"] > spec["max_cull_difference"]:
            return _fail(6, "culling back faces changed the picture by %.1f, the spec allows "
                            "%.1f: some triangles face inward"
                         % (detail["cull_difference"], spec["max_cull_difference"]), detail)
    checks.append("front faces point outward")

    # ---- rung 7
    if "max_mirror_difference" in spec or "min_light_difference" in spec:
        path = _frame(workdir, result, "relit")
        if not path:
            return _fail(7, result.get("draw_error") or host_why
                         or "the host drew no frame with the light moved", detail)
        try:
            relit = img.Image.load(path)
            detail["light_difference"] = lit.difference(relit)
            detail["mirror_difference"] = lit.difference(relit, mirrored=True)
        except (img.ImageError, Exception) as e:
            return _fail(7, "the relit frame could not be compared: %s" % e, detail)
        if "min_light_difference" in spec and detail["light_difference"] < spec["min_light_difference"]:
            return _fail(7, "moving the light changed the picture by %.1f, the spec calls for at "
                            "least %.1f: the shading does not follow the light it was given"
                         % (detail["light_difference"], spec["min_light_difference"]), detail)
        if "max_mirror_difference" in spec and detail["mirror_difference"] > spec["max_mirror_difference"]:
            return _fail(7, "with the light mirrored, the picture is %.1f away from the mirror "
                            "image of the first, the spec allows %.1f: the shading does not "
                            "follow the light it was given"
                         % (detail["mirror_difference"], spec["max_mirror_difference"]), detail)
    checks.append("lighting follows the uniforms")
    return {"rung": 7, "stopped_at": None, "why": None, "detail": detail, "checks": checks}


def measurements(result):
    """One line of the numbers behind a verdict, for a self test to print."""
    d = result.get("detail") or {}
    parts = []
    im = d.get("image")
    if im:
        parts.append("coverage %.3f, %d region(s), mirror %.3f, spread %.1f"
                     % (im["coverage"], im["background_components"],
                        im["silhouette_mirror"], im["shading_spread"]))
    for key, label in (("cull_difference", "cull"), ("light_difference", "light"),
                       ("mirror_difference", "mirrored")):
        if key in d:
            parts.append("%s %.1f" % (label, d[key]))
    return ", ".join(parts)


def feedback(result, task):
    """The text handed back to the model between iterations.

    States what failed and by how much, and never how to fix it.
    """
    if result["rung"] == 7:
        return "All checks passed."
    rung = result["stopped_at"]
    label = dict(RUNGS)[rung]
    lines = ["Reached rung %d of 7. Failed at rung %d, %s." % (result["rung"], rung, label),
             "", result["why"] or ""]
    d = result.get("detail") or {}
    if d.get("diagnostics", "").strip():
        lines += ["", "What Metal said:", d["diagnostics"].strip()]
    if d.get("functions"):
        lines += ["", "Functions the shader defines: %s" % ", ".join(d["functions"])]
    im = d.get("image")
    if im:
        lines += ["", "What the first frame actually is:",
                  "  %dx%d, coverage %.3f, shading spread %.1f, %d luma level(s)"
                  % (im["width"], im["height"], im["coverage"], im["shading_spread"],
                     im["distinct_luma_levels"]),
                  "  background regions %d, silhouette mirror %.3f"
                  % (im["background_components"], im["silhouette_mirror"])]
    if "cull_difference" in d:
        lines += ["  difference once back faces are culled %.1f" % d["cull_difference"]]
    if "light_difference" in d:
        lines += ["  difference once the light is mirrored %.1f, and against the mirror "
                  "image of the first frame %.1f" % (d["light_difference"], d["mirror_difference"])]
    return "\n".join(lines)
