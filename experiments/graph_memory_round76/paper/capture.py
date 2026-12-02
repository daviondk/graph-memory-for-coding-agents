"""Refresh the cost-view figure from the actual offline exhibit."""
from io import BytesIO
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
src = HERE.parent / "scale/demo/index.html"
with sync_playwright() as pw:
    windows = [Path(p) for p in ("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
                                 "C:/Program Files/Google/Chrome/Application/chrome.exe")]
    binary = next((str(p) for p in windows if p.is_file()), None)
    browser = pw.chromium.launch(headless=True, executable_path=binary, args=["--disable-background-networking"])
    try:
        page = browser.new_page(viewport={"width":1100,"height":920},device_scale_factor=1.5)
        page.goto(src.as_uri())
        page.get_by_role("button", name="Fewest file mentions").click()
        assert [page.locator("#"+s).inner_text() for s in ("ng","nm","attained")] == [
            "5","42","F09 moves from rank 15 to rank 2."]
        img = page.locator(".answer").screenshot()
        with Image.open(BytesIO(img)) as im:
            im.convert("RGB").save(HERE/"cost.png",optimize=True)
    finally:
        browser.close()
