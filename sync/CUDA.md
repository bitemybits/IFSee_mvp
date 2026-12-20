# IFSee CUDA trial for Windows x64

This experiment compares three ways of preparing triangle meshes for IFC4. It uses the IFSee Sync 0.6 Windows runtime already installed on your PC. The trial does not install software, change the Revit add-in or write to your revision history.

## Run the comparison

1. Extract the entire ZIP to a writable local folder. Leave the existing IFSee installation in place.
2. Run **Compare.cmd** for a synthetic test with 106,496 triangles. The result is saved as `results.json`.
3. For a sample from your model, start IFSee Sync on its usual port, wait for background conversion to finish and run **Compare-Latest.cmd**. Look for **Saved results-latest.json**. A failed run leaves any previous report in place.
4. Check the CUDA mesh count. A zero count means the GPU did no work. Compare the three median times only when all three appear. Lower is better. Repeat with Revit idle before drawing conclusions from small differences.

The optional model test reads the newest non-demo binary preview from `127.0.0.1:8741`. It scans at most 64 MiB and samples up to 32 distinct meshes of at least 256 KiB each, with a combined limit of 16 MiB. A model with small parts or a single very large mesh can yield no sample. Each mesh is assigned a synthetic slab identity and test properties. No model data is uploaded. Geometry and temporary IFC databases are written under the local temporary directory and removed on normal exit. The report contains counts, timing, backend and fallback details only.

## What the timings cover

Each mode gets the same input in a fresh worker, three times in rotating order. The total includes startup, building a temporary IFC model in RocksDB, reopening it and checking persisted geometry, identities and properties against the input. Geometry sampling, Revit capture, catalog ingestion and final STEP file export are outside the timer.

| Mode | Work performed |
| --- | --- |
| CPU | The 0.6 baseline, with C++ mesh checks and Python index conversion |
| CPP | Combined coordinate checks, index validation and one-based IFC index conversion in C++ |
| CUDA | The same combined work in a CUDA kernel on device 0 |

The JSON fields `buildSeconds` and `verifySeconds` break out IFC creation and readback. `nativeSeconds` measures time inside the optional C++ calls, including driver initialization and transfers when CUDA runs. It overlaps build time. CPU baseline runs have no such call and report zero. A tiny C++ share leaves little time for CUDA to save. Large differences between successive runs warrant another test.

A compatible NVIDIA driver is required for the GPU path. The ZIP includes embedded PTX built with CUDA 11.8 for compute_60. It loads the Windows system driver on demand. No CUDA Toolkit installation is needed for the trial. A missing driver or CUDA call failure switches that worker to C++. A missing companion library uses the baseline. Mixed and fallback runs never contribute to a CUDA median. A verification failure stops the benchmark.

## Running the branch from source

The optional worker in this branch also handles incremental edits. The service defaults to `IFSEE_IFC_BACKEND=cpu`. For an isolated development run, place the two native libraries in `sync/ifsee`, use a Python environment with the pinned dependencies, and run from `sync` in a new PowerShell window.

```powershell
$env:IFSEE_IFC_BACKEND = "cuda"
$trialHome = Join-Path $env:TEMP ("ifsee-trial-" + [guid]::NewGuid())
python -B -m ifsee --home $trialHome --port 8751
```

This opens a separate empty catalog. The installed Revit bridge continues to use its usual inbox. Use a copy of a self-contained test capture for development. Choose `cpp` for the C++ control. Inspect `IFSEE_BACKEND` in the trial log for the actual backend counts. Unchanged snapshots bypass the worker. Parameter-only patches skip mesh conversion. Packed meshes below 256 KiB use the baseline. Developers can set `IFSEE_CUDA_MIN_BYTES=0` for small fixtures. The comparison scripts always use 256 KiB.

The serial worker checks the input CRC and canonical geometry hash. It processes each eligible mesh in chunks with a 32 MiB scratch buffer plus a status word. The service discards an unsuccessful staging copy and retries once on the original CPU path before applying its existing rebuild policy. Only verified snapshots can be published.

## Build and test

On Linux x64, use Python 3.12, a C++17 compiler and CUDA 11.8 headers and NVRTC. Set `CUDA_HOME` to the toolkit directory. To also cross-compile the Windows trial, set `ZIG` to a Zig 0.13.0 executable. From `sync` run the following commands.

```sh
python native/cuda/build_ptx.py artifacts --nvrtc "$CUDA_HOME/lib64/libnvrtc.so"
sh native/cuda/build_driver.sh artifacts "$CUDA_HOME/include" "$ZIG"
g++ -shared -fPIC -O3 -fvisibility=hidden -fno-exceptions -fno-rtti -nostdlib native/mesh.cpp -o ifsee/ifsee_mesh.so
cp artifacts/ifsee_convert.so ifsee/
python -B -m unittest discover -s tests
IFSEE_IFC_BACKEND=cuda python -B -m unittest discover -s tests -p test_convert_library.py
python -B compare_cuda.py --runs 3 --report results.json
```

Omit the third argument to `build_driver.sh` for Linux only. For Windows, also build the baseline validator and package both DLLs.

```sh
"$ZIG" c++ -target x86_64-windows-gnu -O3 -g0 -fno-exceptions -fno-rtti -c native/mesh.cpp -o artifacts/mesh.o
"$ZIG" lld-link /dll /noentry /nodefaultlib /machine:x64 /timestamp:0 /out:artifacts/ifsee_mesh.dll artifacts/mesh.o
python packaging/build_cuda_trial.py --dll-dir artifacts
```
