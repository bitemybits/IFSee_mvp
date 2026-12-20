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

cli = argparse.ArgumentParser()
cli.add_argument("--chromium")
cli.add_argument("--shots", type=Path)
args = cli.parse_args()
if args.shots:
    args.shots.mkdir(exist_ok=True, parents=True)

meta, elements = demo(1)
record = dict(id="a"*32, name=meta["name"], modelId=meta["modelId"], links=meta["links"],
              version=1, createdAt=datetime.now(timezone.utc).isoformat(), startedAt=meta["startedAt"],
              seconds=2.5, count=len(elements), added=len(elements), dbSeconds=2, captureSeconds=.5,
              stages=[dict(stage="catalog", phase="Lettura <test>", seconds=1.25)])
job = dict(name="Modello architettonico – Lotto B", phase="Costruzione IFC", stage="build",
           done=7214, total=12000, detail="IfcWall · Parete esterna 30 cm",
           stageSeconds=683, elapsed=821, idleSeconds=.5)
state = dict(active=[job], exports=[record], errors=[])


def route(request):
    path = urlsplit(request.request.url).path
    if path == "/api/exports":
        request.fulfill(json=state)
    elif path.endswith("/preview"):
        request.fulfill(json={"elements": elements})
    elif path == "/":
        request.fulfill(path=ROOT / "web/index.html")
    elif path in ("/app.js", "/viewer.js", "/style.css", "/viewer.css", "/screener.css"):
        request.fulfill(path=ROOT / "web" / path[1:])
    else:
        request.fulfill(status=404)


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.chromium,
        args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(locale="it-IT")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", route)
    page.goto("http://127.0.0.1:8741/")
    page.wait_for_selector(".ifv canvas")
    page.evaluate("window.previewCanvas = document.querySelector('.ifv canvas')")
    for w, h in [(1440,900), (980,750), (390,844), (320,700)]:
        page.set_viewport_size({"width":w, "height":h})
        card = page.locator(("#if-active" if w > 960 else "#if-mobile-active") + " .if-job")
        expect(card).to_be_visible()
        expect(card).to_contain_text("Costruzione IFC")
        expect(card).to_contain_text("IfcWall")
        expect(card.locator(".if-counts span")).to_have_text(re.compile(r"7\.?214 di 12\.000"))
        expect(card.locator(".if-counts b")).to_have_text(re.compile(r"4\.?786 rimanenti"))
        expect(page.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "7214")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), w
        assert card.evaluate("e => e.scrollWidth <= e.clientWidth"), w
        if args.shots:
            page.screenshot(path=args.shots / f"job-{w}.png")
    page.set_viewport_size({"width":1440, "height":900})
    card = page.locator("#if-active .if-job")
    # A second stage must use its own total. An element name may contain markup.
    job.update(stage="verify", phase="Verifica IFC", total=2, done=1,
               detail="<img src=x>", idleSeconds=41)
    expect(card.locator(".if-counts b")).to_have_text("1 rimanente")
    expect(card).to_contain_text("Ultimo aggiornamento 41 s fa")
    expect(card).to_contain_text("<img src=x>")
    assert not card.locator("img").count()
    state["active"] = [dict(name="Edificio", phase="Lettura Revit", elapsed=7)]
    expect(card).to_contain_text("Lettura Revit")
    assert card.locator(".if-track").get_attribute("aria-valuenow") is None
    expect(card.locator(".if-counts")).to_be_hidden()
    expect(card.locator(".if-last-update")).to_be_hidden()
    expect(card.locator(".if-detail")).to_be_hidden()
    state["active"] = []
    expect(card).to_have_count(0)
    assert page.evaluate("window.previewCanvas === document.querySelector('.ifv canvas')")
    page.locator("#if-details").click()
    expect(page.locator("#if-dialog")).to_contain_text("Lettura <test>")
    expect(page.locator("#if-dialog")).to_contain_text("1,25 s")
    assert not errors, errors
    browser.close()
print("PASS live progress, stage transitions, older jobs, details, mobile layout and preview retention")
