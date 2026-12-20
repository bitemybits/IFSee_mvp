"""Completeness of the IFC fields mapped by the bridge. False and zero are values."""
from __future__ import annotations

import csv
from io import StringIO
import json
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "profile.json"


def profile(path=DEFAULT):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    seen = set()
    if not isinstance(data["name"], str) or not data["rules"]:
        raise ValueError("Profilo vuoto")
    for rule in data["rules"]:
        if not all(isinstance(rule[k], str) and rule[k].strip() for k in ["id", "label", "field"]):
            raise ValueError("Identificativo o descrizione regola mancanti")
        field = rule["field"]
        if not (field in {"name", "type", "level", "uid", "guid", "ifcClass"} or
                field.startswith("properties.") and len(field) > 11):
            raise ValueError("Campo sconosciuto nel profilo: " + field)
        if rule["id"] in seen:
            raise ValueError("Identificativo regola duplicato")
        seen.add(rule["id"])
        if not isinstance(rule["classes"], list) or not all(
                isinstance(x, str) and x.startswith('Ifc') for x in rule["classes"]):
            raise ValueError("Classi IFC non valide")
    return data


class Screen:
    def __init__(self, config):
        self.name = config["name"]
        self.rules = [dict(r, total=0, passed=0) for r in config["rules"]]
        self.issues = []

    def inspect(self, item):
        missing = []
        for r in self.rules:
            if r["classes"] and item["ifcClass"] not in r["classes"]:
                continue
            field = r["field"]
            v = (item["properties"].get(field[11:]) if field.startswith("properties.")
                 else item.get(field))
            r["total"] += 1
            if v is None or (isinstance(v, str) and not v.strip()):
                missing.append(r["id"])
            else:
                r["passed"] += 1
        if missing:
            issue = {k: item[k] for k in ("key", "name", "uid", "guid", "ifcClass", "level", "source")}
            self.issues.append(dict(issue, missing=missing))

    def summary(self):
        n = sum(r["total"] for r in self.rules)
        ok = sum(r["passed"] for r in self.rules)
        return dict(passed=ok, total=n, failed=n-ok,
                    percent=(100 if ok==n else min(99.9,round(ok * 100 / n, 1))) if n else 0, affected=len(self.issues))

    def report(self):
        return dict(self.summary(), profile=self.name, rules=self.rules, issues=self.issues)


def csv_report(report):
    out = StringIO(newline="")
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Elemento", "Classe", "Livello", "Modello collegato", "Revit UniqueId",
                     "IFC GlobalId", "Campo", "Regola"])
    rules = {r["id"]: r for r in report["rules"]}
    def safe(value):
        s = str(value)
        return "'" + s if s.lstrip().startswith(("=", "-", "+", "@")) else s
    for issue in report["issues"]:
        for field in issue["missing"]:
            row = [issue[k] for k in ("name", "ifcClass", "level", "source", "uid", "guid")]
            writer.writerow([safe(v) for v in row + [rules[field]["field"], rules[field]["label"]]])
    return out.getvalue().encode("utf-8-sig")


class MappingAudit:
    """Show the actual mapping + field coverage, independent of the custom QA profile."""

    def __init__(self):
        from collections import Counter
        self.categories = Counter()
        self.coverage = Counter()
        self.targets = {}
        self.review = 0

    def inspect(self, item):
        from .fields import props
        category = str(item["properties"].get("Category") or "—")
        cls, reason = item["ifcClass"], item["mappingReason"]
        self.categories[category, cls, reason] += 1
        self.review += int(reason in ("proxy","conflict","broad"))
        for group, values in props(item):
            for key, value in values.items():
                self.targets.setdefault(key, set()).add(group)
                if value is not None and (not isinstance(value, str) or value.strip()):
                    self.coverage[key] += 1

    def report(self):
        fields = ("Category", "Family", "Type", "Level", "Workset", "Mark", "Reference",
                  "FireRating", "LoadBearing", "IsExternal", "UniqueId")
        return dict(review=self.review,
                    categories=[dict(category=c, ifcClass=k, reason=r, count=n)
                                for (c,k,r),n in sorted(self.categories.items())],
                    fields=[dict(name=k, count=self.coverage[k], groups=sorted(self.targets.get(k, ())))
                            for k in fields])
