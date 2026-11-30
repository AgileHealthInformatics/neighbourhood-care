"""FHIR terminology operations over the served content.

Implements the subset of the FHIR terminology service API the proof of concept
needs: $lookup, $validate-code, $subsumes, $expand and $translate.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Optional

from . import content as T

CODE_SYSTEMS: dict = {}
VALUE_SETS: dict = {}
CONCEPT_MAPS: dict = {}
_DISPLAY: dict = {}


def reload(release: Optional[str] = None) -> None:
    """(Re)build the indexes, optionally switching the served release first."""
    if release:
        T.set_release(release)
    for d, items in ((CODE_SYSTEMS, T.code_systems()), (VALUE_SETS, T.value_sets()), (CONCEPT_MAPS, T.concept_maps())):
        d.clear()
        d.update({r["url"]: r for r in items})
    _DISPLAY.clear()
    _DISPLAY.update({url: {c["code"]: c["display"] for c in cs["concept"]} for url, cs in CODE_SYSTEMS.items()})
    for f in (subsumes, _expand_codes, _translate):
        f.cache_clear()


def by_id(kind: str, rid: str) -> Optional[dict]:
    pool = {"CodeSystem": CODE_SYSTEMS, "ValueSet": VALUE_SETS, "ConceptMap": CONCEPT_MAPS}[kind]
    return next((r for r in pool.values() if r["id"] == rid), None)


def ancestors(code: str) -> set[str]:
    seen: set[str] = set()
    stack = list(T.SNOMED_CONCEPTS.get(code, ("", []))[1])
    while stack:
        c = stack.pop()
        if c not in seen:
            seen.add(c)
            stack.extend(T.SNOMED_CONCEPTS.get(c, ("", []))[1])
    return seen


def descendants_or_self(code: str) -> set[str]:
    return {c for c in T.SNOMED_CONCEPTS if c == code or code in ancestors(c)}


def lookup(system: str, code: str) -> Optional[dict]:
    display = _DISPLAY.get(system, {}).get(code)
    if display is None:
        return None
    out = {"name": CODE_SYSTEMS[system]["title"], "display": display, "code": code, "system": system}
    if system == T.SNOMED:
        out["parent"] = T.SNOMED_CONCEPTS[code][1]
        out["child"] = [c for c, (_, parents) in T.SNOMED_CONCEPTS.items() if code in parents]
    return out


@lru_cache(maxsize=None)
def subsumes(system: str, code_a: str, code_b: str) -> str:
    """Relationship of A to B: equivalent, subsumes (A is an ancestor of B), subsumed-by, not-subsumed."""
    if system != T.SNOMED or code_a not in T.SNOMED_CONCEPTS or code_b not in T.SNOMED_CONCEPTS:
        raise KeyError("Both codes must be known SNOMED CT concepts")
    if code_a == code_b:
        return "equivalent"
    if code_a in ancestors(code_b):
        return "subsumes"
    if code_b in ancestors(code_a):
        return "subsumed-by"
    return "not-subsumed"


def _include(inc: dict) -> set[tuple[str, str]]:
    if "valueSet" in inc:
        out: set[tuple[str, str]] = set()
        for url in inc["valueSet"]:
            out |= {(c["system"], c["code"]) for c in expand(url)["expansion"]["contains"]}
        return out
    system = inc["system"]
    if "concept" in inc:
        return {(system, c["code"]) for c in inc["concept"]}
    if "filter" in inc:
        codes: set[str] = set(T.SNOMED_CONCEPTS)
        for f in inc["filter"]:
            if f["op"] == "is-a":
                codes &= descendants_or_self(f["value"])
            elif f["op"] == "descendent-of":
                codes &= descendants_or_self(f["value"]) - {f["value"]}
        return {(system, c) for c in codes}
    return {(system, c) for c in _DISPLAY.get(system, {})}


@lru_cache(maxsize=None)
def _expand_codes(url: str) -> frozenset:
    vs = VALUE_SETS.get(url)
    if vs is None and url.endswith("?fhir_vs"):
        system = url.split("?")[0]
        return frozenset((system, c) for c in _DISPLAY.get(system, {}))
    if vs is None:
        raise KeyError(f"Unknown value set {url}")
    codes: set[tuple[str, str]] = set()
    for inc in vs["compose"].get("include", []):
        codes |= _include(inc)
    for exc in vs["compose"].get("exclude", []):
        codes -= _include(exc)
    return frozenset(codes)


def expand(url: str, text_filter: str = "") -> dict:
    codes = sorted(_expand_codes(url), key=lambda sc: (sc[0], _DISPLAY.get(sc[0], {}).get(sc[1], "")))
    contains = [{"system": s, "code": c, "display": _DISPLAY.get(s, {}).get(c, "")} for s, c in codes]
    if text_filter:
        contains = [c for c in contains if text_filter.lower() in c["display"].lower()]
    base = VALUE_SETS.get(url, {"resourceType": "ValueSet", "url": url, "status": "active"})
    return {**{k: v for k, v in base.items() if k != "compose"},
            "expansion": {"total": len(contains), "contains": contains}}


def validate_code(system: str, code: str, url: Optional[str] = None, display: Optional[str] = None) -> dict:
    known = code in _DISPLAY.get(system, {})
    result = known and (url is None or (system, code) in _expand_codes(url))
    out = {"result": bool(result)}
    if known:
        out["display"] = _DISPLAY[system][code]
        if display and display.strip().lower() != out["display"].lower():
            out["message"] = f"Display '{display}' differs from the preferred term '{out['display']}'"
    else:
        out["message"] = f"Code {code} is not known in {system}"
    if known and url and not result:
        out["message"] = f"Code {code} is not in value set {url}"
    return out


@lru_cache(maxsize=None)
def _translate(url: str, system: str, code: str, target: str) -> tuple:
    maps = [CONCEPT_MAPS[url]] if url else list(CONCEPT_MAPS.values())
    matches = []
    for cm in maps:
        for g in cm["group"]:
            if g["source"] != system or (target and g["target"] != target):
                continue
            for el in g["element"]:
                if el["code"] == code:
                    for t in el["target"]:
                        matches.append((t.get("equivalence"), g["target"], t.get("code"), t.get("display"),
                                        cm["url"], t.get("comment", ""), cm.get("version", "")))
    return tuple(matches)


def translate(system: str, code: str, target: str = "", url: str = "") -> dict:
    matches = [{"equivalence": m[0], "concept": {"system": m[1], "code": m[2], "display": m[3]} if m[2] else None,
                "source": m[4], "comment": m[5], "version": m[6]} for m in _translate(url, system, code, target)]
    usable = [m for m in matches if m["equivalence"] != "unmatched" and m["concept"]]
    msg = "" if usable else ("Explicitly unmatched in the map" if matches else "No mapping found")
    cm = CONCEPT_MAPS.get(url) if url else None
    return {"result": bool(usable), "match": matches, "message": msg,
            "conceptMapVersion": cm.get("version", "") if cm else ""}


def classify(code: str) -> str:
    """Priority condition group for a SNOMED CT code, by value set membership (first match wins)."""
    for group, vs_id in T.CONDITION_GROUP_VALUESETS:
        if (T.SNOMED, code) in _expand_codes(f"{T.BASE}/ValueSet/{vs_id}"):
            return group
    return "Other"


reload()
