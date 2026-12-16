"""One local SQLite index per run. Keep raw values and resolve overrides in the join."""

from decimal import Decimal
from math import isfinite
import re
import sqlite3

from checker.reader import observe


_SCALE = {"m": 1000, "cm": 10, "mm": 1}


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _equal(expected, actual, unit, observed_unit, tolerance):
    if isinstance(expected, str):
        return not unit and not observed_unit and expected == actual
    if not _number(actual) or (unit is None) != (observed_unit is None):
        return False
    # Work in millimetres, preserving an inclusive boundary for decimal tolerances.
    scale = _SCALE[unit] if unit else 1
    other = _SCALE[observed_unit] if observed_unit else 1
    return abs(Decimal(str(expected)) * scale - Decimal(str(actual)) * other) <= Decimal(str(tolerance)) * scale


def _validate(request):
    if request["format"] != 1 or request["profile"]["schema"] != "IFC4":
        raise ValueError("Unsupported request format or schema")
    revision = request["revision"]
    if not (revision["model"] and revision["versionGuid"] and revision["revitBuild"]
            and type(revision["saves"]) is int and revision["saves"] >= 0
            and re.fullmatch("[a-fA-F0-9]{64}", revision["fingerprint"])):
        raise ValueError("Missing revision identity")
    rules = {}
    required = ("id", "category", "parameter", "source", "ifcClass", "pset", "property", "assignment")
    for rule in request["profile"]["rules"]:
        if (any(not isinstance(rule[k], str) or not rule[k].strip() for k in required)
                or rule["id"] in rules or rule["source"] not in ("instance", "type")
                or rule["assignment"] not in ("instance", "type", "either")
                or rule.get("unit") not in (None, *_SCALE)
                or not _number(rule.get("tolerance", 0)) or rule.get("tolerance", 0) < 0):
            raise ValueError(f"Invalid or duplicate rule {rule.get('id')}")
        rules[rule["id"]] = rule
    if not rules or not request["expectations"]:
        raise ValueError("No mapped source elements. Review the selected Revit categories.")
    return rules


def compare(db: sqlite3.Connection, model, request: dict) -> list[dict]:
    rules = _validate(request)
    db.executescript("""
        CREATE TABLE rules(ruleId TEXT PRIMARY KEY, target TEXT, assignment TEXT, unit TEXT, tolerance REAL);
        CREATE TABLE elements(uniqueId TEXT PRIMARY KEY, globalId TEXT UNIQUE NOT NULL, label TEXT);
        CREATE TABLE source(uniqueId TEXT, ruleId TEXT, expected, PRIMARY KEY(uniqueId, ruleId));
        CREATE TABLE observed(globalId TEXT, ruleId TEXT, ifcClass TEXT, instance, type, instanceUnit TEXT,
                              typeUnit TEXT, problem TEXT, PRIMARY KEY(globalId, ruleId));
    """)
    for key, r in rules.items():
        db.execute("INSERT INTO rules VALUES(?,?,?,?,?)", (
            key, r["pset"] + "." + r["property"], r["assignment"], r.get("unit"), r.get("tolerance", 0)))
    mapping, reverse = {}, {}
    for e in request["expectations"]:
        uid, gid, key, value = e["uniqueId"], e["globalId"], e["ruleId"], e["expected"]
        if (not uid.strip() or not re.fullmatch(r"[0-3][\w$]{21}", gid, re.ASCII)
                or mapping.setdefault(uid, gid) != gid or reverse.setdefault(gid, uid) != uid):
            raise ValueError(f"Ambiguous or missing element identity for {uid}")
        rule = rules[key]
        if value is not None and not (_number(value) or (isinstance(value, str) and not rule.get("unit"))):
            raise ValueError(f"Invalid source value for {key}")
        db.execute("INSERT OR IGNORE INTO elements VALUES(?,?,?)", (uid, gid, e["label"]))
        db.execute("INSERT INTO source VALUES(?,?,?)", (uid, key, value))
        data = observe(model, gid, rule)
        db.execute("INSERT INTO observed VALUES(?,?,?,?,?,?,?,?)", (
            gid, key, data["ifcClass"], data["instance"], data["type"],
            data["instanceUnit"], data["typeUnit"], data.get("problem")))

    db.create_function("blank", 1, lambda v: v is None or not str(v).strip(), deterministic=True)
    db.create_function("matches", 5, _equal, deterministic=True)
    db.executescript("""
        CREATE TABLE checks AS
        WITH effective AS (
          SELECT s.uniqueId, e.globalId, e.label, s.ruleId, r.target, r.assignment, s.expected, r.unit,
                 r.tolerance, o.ifcClass, o.instance, o.type, o.instanceUnit, o.typeUnit, o.problem,
                 coalesce(o.instance,o.type) AS actual,
                 CASE WHEN o.instance IS NOT NULL THEN 'instance' WHEN o.type IS NOT NULL THEN 'type' END AS level,
                 CASE WHEN o.instance IS NOT NULL THEN o.instanceUnit ELSE o.typeUnit END AS actualUnit
          FROM source s JOIN elements e USING(uniqueId) JOIN rules r USING(ruleId)
          LEFT JOIN observed o ON o.globalId=e.globalId AND o.ruleId=s.ruleId
          ORDER BY s.rowid
        )
        SELECT *,
          CASE WHEN blank(expected) THEN 'Blank source'
               WHEN problem IS NOT NULL THEN 'Review IFC'
               WHEN actual IS NULL THEN 'Missing IFC property'
               WHEN assignment!='either' AND assignment!=level THEN 'Wrong assignment'
               WHEN NOT matches(expected,actual,unit,actualUnit,tolerance) THEN 'Value mismatch'
               ELSE 'Match' END AS result,
          CASE WHEN assignment!='either' AND level IS NOT NULL AND assignment!=level THEN 0 ELSE 1 END AS assignmentOk,
          CASE WHEN expected IS NOT NULL AND actual IS NOT NULL
               THEN matches(expected,actual,unit,actualUnit,tolerance) END AS valueOk
        FROM effective;
    """)
    db.row_factory = sqlite3.Row
    rows = [dict(row) for row in db.execute("SELECT * FROM checks ORDER BY rowid")]
    for row in rows:
        row["detail"] = row["problem"] or (
            "The occurrence overrides the type." if row["instance"] is not None and row["type"] is not None
            else "Inherited from the type." if row["level"] == "type" else "")
    if len(rows) != len(request["expectations"]):
        raise ValueError("Incomplete source comparison")
    return rows
