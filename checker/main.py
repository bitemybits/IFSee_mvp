"""Check one private job folder. Never publish or modify the working IFC."""

import argparse
from contextlib import closing
from hashlib import file_digest
import json
import math
from pathlib import Path
import sqlite3
from time import perf_counter

from checker.compare import compare
from checker.reader import open_model, run_ids


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Invalid numeric value in request")
    return number


def _verify(folder, report, db):
    req, model, ids = (folder / name for name in ("request.json", "model.ifc", "requirements.ids"))
    report["requestSha256"] = digest(req)
    request = json.loads(req.read_bytes(), parse_float=_finite, parse_constant=_finite)
    report.update({k: request[k] for k in ("revision", "profile", "mode", "idsSha256", "timings")})
    requested = request["idsSha256"] is not None
    report["idsStatus"] = "incomplete" if requested else "not requested"
    report["sha256"] = digest(model)
    file = open_model(model, request["profile"]["schema"])
    report["checks"] = compare(db, file, request)
    report["issueCount"] = sum(r["result"] != "Match" for r in report["checks"])
    if requested:
        if digest(ids) != request["idsSha256"]:
            raise ValueError("IDS file does not match the requested hash")
        report["idsIssues"] = run_ids(file, ids)
        if digest(ids) != request["idsSha256"]:
            raise ValueError("IDS changed during verification")
        report["idsStatus"] = "failed" if report["idsIssues"] else "passed"
    elif ids.exists():
        raise ValueError("Unexpected IDS file. Set idsSha256 or remove the file.")
    if digest(model) != report["sha256"] or digest(req) != report["requestSha256"]:
        raise ValueError("IFC or request changed during verification")
    report["status"] = "issues" if report["issueCount"] or report["idsIssues"] else "verified"


def check(folder: Path) -> dict:
    started = perf_counter()
    output, index = folder / "report.json", folder / "checks.sqlite"
    # A failed repeat cannot inherit a prior success. The report is always written last.
    output.unlink(missing_ok=True)
    index.unlink(missing_ok=True)
    report = dict(status="incomplete", checks=[], issueCount=0, idsIssues=[], idsStatus="incomplete")
    try:
        with closing(sqlite3.connect(index)) as db:
            _verify(folder, report, db)
            db.execute("CREATE TABLE run(metadata TEXT NOT NULL)")
            db.execute("INSERT INTO run VALUES(?)", (json.dumps({k:v for k,v in report.items() if k != "checks"}),))
            db.commit()
    except Exception as error:
        report.update(status="incomplete", error=f"{type(error).__name__}: {str(error)[:1000]}")
    report["verificationMs"] = round((perf_counter() - started) * 1000)
    temp = output.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Folder containing model.ifc and request.json")
    folder = parser.parse_args().folder
    try:
        report = check(folder)
    except Exception as error:
        print(f"Could not create the verification report. {error}")
        return 2
    print(f"{report['status'].upper()} | {len(report['checks'])} checks, {report['issueCount']} issues "
          f"| IDS {report['idsStatus']} | {folder / 'report.json'}")
    if "error" in report:
        print(report["error"])
    return {"verified": 0, "issues": 1, "incomplete": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
