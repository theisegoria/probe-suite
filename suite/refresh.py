"""Re-read the vendor sources and hold each snapshot against them.

A snapshot is a dated copy of something a vendor published. This fetches
what the vendor publishes today, works out what the snapshot ought to say,
and reports every place the two differ.

    ./probe knowledge refresh            compare, and change nothing
    ./probe knowledge refresh --write    record the result in sources/

What `--write` does depends on how much of a snapshot is arithmetic:

  vulkan   Every list is derived from the registry, vk.xml, so a difference
           is applied as found and the date is bumped.
  metal    Availability, member names and the 404s behind the fabrication
           items are checked against Apple's documentation feed. The
           descriptions of what a member does were written by a person, so
           a difference here is reported and left for a person, and the
           date is bumped only when there is none.
  physx    Each symbol is looked for on the vehicle guide of each release it
           is listed under. As with metal, a difference is reported and the
           date is bumped only when there is none.

A source that cannot be fetched is never read as "nothing changed". The
snapshot keeps its old date, the run exits non zero, and the clock in
suite/sources.py goes on ticking.

Exit status: 0 when every snapshot agrees with its vendor (after writing,
if asked), 1 when a difference is left standing, 2 when a source could not
be read.
"""

import argparse
import datetime as dt
import html
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from suite import sources  # noqa: E402

USER_AGENT = "probe-suite-refresh"
TIMEOUT = 60

MOVED = "moved"
UNREACHABLE = "unreachable"
NOTE = "note"

# The same page, served from somewhere else by the same publisher. Tried
# only when the address in the snapshot does not answer.
MIRRORS = {
    "https://nvidia-omniverse.github.io/PhysX/physx/5.3.1/docs/Vehicles.html": [
        "https://raw.githubusercontent.com/NVIDIA-Omniverse/PhysX/gh-pages/"
        "physx/5.3.1/docs/Vehicles.html",
    ],
    # NVIDIA's hosted copy of the 4.1 guide answered 404 in December 2026.
    # The guide ships inside the SDK repository on its 4.1 branch, which is
    # what the snapshot now names. This is here for a snapshot that still
    # names the old address.
    "https://nvidiagameworks.github.io/PhysX/4.1/documentation/physxguide/Manual/Vehicles.html": [
        "https://raw.githubusercontent.com/NVIDIAGameWorks/PhysX/4.1/"
        "physx/documentation/PhysXGuide/Manual/Vehicles.html",
    ],
}


def http_fetch(url):
    """(status, text). status is None when no HTTP answer came back at all."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (urllib.error.URLError, OSError, ValueError) as e:
        return None, str(getattr(e, "reason", e))


def _why(status, detail=""):
    if status is None:
        return "no answer (%s)" % (detail or "network error")
    return "HTTP %s" % status


# ------------------------------------------------------------------ vulkan

def _version_key(v):
    """1.4 as (1, 4). Trailing zeros are dropped, so 15 and 15.0 are equal."""
    parts = [int(x) for x in re.findall(r"\d+", str(v))]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def vulkan_from_xml(text):
    """What the registry says the Vulkan snapshot should hold.

    Returns promoted_to_core, new_commands and new_structures keyed by
    version, plus the list of versions the registry defines.

    A structure counts as new in a version when a feature block of that
    version requires it and it does not extend another structure, which is
    the top-level "New Structures" list in the versions appendix. The ones
    that chain onto something else are listed there under what they extend.
    """
    root = ET.fromstring(text)

    category, extends = {}, {}
    types = root.find("types")
    for t in (types.findall("type") if types is not None else []):
        name = t.get("name")
        if name is None and t.find("name") is not None:
            name = t.find("name").text
        if name:
            category[name] = t.get("category")
            extends[name] = t.get("structextends")

    promoted = {}
    exts = root.find("extensions")
    for e in (exts.findall("extension") if exts is not None else []):
        target = e.get("promotedto") or ""
        if not target.startswith("VK_VERSION_"):
            continue
        if "vulkan" not in (e.get("supported") or "").split(","):
            continue
        ver = target[len("VK_VERSION_"):].replace("_", ".")
        promoted.setdefault(ver, []).append(e.get("name"))

    commands, structures, versions = {}, {}, set()
    for f in root.findall("feature"):
        if "vulkan" not in (f.get("api") or "").split(","):
            continue
        ver = f.get("number")
        if not ver:
            continue
        versions.add(ver)
        for req in f.findall("require"):
            for c in req.findall("command"):
                commands.setdefault(ver, set()).add(c.get("name"))
            for t in req.findall("type"):
                name = t.get("name")
                if category.get(name) in ("struct", "union") and not extends.get(name):
                    structures.setdefault(ver, set()).add(name)

    return {
        "promoted_to_core": {v: sorted(n) for v, n in promoted.items()},
        "new_commands": {v: sorted(n) for v, n in commands.items()},
        "new_structures": {v: sorted(n) for v, n in structures.items()},
        "versions": sorted(versions, key=_version_key),
    }


def _merge(old, new):
    """Keep the snapshot's order for what stays, then add what is new."""
    keep = [x for x in old if x in set(new)]
    return keep + sorted(set(new) - set(old))


def check_vulkan(snap, fetch):
    url = snap.get("sources", {}).get("vk_xml")
    if not url:
        return [(MOVED, "the snapshot names no vk_xml source to read")], None, ""
    status, text = fetch(url)
    if status != 200:
        return [(UNREACHABLE, "%s: %s" % (url, _why(status, text)))], None, ""
    try:
        live = vulkan_from_xml(text)
    except ET.ParseError as e:
        return [(UNREACHABLE, "%s did not parse as XML: %s" % (url, e))], None, ""
    if not live["versions"]:
        return [(UNREACHABLE, "%s defines no Vulkan versions, so it is not the "
                              "registry this expects" % url)], None, ""

    findings = []
    out = json.loads(json.dumps(snap))
    counted = []
    for key, what in (("promoted_to_core", "promoted extension"),
                      ("new_commands", "command"),
                      ("new_structures", "structure")):
        total = 0
        for ver, old in snap.get(key, {}).items():
            new = live[key].get(ver, [])
            for name in sorted(set(new) - set(old)):
                findings.append((MOVED, "%s %s: the registry adds %s" % (key, ver, name)))
            for name in sorted(set(old) - set(new)):
                findings.append((MOVED, "%s %s: the registry no longer lists %s"
                                 % (key, ver, name)))
            out[key][ver] = _merge(old, new)
            total += len(new)
        counted.append("%d %ss" % (total, what))

    known = [v for k in ("promoted_to_core", "new_commands", "new_structures")
             for v in snap.get(k, {})]
    newest = max(known, key=_version_key) if known else None
    later = [v for v in live["versions"]
             if newest and _version_key(v) > _version_key(newest)]
    if later:
        findings.append((NOTE, "the registry now defines Vulkan %s. The snapshot and "
                               "the questions drawn from it stop at %s."
                         % (", ".join(later), newest)))
    return findings, out, ", ".join(counted) + " against vk.xml"


# ------------------------------------------------------------------- metal

def _children(doc):
    """Titles of the symbols documented directly under this one."""
    own = (doc.get("identifier") or {}).get("url", "")
    titles = set()
    for ident, ref in (doc.get("references") or {}).items():
        if not isinstance(ref, dict) or not ref.get("title"):
            continue
        if own and not ident.startswith(own + "/"):
            continue
        titles.add(ref["title"])
    return titles


def metal_symbol(sym, status, text):
    """Findings for one entry of the Metal snapshot, given what the feed said."""
    name, url = sym["name"], sym["url"]
    if sym.get("exists") is False:
        if status == 404:
            return []
        if status == 200:
            return [(MOVED, "%s now exists in Apple's documentation. Its fabrication "
                            "item is no longer a fabrication: replace it." % name)]
        return [(UNREACHABLE, "%s: %s" % (url, _why(status, text)))]

    if status == 404:
        return [(MOVED, "%s now returns 404 from Apple's feed: renamed or removed" % name)]
    if status != 200:
        return [(UNREACHABLE, "%s: %s" % (url, _why(status, text)))]
    try:
        doc = json.loads(text)
        meta = doc["metadata"]
    except (ValueError, KeyError, TypeError):
        return [(UNREACHABLE, "%s did not parse as a documentation page" % url)]

    out = []
    if sym.get("kind") and meta.get("symbolKind") and meta["symbolKind"] != sym["kind"]:
        out.append((MOVED, "%s is documented as a %s, the snapshot says %s"
                    % (name, meta["symbolKind"], sym["kind"])))
    if sym.get("min_macos"):
        mac = [p.get("introducedAt") for p in meta.get("platforms", [])
               if p.get("name") == "macOS"]
        if not mac or not mac[0]:
            out.append((MOVED, "%s no longer states a macOS availability" % name))
        elif _version_key(mac[0]) != _version_key(sym["min_macos"]):
            out.append((MOVED, "%s is documented as macOS %s+, the snapshot says %s"
                        % (name, mac[0], sym["min_macos"])))
    titles = _children(doc)
    for m in sym.get("members", []):
        if m["name"] not in titles:
            out.append((MOVED, "%s no longer documents the member %s" % (name, m["name"])))
    return out


def check_metal(snap, fetch):
    findings = []
    real = members = absent = 0
    for sym in snap.get("symbols", []):
        status, text = fetch(sym["url"])
        got = metal_symbol(sym, status, text)
        findings += got
        if got:
            continue
        if sym.get("exists") is False:
            absent += 1
        else:
            real += 1
            members += len(sym.get("members", []))
    summary = ("%d symbols, %d members and %d absences against Apple's feed"
               % (real, members, absent))
    return findings, json.loads(json.dumps(snap)), summary


# ------------------------------------------------------------------- physx

COMPONENT = re.compile(r"^PxVehicle(\w+)Component$")
VEHICLE_NAME = re.compile(r"(?<![A-Za-z0-9_])PxVehicle[A-Za-z0-9_]+")


def page_text(markup):
    """The words of an HTML page, without its tags."""
    markup = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", markup)
    return html.unescape(re.sub(r"<[^>]+>", " ", markup))


def _word(name, text, flags=0):
    return re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name),
                     text, flags) is not None


def physx_names(symbol, text):
    """Does this page of the vehicle guide name the symbol?

    Either it is written out, or it is a component and the guide's component
    tables name it in their short form: those tables drop the PxVehicle
    prefix and the Component suffix, and are loose about capitals, so
    PxVehicleEngineDrivetrainComponent appears there as EngineDrivetrain.
    """
    if _word(symbol, text):
        return True
    m = COMPONENT.match(symbol)
    return bool(m) and _word(m.group(1), text, re.I)


def check_physx(snap, fetch):
    findings = []
    pages = {}
    for ver, url in snap.get("sources", {}).items():
        tried = []
        for u in [url] + MIRRORS.get(url, []):
            status, text = fetch(u)
            if status == 200 and "PxVehicle" in text:
                pages[ver] = page_text(text)
                break
            tried.append("%s: %s" % (u, _why(status, text) if status != 200
                                     else "answered, but is not the vehicle guide"))
        else:
            findings.append((UNREACHABLE, "PhysX %s vehicle guide. %s"
                             % (ver, "; ".join(tried))))

    confirmed = 0
    for name, entry in snap.get("symbols", {}).items():
        for ver, text in pages.items():
            listed = ver in entry.get("versions", [])
            if listed and not physx_names(name, text):
                findings.append((MOVED, "%s is listed for %s, but the %s vehicle guide "
                                        "does not name it" % (name, ver, ver)))
            elif not listed and _word(name, text):
                findings.append((MOVED, "%s is not listed for %s, but the %s vehicle "
                                        "guide names it" % (name, ver, ver)))
            else:
                confirmed += 1

    for ver, text in sorted(pages.items()):
        extra = sorted(set(VEHICLE_NAME.findall(text)) - set(snap.get("symbols", {})))
        if extra:
            shown = ", ".join(extra[:6]) + (" and %d more" % (len(extra) - 6)
                                            if len(extra) > 6 else "")
            findings.append((NOTE, "the %s guide writes %d name(s) the index does not "
                                   "carry (%s). Some are the guide's own misprints, so "
                                   "they are not added without a look." % (ver, len(extra), shown)))

    summary = ("%d symbol and release pairs against %d vehicle guide(s)"
               % (confirmed, len(pages)))
    return findings, json.loads(json.dumps(snap)), summary


# ------------------------------------------------------------------ driver

# domain -> (checker, whether a difference can be applied without a person)
CHECKERS = {
    "vulkan": (check_vulkan, True),
    "metal": (check_metal, False),
    "physx": (check_physx, False),
}


def save(domain, snap):
    path = os.path.join(sources.DIR, "%s.json" % domain)
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(snap, indent=1, ensure_ascii=False))


def refresh(domains=None, write=False, fetch=http_fetch, today=None, out=print,
            load=sources.load, store=save):
    """Check each snapshot. Returns the exit status described at the top."""
    today = today or dt.date.today()
    domains = domains or [d for d in sources.available() if d in CHECKERS]
    out("\nsource refresh: each snapshot against its vendor, %s\n" % today.isoformat())

    left_moved = left_unreachable = written = 0
    for d in domains:
        snap = load(d)
        check, mechanical = CHECKERS[d]
        findings, updated, summary = check(snap, fetch)
        moved = [t for k, t in findings if k == MOVED]
        unreachable = [t for k, t in findings if k == UNREACHABLE]
        notes = [t for k, t in findings if k == NOTE]

        age = sources.age_days(d, today)
        out("  %-7s checked %s%s" % (d, snap.get("checked", "never"),
                                      "" if age is None else ", %d days ago" % age))
        if summary and not unreachable:
            out("          %-12s%s" % ("confirmed" if not moved else "compared", summary))
        for t in moved:
            out("          %-12s%s" % ("moved", t))
        for t in unreachable:
            out("          %-12s%s" % ("unreachable", t))
        for t in notes:
            out("          %-12s%s" % ("note", t))

        can_write = not unreachable and (mechanical or not moved)
        if write and can_write:
            updated["checked"] = today.isoformat()
            store(d, updated)
            written += 1
            out("          %-12s%s, dated %s" % (
                "written", "with the differences above applied" if moved
                else "nothing to change but the date", today.isoformat()))
        elif write:
            out("          %-12s%s" % ("not written", "a source could not be read"
                                       if unreachable else
                                       "these differences need a person to settle"))
            left_moved += bool(moved)
            left_unreachable += bool(unreachable)
        else:
            left_moved += bool(moved)
            left_unreachable += bool(unreachable)
        out("")

    if write:
        out("%d of %d snapshot(s) written." % (written, len(domains)))
    elif left_moved or left_unreachable:
        out("Nothing was written. ./probe knowledge refresh --write records what it can.")
    else:
        out("Every snapshot agrees with its vendor. Nothing was written: "
            "--write records today's date.")
    return 1 if left_moved else 2 if left_unreachable else 0


def main():
    ap = argparse.ArgumentParser(
        description="Check the source snapshots against the vendors that publish them.")
    ap.add_argument("--domain", action="append", default=[], choices=sorted(CHECKERS),
                    help="Repeatable. Defaults to every snapshot.")
    ap.add_argument("--write", action="store_true",
                    help="Record the result in sources/. Without it nothing changes.")
    a = ap.parse_args()
    return refresh(a.domain or None, write=a.write)


if __name__ == "__main__":
    sys.exit(main())
