from playwright.sync_api import sync_playwright
from pathlib import Path
import subprocess, socket, time
root=Path(__file__).resolve().parents[1]
with socket.socket() as s:
    s.bind(("127.0.0.1",0)); port=s.getsockname()[1]
server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(root)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
url=f"http://127.0.0.1:{port}/"
try:
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1",port),timeout=.3):break
        except OSError:time.sleep(.1)
    with sync_playwright() as p:
        browser=p.chromium.launch()
        for size in [{"width":1440,"height":900},{"width":390,"height":844}]:
            page=browser.new_page(viewport=size)
            page.route("**/api/client-account.php",lambda r:r.fulfill(status=401,content_type="application/json",body='{"error":"Unauthorized"}'))
            page.goto(url,wait_until="domcontentloaded")
            page.locator("#page-main").wait_for(state="visible")
            if size["width"]<760:
                page.locator("#burger").click()
            page.locator('nav.site a[href="#page-account"]').click()
            assert page.url==url+"#page-account"
            page.locator("#page-account").wait_for(state="visible")
            assert page.locator("#page-main").is_hidden()
            assert page.locator("header.site").is_visible()
            page.get_by_role("button",name="Посмотреть демонстрацию").click()
            page.get_by_role("button",name="Посмотреть готовый кабинет").click()
            page.get_by_role("button",name="Мои записи").click()
            assert page.locator("#page-account").get_by_text("Массаж",exact=True).is_visible()
            page.get_by_role("button",name="Профиль",exact=True).click()
            page.locator("#profileName").fill("Тест КЛИО")
            page.get_by_role("button",name="Сохранить изменения").click()
            assert page.get_by_text("Изменения сохранены.",exact=True).is_visible()
            page.get_by_role("button",name="Выйти",exact=True).click()
            page.get_by_role("button",name="Получить код").wait_for()
            page.goto(url+"#page-prices")
            page.locator("#page-prices").wait_for(state="visible")
            assert page.locator("#page-account").is_hidden()
            page.goto(url+"#page-account")
            assert page.get_by_role("button",name="Получить код").is_visible()
            print("PASS website account tab, demo, profile, logout, navigation",size,flush=True)
            page.close()
        browser.close()
finally:
    server.terminate();server.wait(timeout=5)
