"""Time isolated IFC builds on the same geometry. No live database access."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import time

SCRIPT = Path(__file__).resolve()
# IFSee's Windows embedded Python uses a fixed ._pth pointing at the installed app.
sys.path.insert(0, str(SCRIPT.parent))

from ifsee.accelerator import MIN_BYTES
from ifsee.capture import digest, encode, gid
from ifsee.mesh import pack, unpack, _validator


def synthetic():
    for n in (128, 192):
        xyz, indices = [], []
        for y in range(n+1):
            for x in range(n+1):
                xyz.extend((x/8, y/8, (x*y % 17)/64))
                if x < n and y < n:
                    a = y*(n+1) + x
                    b = a + n + 1
                    indices.extend((a, a+1, b, b, a+1, b+1))
        yield pack(dict(vertices=xyz, indices=indices))


def stage(folder, meshes):
    # Use anonymous test identities for both sources. Only the mesh bytes vary.
    count = triangles = 0
    with (folder/"meshes.bin").open("wb") as binary, (folder/"patch.ndjson").open("wb") as patch, (
            folder/"verify.ndjson").open("wb") as audit:
        for count, data in enumerate(meshes, 1):
            shape = unpack(data)
            triangles += len(shape["indices"]) // 3
            key = str(count)
            item = dict(key=key, uid=key, guid=gid("trial", key), name="Sample", type="Mesh",
                        level="P0", source="", origin=[0., 0., 0.], ifcClass="IfcSlab",
                        properties={"Reference":key, "LoadBearing":False}, shape=digest(shape))
            audit.write(encode(item)+b"\n")
            patch.write(encode(dict(item=item, meshRef=item["shape"], meshOffset=binary.tell(),
                                    meshLength=len(data), shared=False))+b"\n")
            binary.write(data)
            del shape
    if not count:
        raise RuntimeError("No eligible meshes in the latest local preview. Try Compare.cmd.")
    (folder/"request.json").write_bytes(encode(dict(modelId="trial", name="Trial", levels=["P0"],
        total=count, incremental=False, patchCount=count)))
    return count, triangles


def measure(folder, mode):
    env = dict(os.environ, IFSEE_IFC_BACKEND=mode, IFSEE_IFC_REPORT="1",
               IFSEE_PROGRESS="0", IFSEE_CUDA_MIN_BYTES=str(MIN_BYTES))
    start = time.perf_counter()
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--worker", str(folder)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    elapsed = time.perf_counter() - start
    lines = result.stdout.decode("utf-8", "replace").splitlines()
    reports = [line.removeprefix("IFSEE_BACKEND ") for line in lines if line.startswith("IFSEE_BACKEND ")]
    if result.returncode or len(reports) != 1:
        reason = lines[-1][:180] if lines else f"exit {result.returncode}"
        raise RuntimeError(f"{mode} build or verification failed ({reason})")
    stats = json.loads(reports[0])
    if stats["requested"] != mode:
        raise RuntimeError("Wrong worker backend")
    stats["seconds"] = round(elapsed, 6)
    shutil.rmtree(folder/"model.rdb")
    (folder/"index.json").unlink()
    return stats


def compare(args):
    from trial_sample import latest_meshes
    modes = ["cpu", "cpp", "cuda"]
    validator = bool(_validator())
    if not validator:
        print("Warning. Baseline is using Python validation. The 0.6 DLL is unavailable.")
    results = []
    with tempfile.TemporaryDirectory(prefix="ifsee-trial-") as tmp:
        folder = Path(tmp)
        count, triangles = stage(folder, latest_meshes() if args.latest else synthetic())
        print(f"{count} meshes, {triangles:,} triangles. Each run builds, reopens and verifies the IFC.")
        for trial in range(args.runs):
            for mode in modes:
                print(f"Run {trial+1}/{args.runs}  {mode:4}  ", end="", flush=True)
                row = measure(folder, mode)
                results.append(row)
                print(f"{row['seconds']:.3f} s   verified   CPU {row['cpu']}   C++ {row['cpp']}   "
                      f"CUDA {row['cuda']}", row["fallback"] or "", flush=True)
            modes = modes[1:] + modes[:1]  # Rotate order to reduce first-run bias.
    medians = {}
    for mode in ("cpu", "cpp", "cuda"):
        runs = [r for r in results if r["requested"] == mode]
        if all(r[mode] == count and not r["fallback"] for r in runs):
            medians[mode] = median(r["seconds"] for r in runs)
            print(f"{mode.upper()} median   {medians[mode]:.3f} s")
            if mode != "cpu":
                native = median(r["nativeSeconds"] for r in runs)
                print(f"  Native mesh calls   {native*1000:.2f} ms ({100*native/medians[mode]:.2f}% of worker time)")
        else:
            print(f"{mode.upper()} comparison unavailable. Fallback or mixed execution.")
    if "cuda" in medians and "cpp" in medians:
        print(f"CUDA time as a percentage of C++ time   {100*medians['cuda']/medians['cpp']:.1f}% (lower is better)")
    if args.report:
        report = dict(completedUtc=datetime.now(timezone.utc).isoformat(),
                      source="local-sample" if args.latest else "synthetic", triangles=triangles,
                      meshes=count, baselineCppValidator=validator, medianSeconds=medians, runs=results)
        args.report.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
        print(f"Saved {args.report.name}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        sys.argv = ["ifsee.native", "build", sys.argv[2]]
        runpy.run_module("ifsee.native", run_name="__main__")
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--latest", action="store_true", help="Sample the local IFSee preview")
        parser.add_argument("--runs", type=int, choices=range(1, 11), default=3)
        parser.add_argument("--report", type=Path)
        try:
            compare(parser.parse_args())
        except (RuntimeError, OSError, ValueError) as exc:
            sys.exit(f"Trial stopped. No new report. {exc}")
