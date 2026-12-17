"""Fail-closed research merge of existing IFC4 element geometry; never approved output."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

import ifcopenshell
from ifcopenshell import entity_instance


class Unsupported(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Unsupported(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(entity, memo, visiting=None):
    """Strict forward structural hash, independent of STEP IDs; no geometry tolerance."""
    if visiting is None:
        visiting = set()

    def encode(value):
        if isinstance(value, entity_instance):
            return fingerprint(value, memo, visiting)
        if isinstance(value, (tuple, list)):
            return [encode(item) for item in value]
        return value

    key = entity.id()
    if key and key in memo:
        return memo[key]
    require(not key or key not in visiting, "Cyclic IFC graph unsupported")
    if key:
        visiting.add(key)
    raw = json.dumps([entity.is_a(), *[encode(v) for v in entity]],
                     ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    result = hashlib.sha256(raw.encode()).hexdigest()
    if key:
        visiting.remove(key)
        memo[key] = result
    return result


def census(model):
    """Strict multiset of all entity fingerprints, including relationships and styles."""
    memo = {}
    return Counter(fingerprint(e, memo) for e in model)


def roots(model):
    result = {}
    for e in model.by_type("IfcRoot"):
        require(e.GlobalId and e.GlobalId not in result, "Missing or duplicate GlobalId")
        result[e.GlobalId] = e
    return result


def projects(model):
    p = model.by_type("IfcProject")
    require(len(p) == 1, "Expected exactly one project")
    return p[0]


def closure(model, representation):
    """Private direct geometry only; shared representation maps/styles are unsupported."""
    if representation is None:
        return []
    result = []
    seen = set()

    def visit(e):
        if not isinstance(e, entity_instance) or not e.id() or e.is_a("IfcRepresentationContext"):
            return
        if e.id() in seen:
            return
        require(not e.is_a("IfcRoot") and not e.is_a("IfcMappedItem")
                and not e.is_a("IfcRepresentationMap"), "Mapped or rooted geometry unsupported")
        seen.add(e.id())
        result.append(e)
        for v in e:
            for item in v if isinstance(v, (tuple, list)) else (v,):
                visit(item)

    visit(representation)
    return result


def private_geometry(model, product):
    graph = closure(model, product.Representation)
    ids = {e.id() for e in graph}
    for e in graph:
        for inverse in model.get_inverse(e):
            require(inverse.id() in ids or (e == product.Representation and inverse == product),
                    f"Shared/inverse geometry {inverse.is_a()} unsupported")
    return graph


def patch(base, delta, expected):
    for model in (base, delta):
        require(model.schema == "IFC4", "Only IFC4 supported")
    old, new = roots(base), roots(delta)
    p, q = projects(base), projects(delta)
    require(p.GlobalId == q.GlobalId and fingerprint(p, {}) == fingerprint(q, {}),
            "Project/context/units changed")
    actual = {e.GlobalId for e in delta.by_type("IfcElement")}
    require(actual == expected, "Selective exporter missed targets or emitted unexpected elements")
    context_index = {}
    for e in base.by_type("IfcRepresentationContext"):
        context_index.setdefault(fingerprint(e, {}), []).append(e)

    # Preflight every selected element before changing the baseline.
    plan = []
    scalar = ("Name", "Description", "ObjectType", "Tag", "PredefinedType")
    for guid in sorted(expected):
        a, b = old.get(guid), new.get(guid)
        require(a is not None and b is not None and a.is_a("IfcElement") and a.is_a() == b.is_a(),
                "Additions, deletions, class changes unsupported")
        require(not a.is_a("IfcFeatureElement") and not a.is_a("IfcDistributionElement"),
                "Openings/features and MEP elements unsupported")
        require(a.Representation is not None and b.Representation is not None, "Missing geometry")
        require(fingerprint(a.ObjectPlacement, {}) == fingerprint(b.ObjectPlacement, {})
                if a.ObjectPlacement is not None and b.ObjectPlacement is not None
                else a.ObjectPlacement is None and b.ObjectPlacement is None, "Placement changed")
        old_geometry = private_geometry(base, a)
        private_geometry(delta, b)
        plan.append((a, b, old_geometry))

    def clone(value, memo):
        if isinstance(value, (tuple, list)):
            return tuple(clone(v, memo) for v in value)
        if not isinstance(value, entity_instance):
            return value
        if not value.id():
            return base.create_entity(value.is_a(), value.wrappedValue)
        if value.is_a("IfcRepresentationContext"):
            matches = context_index.get(fingerprint(value, {}), [])
            require(len(matches) == 1, "Missing or ambiguous equivalent representation context")
            return matches[0]
        if value.id() not in memo:
            memo[value.id()] = base.create_entity(value.is_a(), *[clone(v, memo) for v in value])
        return memo[value.id()]

    for a, b, old_geometry in plan:
        a.Representation = clone(b.Representation, {})
        for attr in scalar:
            if hasattr(a, attr):
                setattr(a, attr, getattr(b, attr))
        # Delete only private nodes, in any order: no external inverse by preflight.
        for node in old_geometry:
            base.remove(node)
    return base


def load_run(folder):
    meta = json.loads((folder / "probe.json").read_text(encoding="utf-8"))
    require(meta["format"] == 1, "Unknown probe format")
    for filename, key in [("full.ifc", "fullSha256"), ("delta.ifc", "deltaSha256")]:
        require(digest(folder / filename).lower() == meta[key].lower(), "Input hash mismatch")
    return meta


def merge(baseline, current, output):
    start = time.perf_counter()
    require(not output.exists(), "Output already exists")
    require(output.suffix.lower() == ".ifc", "Output must be an IFC file")
    before, now = load_run(baseline), load_run(current)
    for key in ("model", "revitBuild", "exporter"):
        require(before["revision"][key] == now["revision"][key], f"Revision identity changed: {key}")
    require(before["revision"]["exporter"], "Unknown exporter")
    require(before["revision"]["fingerprint"] != now["revision"]["fingerprint"] and
            before["revision"]["saves"] < now["revision"]["saves"], "Expected a newer saved revision")
    expected = {r["globalId"] for r in now["selected"]}
    require(expected and len(expected) == len(now["selected"]), "Empty or ambiguous target set")
    base = ifcopenshell.open(str(baseline / "full.ifc"))
    delta = ifcopenshell.open(str(current / "delta.ifc"))
    oracle = ifcopenshell.open(str(current / "full.ifc"))
    require(oracle.schema == "IFC4", "Reference must be IFC4")
    roots(oracle)
    require(expected < {e.GlobalId for e in oracle.by_type("IfcElement")},
            "Select a strict subset of the reference elements")
    patch(base, delta, expected)
    require(census(base) == census(oracle), "Candidate differs from fresh full export; use full IFC instead")
    # The candidate describes the current revision, not the baseline. Copy header
    # metadata from the current delta, not geometry or other oracle content.
    for key in ("file_description", "file_name"):
        target, source = getattr(base.header, key), getattr(delta.header, key)
        for i in range(len(source)):
            target[i] = source[i]
    base.header.file_name.name = output.name
    # Reopen staged result and compare again. Never overwrite an existing output.
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        stage = Path(td) / "candidate.ifc"
        base.write(str(stage))
        require(census(ifcopenshell.open(str(stage))) == census(oracle), "Round-trip mismatch")
        # Hard-link an already validated file atomically, failing if destination exists.
        os.link(stage, output)
    return {"mode": "experimental-oracle-match", "targets": len(expected),
            "deltaMs": now["deltaMs"], "fullMs": now["fullMs"],
            "mergeAndOracleMs": round((time.perf_counter() - start) * 1000),
            "sha256": digest(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(merge(args.baseline, args.current, args.output), indent=2))
        return 0
    except Exception as error:
        print(f"FULL EXPORT REQUIRED: {error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
