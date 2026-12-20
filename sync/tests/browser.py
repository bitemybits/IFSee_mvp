"""Optional end-to-end smoke test against a live --demo, or a single-file offline build."""
import argparse
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen
import json
import time

from playwright.sync_api import sync_playwright
import ifcopenshell as ifc

cli = argparse.ArgumentParser()
cli.add_argument("--html", type=Path)
cli.add_argument("--port", type=int, default=8742)
cli.add_argument("--chromium")
args=cli.parse_args()
origin = args.html.resolve().as_uri() if args.html else f"http://127.0.0.1:{args.port}/"
if not args.html:
    for i in range(150):
        try:
            state=json.load(urlopen(origin+"api/exports",timeout=4))
            if state["errors"]:
                raise ValueError(state["errors"])
            if any(r.get("ifcStatus") == "failed" for r in state["exports"]):
                raise ValueError("Demo conversion failed")
            if len(state["exports"]) == 3 and all(
                    r.get("ifcStatus", "ready") == "ready" for r in state["exports"]):
                break
        except OSError:
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("Demo not loaded")

with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.chromium,
        args=["--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader"])
    page = browser.new_page(viewport=dict(width=1440,height=900), locale="it-IT")
    page.set_default_timeout(10000)
    errors=[]
    page.on("pageerror", lambda e:errors.append(e))
    page.on("console",lambda m:print(m.type,m.text[:130]) if m.type=="error" else None)
    if args.html:
        page.set_offline(True) if hasattr(page,'set_offline') else page.context.set_offline(True)
    page.goto(origin)
    page.wait_for_selector('.ifv canvas')
    page.locator('#if-details').click()
    report = page.locator('#if-mapping-report')
    report.locator('summary').last.click()
    assert 'Parametri principali' in report.inner_text()
    assert 'Reference' in report.inner_text() and 'UniqueId' in report.inner_text()
    assert 'Pset_WallCommon' in report.inner_text()
    if not report.locator('details').first.evaluate('(el) => el.open'):
        report.locator('summary').first.click()
    assert 'IfcWall' in report.inner_text()
    page.keyboard.press('Escape')
    for n, count in enumerate((199,196,192)):
        page.locator('#if-list button').nth(n).click()
        page.wait_for_selector('.ifv canvas')
        page.locator('[data-act=cut]').click()
        page.wait_for_selector('.ifv-section:not([hidden])')
        page.locator('[data-act=invert]').click()
        page.locator('[data-act=reset]').click()
        page.locator('#if-check').click()
        page.wait_for_selector('.qc-focus')
        print('Screen',page.locator('.qc-grade strong').inner_text())
        with page.expect_download() as csv:
            page.locator('.qc-csv').click()
        assert csv.value.path().read_bytes().startswith(b'\xef\xbb\xbf')
        page.locator('.qc-focus').first.click()
        assert page.locator('.ifv-info').is_visible()
        with page.expect_download(timeout=30000) as dl:
            page.locator('#if-download').click()
        path=Path(d)/f"V{3-n}.ifc"
        dl.value.save_as(path)
        f=ifc.open(path)
        assert len(f.by_type("IfcElement"))==count
        print(path.name, count, path.stat().st_size)
        page.wait_for_function("!document.getElementById('if-metrics').innerText.includes('Su richiesta')")
    page.set_viewport_size(dict(width=390,height=844))
    page.locator('#if-history-open').click()
    page.locator('#if-list .if-item').first.click()
    page.wait_for_selector('.ifv canvas')
    assert 'V03' in page.title()
    page.locator('.if-header [data-guide]').click()
    assert page.locator('dialog[open]').is_visible()
    page.keyboard.press('Escape')
    assert not errors, errors
    browser.close()
