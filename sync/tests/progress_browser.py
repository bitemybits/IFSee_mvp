"""Run from sync with python tests/progress_browser.py. No live service needed."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ifsee.demo import demo
from ifsee.mesh import binary_preview, pack

cli = argparse.ArgumentParser()
cli.add_argument("--chromium")
cli.add_argument("--shots", type=Path)
args = cli.parse_args()
if args.shots:
    args.shots.mkdir(exist_ok=True, parents=True)

meta, elements = demo(1)
rows = [{k: v for k, v in element.items() if k not in ("vertices", "indices")}
        | dict(shape=element["key"], origin=[0, 0, 0]) for element in elements]
meshes = {element["key"]: pack(element) for element in elements}
binary = b"".join(binary_preview(rows, meshes.__getitem__))
quality = dict(profile="IFSee", rules=[], issues=[], total=1, passed=1, failed=0, percent=100, affected=0)
record = dict(id="a"*32, name=meta["name"], modelId=meta["modelId"], links=meta["links"],
              version=1, createdAt=datetime.now(timezone.utc).isoformat(), startedAt=meta["startedAt"],
              seconds=2.5, count=len(elements), added=len(elements), dbSeconds=2, captureSeconds=.5,
              ifcStatus="building", quality=quality, binaryPreview=True, ifcBackend="cuda",
              stages=[dict(stage="catalog", phase="Lettura <test>", seconds=1.25)])
job = dict(name=record["name"], phase="Costruzione IFC", stage="build", overallPercent=65,
           done=7214, total=12000, detail="IfcWall · Parete esterna 30 cm",
           stageSeconds=683, elapsed=821, idleSeconds=.5)
state = dict(active=[job], exports=[record], errors=[])
retries, previews = [], []


def route(request):
    path = urlsplit(request.request.url).path
    if path == "/api/exports":
        request.fulfill(json=state)
    elif path == f"/api/exports/{record['id']}/retry":
        retries.append((request.request.method, request.request.headers.get("x-ifsee-retry")))
        record.update(ifcStatus="queued", ifcError="")
        request.fulfill(status=202, json={})
    elif path.endswith("/quality"):
        request.fulfill(json=quality)
    elif path.endswith("/preview.bin"):
        previews.append("binary")
        request.fulfill(content_type="application/octet-stream", body=binary)
    elif path.endswith("/preview"):
        previews.append("json")
        request.fulfill(json={"elements": elements})
    elif path == "/":
        request.fulfill(path=ROOT / "web/index.html")
    elif path in ("/app.js", "/viewer.js", "/style.css", "/viewer.css", "/screener.css", "/screener.js"):
        request.fulfill(path=ROOT / "web" / path[1:])
    else:
        request.fulfill(status=404)


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.chromium,
        args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(locale="it-IT", color_scheme="light")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", route)
    page.goto("http://127.0.0.1:8741/")
    page.wait_for_selector(".ifv canvas")
    page.evaluate("window.previewCanvas = document.querySelector('.ifv canvas')")
    download = page.locator("#if-download")
    badge = page.locator("#if-meta .if-state")
    history_badge = page.locator("#if-list .if-state")
    expect(download).to_be_disabled()
    expect(badge).to_have_text("IFC in preparazione")
    expect(history_badge).to_have_text("IFC in preparazione")
    backend = page.locator(".if-backend")
    expect(backend).to_have_text("CUDA richiesto")
    theme = page.get_by_role("button", name="Tema scuro")
    expect(theme).to_have_attribute("aria-pressed", "false")
    if args.shots:
        page.screenshot(path=args.shots / "job-light.png")
    theme.click()
    expect(theme).to_have_attribute("aria-pressed", "true")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.locator("#if-check").click()
    expect(page.locator(".qc-grade")).to_contain_text("100%")
    if args.shots:
        page.screenshot(path=args.shots / "screener-dark.png")
    page.keyboard.press("Escape")
    for w, h in [(1440,900), (980,750), (390,844), (320,700)]:
        page.set_viewport_size({"width":w, "height":h})
        card = page.locator(("#if-active" if w > 960 else "#if-mobile-active") + " .if-job")
        expect(card).to_be_visible()
        expect(card).to_contain_text("Costruzione IFC")
        expect(card).to_contain_text("IfcWall")
        expect(card.locator(".if-counts span")).to_have_text(re.compile(r"7\.?214 di 12\.000"))
        expect(card.locator(".if-counts b")).to_have_text(re.compile(r"4\.?786 rimanenti"))
        expect(card.locator(".if-track")).to_have_attribute("aria-valuenow", "7214")
        expect(card.locator(".if-overall b")).to_have_attribute("aria-valuenow", "65")
        expect(card.locator(".if-overall small")).to_contain_text("35%")
        expect(card.locator(".if-overall small")).to_contain_text("stima")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), w
        assert page.locator(".if-header").evaluate("e => e.scrollWidth <= e.clientWidth"), w
        assert card.evaluate("e => e.scrollWidth <= e.clientWidth"), w
        if args.shots:
            page.screenshot(path=args.shots / f"job-{w}.png")
    page.set_viewport_size({"width":1440, "height":900})
    card = page.locator("#if-active .if-job")
    # A second stage must use its own total. An element name may contain markup.
    job.update(stage="verify", phase="Verifica IFC", total=2, done=1, overallPercent=99,
               detail="<img src=x>", idleSeconds=41)
    expect(card.locator(".if-counts b")).to_have_text("1 rimanente")
    expect(card.locator(".if-overall small")).to_contain_text("1%")
    expect(card).to_contain_text("Ultimo aggiornamento 41 s fa")
    expect(card).to_contain_text("<img src=x>")
    assert not card.locator("img").count()
    state["active"] = [dict(name="Edificio", phase="Lettura Revit", elapsed=7)]
    expect(card).to_contain_text("Lettura Revit")
    assert card.locator(".if-track").get_attribute("aria-valuenow") is None
    expect(card.locator(".if-counts")).to_be_hidden()
    expect(card.locator(".if-last-update")).to_be_hidden()
    expect(card.locator(".if-detail")).to_be_hidden()
    expect(card.locator(".if-overall")).to_be_hidden()
    record.update(ifcStatus="failed", ifcError="Errore <img src=x>")
    state["active"] = []
    expect(card).to_have_count(0)
    expect(download).to_be_disabled()
    expect(badge).to_have_text("Errore IFC")
    expect(history_badge).to_have_text("Errore IFC")
    expect(page.locator("#if-build-error")).to_contain_text("Errore <img src=x>")
    assert not page.locator("#if-build-error img").count()
    if args.shots:
        page.screenshot(path=args.shots / "job-failed.png")
    page.locator("#if-retry").click()
    expect(badge).to_have_text("IFC in coda")
    expect(download).to_be_disabled()
    expect(page.locator("#if-build-error")).to_be_hidden()
    assert retries == [("POST", "1")], retries
    record.update(ifcStatus="ready", ifcBuildSeconds=6.5, geometryWritten=0, captureReused=record["count"]-1,
                  geometryChanged=0, dataChanged=1, placementChanged=0,
                  ifcBackendStats=dict(requested="cuda", cpu=0, cpp=0, cuda=0, fallback=None),
                  ifcStages=[dict(stage="build", phase="Scrittura IFC", seconds=5.75)])
    page.locator("#if-refresh").click()
    expect(badge).to_have_text("IFC pronto · 100%")
    expect(history_badge).to_have_text("IFC pronto · 100%")
    expect(download).to_be_enabled()
    expect(backend).to_have_text("Nessuna nuova mesh")
    expect(page.locator("#if-metrics")).to_contain_text("6,50")
    assert page.evaluate("window.previewCanvas === document.querySelector('.ifv canvas')")
    assert previews == ["binary"], previews
    page.locator("#if-details").click()
    expect(page.locator("#if-dialog")).to_contain_text("Lettura <test>")
    expect(page.locator("#if-dialog")).to_contain_text("1,25 s")
    expect(page.locator("#if-dialog")).to_contain_text("5,75 s")
    expect(page.get_by_text("Geometrie riutilizzate in Revit").locator("..").locator("dd")).to_have_text(str(len(elements)-1))
    expect(page.get_by_text("Geometrie estratte in Revit").locator("..").locator("dd")).to_have_text("1")
    expect(page.locator("#if-dialog")).to_contain_text("Mesh scritte in IFC")
    expect(page.locator("#if-dialog")).to_contain_text("Sync CUDA")
    expect(page.locator("#if-dialog")).to_contain_text("0 / 0 / 0")
    expect(page.locator("#if-dialog")).to_contain_text("Elementi modificati per tipo di intervento")
    if args.shots:
        page.screenshot(path=args.shots / "details-dark.png")
    page.keyboard.press("Escape")
    for gpu, cpp, message in [(2,0,"CUDA"), (1,1,"CUDA + CPU"), (0,2,"Ripiego su CPU")]:
        record["ifcBackendStats"].update(cuda=gpu,cpp=cpp,fallback="CUDA error 792" if cpp else None)
        page.locator("#if-refresh").click()
        expect(backend).to_have_text(message)
    # Only carry an intact preview across a byte-identical, complete successor.
    same = dict(record, id="b"*32, version=2, previousId=record["id"], mode="reused",
                unchanged=record["count"], added=0, modified=0, removed=0)
    state["exports"].insert(0, same)
    page.locator("#if-refresh").click()
    expect(page.locator("#if-meta .if-version")).to_have_text("V02")
    expect(backend).to_have_text("IFC riutilizzato")
    assert page.evaluate("window.previewCanvas === document.querySelector('.ifv canvas')")
    assert previews == ["binary"], previews
    # A deletion leaves all surviving rows unchanged, but must reload geometry.
    state["exports"].insert(0, dict(same, id="c"*32, version=3, previousId=same["id"],
                                    count=len(elements)-1, unchanged=len(elements)-1, removed=1))
    page.locator("#if-refresh").click()
    expect(page.locator("#if-meta .if-version")).to_have_text("V03")
    page.wait_for_selector(".ifv canvas")
    assert page.evaluate("window.previewCanvas !== document.querySelector('.ifv canvas')")
    assert previews == ["binary", "binary"], previews
    # Older revisions keep their JSON preview and can still be downloaded.
    state["exports"] = [record]
    record.pop("ifcStatus")
    record.pop("binaryPreview")
    page.reload()
    page.wait_for_selector(".ifv canvas")
    assert previews == ["binary", "binary", "json"], previews
    expect(download).to_be_enabled()
    expect(theme).to_have_attribute("aria-pressed", "true")
    theme.click()
    page.emulate_media(color_scheme="dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    page.evaluate("localStorage.removeItem('ifsee.theme')")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert not errors, errors
    browser.close()
print("PASS overall and phase progress, IFC status/retry, screener, binary and legacy previews, mobile layout and themes")
