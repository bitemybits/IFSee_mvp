"""Exercise a running IFSee --demo including its locally bundled That Open module."""
import argparse
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

cli = argparse.ArgumentParser()
cli.add_argument("--chromium")
cli.add_argument("--port", type=int, default=8742)
cli.add_argument("--shots", type=Path)
args = cli.parse_args()
origin = f"http://127.0.0.1:{args.port}/"
if args.shots:
    args.shots.mkdir(parents=True, exist_ok=True)

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=args.chromium, args=[
        "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    page = browser.new_page(viewport=dict(width=1440, height=920), locale="it-IT", color_scheme="light")
    requests, errors = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda req: requests.append(req.url))
    page.on("console", lambda m: errors.append(m.text[:200]) if m.type == "error" else None)
    page.goto(origin)
    engine = page.locator("#if-engine")
    canvas = page.locator(".ifv[data-engine=thatopen] canvas")
    page.wait_for_selector(".ifv canvas")
    assert not any("thatopen" in url for url in requests)
    engine.select_option("thatopen")
    expect(canvas).to_be_visible()
    expect(page.locator("#viewer canvas")).to_have_count(1)
    if args.shots:
        page.screenshot(path=args.shots/"light.png")
    page.locator("#if-theme").click()
    canvas.click()
    expect(page.locator(".ifv-info")).to_be_visible()
    expect(page.locator(".ifv-info")).to_contain_text("GlobalId")
    page.locator(".ifv-solo").click()
    expect(page.locator(".ifv-solo")).to_have_text("Mostra tutto")
    page.locator(".ifv-cancel").click()
    page.locator("[data-act=filter]").click()
    panel = page.locator(".ifv-filter")
    count = panel.locator('[role="status"]')
    total = int(count.inner_text().split("/")[-1])
    panel.locator("select").first.select_option(index=1)
    assert 0 < int(count.inner_text().split("/")[0]) < total
    panel.locator("select").last.select_option("ifcClass")
    panel.locator("input").fill("IfcWall")
    assert 0 < int(count.inner_text().split("/")[0]) < total
    if args.shots:
        page.screenshot(path=args.shots/"filter.png")
    panel.locator("input").fill("NO_SUCH_CLASS")
    expect(count).to_have_text(f"0 / {total}")
    canvas.click()
    expect(page.locator(".ifv-info")).to_be_hidden()
    for name in ["reset","top","cut","invert","edges","reset","edges"]:
        page.locator("[data-act="+name+"]").click()
    page.reload()
    expect(engine).to_have_value("thatopen")
    expect(page.locator("html")).to_have_attribute("data-theme","dark")
    expect(canvas).to_be_visible()
    page.locator("#if-list .if-item").nth(1).click()
    expect(page.locator("#if-meta .if-version")).to_have_text("V02")
    expect(canvas).to_be_visible()
    for width in [1000,390,320]:
        page.set_viewport_size(dict(width=width,height=850))
        page.locator("[data-act=filter]").click()
        expect(panel).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if width==390 and args.shots:
            page.screenshot(path=args.shots/"mobile.png")
        page.locator("[data-act=filter]").click()
    engine.select_option("ifsee")
    expect(page.locator(".ifv[data-engine=ifsee] canvas")).to_be_visible()
    assert not [url for url in requests if not url.startswith(origin)]
    assert not errors, errors
    print("PASS offline That Open preview, picking, isolation, filters, themes, resizing and viewer switch")
    browser.close()
