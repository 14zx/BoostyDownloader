"""Capture the actual app UI using synthetic data; never connects to Boosty."""
from pathlib import Path
import re
import os
import json
from urllib.parse import quote
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"docs"/"screenshots"
OUT.mkdir(parents=True,exist_ok=True)
html=(ROOT/"app/templates/index.html").read_text(encoding="utf-8")
html=re.sub(r"\{\{ url_for\('static',filename='([^']+)'\) \}\}",r"/static/\1",html)
authors=[
    {"id":1,"name":"Digital Art Studio","handle":"@digitalart","slug":"digitalart","origin":"subscription","level":"Обучение","post_count":8},
    {"id":2,"name":"Creative Space","handle":"@creativespace","slug":"creativespace","origin":"subscription","level":"Материалы","post_count":3},
    {"id":3,"name":"Tech & Design","handle":"@techdesign","slug":"techdesign","origin":"manual","level":"","post_count":2},
]
titles=["[1] Основы цифровой иллюстрации","[2] Цвет и композиция","[3] Свет и тени","[4] Детализация рисунка","[5] Финальная работа","Настройка рабочего пространства","Практика: быстрые эскизы","Разбор кистей и текстур","Монтаж творческого проекта","Подборка референсов","Рабочий процесс дизайнера","Проектирование интерфейса","Удобная организация проектов"]
items=[]
for i,title in enumerate(titles,1):
    aid=1 if i<=8 else 2 if i<=11 else 3
    a=authors[aid-1]
    tag= "Цифровая иллюстрация" if i<=5 else "Рабочий процесс" if i<=8 else "Творческие проекты" if aid==2 else "Дизайн"
    items.append({"id":i,"author_id":aid,"author_name":a["name"],"slug":a["slug"],"source_id":f"{a['slug']}:00000000-0000-0000-0000-{i:012d}","title":title,"kind":"Видео","emoji":"🎬","published":f"2026-01-{i:02}","published_at":int(datetime(2026,1,i,14,30,tzinfo=timezone.utc).timestamp()),"excerpt":"В этом выпуске разбираем практические приёмы, показываем этапы работы и делимся дополнительными материалами для самостоятельной практики.","tag_first_seen":{tag.casefold():int(datetime(2026,1,20,tzinfo=timezone.utc).timestamp())},"category":tag,"tags":[{"key":tag.casefold(),"title":tag}],"downloaded":int(i in (1,8,11,12)),"downloaded_at":1767225600+i*3600,"available":1,"files":[]})
queues=[]
for i,status,progress,speed in [(2,"downloading",68,3500000),(3,"downloading",37,1700000),(4,"downloading",14,8000000),(5,"queued",0,0),(1,"done",100,0)]:
    x=items[i-1]
    total=145*1024*1024 if status!="queued" else 0
    queues.append({"id":i,"item_id":i,"title":x["title"],"author_name":x["author_name"],"dest_tag":x["category"],"dest_root":"D:\\Boosty","status":status,"progress":progress,"bytes_done":int(total*progress/100),"bytes_total":total,"speed":speed,"part_no":1 if total else 0,"parts_total":1 if total else 0,"detail":"Видео 1 из 1" if status=="downloading" else "Готово" if status=="done" else ""})
state={"items":items,"authors":authors,"queue":queues,"download_dir":"D:\\Boosty","account":{"name":"Демонстрационный профиль"},"demo":False,"parallelism":3,"update":{"current":"0.5.3","latest":"0.5.3","status":"current","enabled":True,"message":"Установлена актуальная версия.","checked_at":1767225600},"sync":{"status":"done","total":3,"completed":3,"authors":3,"posts":13,"errors":0,"message":"Демонстрационные данные — 3 автора, 13 публикаций","current":""}}
# Start disconnected and verify both paste and file import using fictional credentials.
state["account"]=None
FAKE_TOKEN="demo-access-token-for-browser-test"
fake_cookie=quote(json.dumps({"accessToken":FAKE_TOKEN,"refreshToken":"not-used-demo"}),safe="{}")
fake_export=json.dumps([{"name":"analytics","domain":".boosty.to","value":"demo"},
                       {"name":"auth","domain":".boosty.to","path":"/","value":fake_cookie}],indent=2)
auth_requests=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True,executable_path=os.environ.get('PW_CHROMIUM_EXECUTABLE'),args=['--no-sandbox'])
    page=browser.new_page(viewport={"width":1440,"height":960},device_scale_factor=1)
    def handle(route):
        path=route.request.url.split("127.0.0.1:8765",1)[1].split("?",1)[0]
        if path=="/":
            route.fulfill(content_type="text/html; charset=utf-8",body=html)
        elif path in ["/static/style.css","/static/app.js"]:
            route.fulfill(content_type="text/css; charset=utf-8" if path.endswith(".css") else "application/javascript; charset=utf-8",body=(ROOT/"app"/path.lstrip("/")).read_text(encoding="utf-8"))
        elif path=="/api/state":
            route.fulfill(json=state)
        elif path=="/api/auth/connect":
            auth_requests.append(route.request.post_data_json)
            if route.request.post_data_json!={"token":FAKE_TOKEN}:
                route.fulfill(status=400,json={"error":"Unexpected demo payload"})
            else:
                state["account"]={"name":"Демонстрационный профиль"}
                route.fulfill(json={"account":state["account"],"sync":state["sync"]})
        elif path=="/api/auth/disconnect":
            state["account"]=None
            route.fulfill(json={"ok":True})
        else:
            route.fulfill(status=404,body="demo route not available")
    page.route("http://127.0.0.1:8765/**",handle)
    # Reject every other network request: all data is synthetic and local.
    page.route("**/*",lambda route:route.fallback() if route.request.url.startswith("http://127.0.0.1:8765/") else route.abort())
    page.goto("http://127.0.0.1:8765/")
    page.get_by_role("heading",name="Авторы",exact=True).wait_for()
    page.locator("#connect").click()
    expect(page.locator("#authJson")).to_be_visible()
    page.screenshot(path=str(OUT/"auth.png"),full_page=False,animations="disabled")
    page.locator("#authJson").fill("[invalid JSON")
    page.locator("#authSubmit").click()
    expect(page.locator("#modalError")).to_contain_text("Некорректный JSON")
    assert not auth_requests
    page.locator("#configFile").set_input_files({"name":"cookies.json","mimeType":"application/json","buffer":fake_export.encode("utf-8")})
    expect(page.locator("#authImportStatus")).to_contain_text("Токен найден")
    page.locator("#authSubmit").click()
    expect(page.locator("#disconnect")).to_be_visible()
    page.locator("#disconnect").click()
    expect(page.locator("#connect")).to_be_visible()
    page.locator("#connect").click()
    page.locator("#authJson").fill(fake_export)
    expect(page.locator("#authImportStatus")).to_contain_text("JSON распознан")
    page.locator("#authSubmit").click()
    expect(page.locator("#disconnect")).to_be_visible()
    assert auth_requests==[{"token":FAKE_TOKEN},{"token":FAKE_TOKEN}]
    page.screenshot(path=str(OUT/"authors.png"),full_page=False,animations="disabled")
    page.locator('[data-author="1"]').click()
    page.get_by_role("heading",name="Профиль автора",exact=True).wait_for()
    assert page.locator(".feed-post h2").first.inner_text()==titles[7]
    page.locator("#dateFrom").fill("2026-01-07")
    assert page.locator(".feed-post").count()==2
    page.locator("#clearDates").click()
    page.screenshot(path=str(OUT/"profile.png"),full_page=False,animations="disabled")
    page.locator('[data-profile-view="tags"]').click()
    assert page.locator(".tag-history-row").count()==2
    page.locator("#tagSort").select_option("firstNew")
    assert "Рабочий процесс" in page.locator(".tag-history-row").first.inner_text()
    page.screenshot(path=str(OUT/"tags.png"),full_page=True,animations="disabled")
    page.locator('[data-profile-view="grid"]').click()
    page.locator('label.tag-option').filter(has_text='Цифровая иллюстрация').click()
    page.locator('label.tag-option').filter(has_text='Рабочий процесс').click()
    page.locator("#selectAll").click()
    page.screenshot(path=str(OUT/"catalog.png"),full_page=False,animations="disabled")
    page.locator('.nav[data-page="downloads"]').click()
    page.get_by_role("heading",name="Центр загрузок").wait_for()
    page.screenshot(path=str(OUT/"downloads.png"),full_page=False,animations="disabled")
    page.locator("#settingsBtn").click()
    page.get_by_role("heading",name="Обновления приложения").wait_for()
    page.screenshot(path=str(OUT/"settings.png"),full_page=False,animations="disabled")
    browser.close()
print("Captured seven interface screenshots; verified JSON file and paste import with synthetic data.")
