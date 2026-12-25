from pathlib import Path
import logging
import os
import sys
import subprocess
import json
from threading import Lock
import webbrowser
from threading import Timer, RLock
from flask import Flask, jsonify, request, render_template, send_file
from boosty_client import BoostyClient, BoostyError, normalize_token
from library_db import ROOT, connect, init_db, upsert_authors, save_posts, state_for, set_parallelism
from download_manager import QueueWorker, enqueue, change_job, bulk_control
from sync_manager import SyncManager
import updater

LOGS=ROOT/"logs"
LOGS.mkdir(exist_ok=True)
logging.basicConfig(filename=LOGS/"app.log",level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",encoding="utf-8")
app=Flask(__name__,template_folder="templates",static_folder="static")
app.json.ensure_ascii=False
app.config["MAX_CONTENT_LENGTH"]=1024*1024
auth_lock=RLock()
auth={"token":"","account":None}

def client():
    with auth_lock:
        return BoostyClient(auth["token"])

worker=QueueWorker(client)
sync_manager=SyncManager()
folder_dialog_lock=Lock()
update_lock=Lock()

@app.before_request
def local_only():
    host=request.host.lower()
    if host not in ("127.0.0.1:8765","localhost:8765"):
        return jsonify(error="Недопустимый адрес локального приложения."),403
    if request.path.startswith("/api/") and request.headers.get("Sec-Fetch-Site")=="cross-site":
        return jsonify(error="Запрос с постороннего сайта заблокирован."),403
    if request.method=="POST":
        origin=request.headers.get("Origin")
        if origin and origin not in ("http://127.0.0.1:8765","http://localhost:8765"):
            return jsonify(error="Запрос с постороннего сайта заблокирован."),403
        if not request.is_json:
            return jsonify(error="Ожидается JSON-запрос."),415

@app.after_request
def no_cache(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"]="no-store"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["Cross-Origin-Resource-Policy"]="same-origin"
    return response

@app.errorhandler(BoostyError)
def boosty_error(e):
    return jsonify(error=str(e)),e.status

def body():
    p=request.get_json(silent=True)
    if not isinstance(p,dict):
        raise BoostyError("Некорректный запрос.",400)
    return p

@app.get("/")
def index():
    return render_template("index.html")

@app.get("/api/state")
def state():
    data=state_for(request.args.get("mode","real"))
    with auth_lock:
        data["account"]=auth["account"]
    data["sync"]=sync_manager.snapshot()
    data["update"]=updater.status(ROOT)
    return jsonify(data)

@app.post("/api/auth/connect")
def login():
    token=normalize_token(body().get("token"))
    account=BoostyClient(token).current()
    with auth_lock:
        auth.update(token=token,account=account)
    sync=sync_manager.start(BoostyClient(token))
    worker.notify()
    return jsonify(account=account,sync=sync)

@app.post("/api/auth/disconnect")
def logout():
    with auth_lock:
        auth.update(token="",account=None)
    sync_manager.cancel()
    bulk_control("pause","real")
    return jsonify(ok=True)

@app.post("/api/authors/add")
def add_author():
    author=client().profile(body().get("url"))
    upsert_authors([author])
    return jsonify(author=author)

@app.post("/api/authors/sync")
def sync_authors():
    if sync_manager.running():
        raise BoostyError("Автоматическая синхронизация уже идёт.",409)
    include_follow=body().get("include_follow",True) is not False
    authors=client().subscriptions(include_follow)
    upsert_authors(authors)
    return jsonify(count=len(authors))

@app.post("/api/authors/<int:author_id>/posts")
def sync_posts(author_id):
    body()
    if sync_manager.running():
        raise BoostyError("Дождитесь фоновой синхронизации или остановите её.",409)
    with connect() as db:
        a=db.execute("SELECT slug FROM authors WHERE id=? AND origin!='demo'",(author_id,)).fetchone()
    if not a:
        raise BoostyError("Автор не найден.",404)
    posts=client().posts(a["slug"])
    return jsonify(count=save_posts(author_id,a["slug"],posts))

@app.post("/api/sync/all")
def sync_all():
    body()
    if sync_manager.running():
        raise BoostyError("Синхронизация уже идёт.",409)
    return jsonify(sync=sync_manager.start(client()))

@app.post("/api/sync/stop")
def sync_stop():
    body()
    sync_manager.cancel()
    return jsonify(sync=sync_manager.snapshot())

@app.post("/api/queue")
def add_queue():
    data=body()
    mode="demo" if data.get("mode")=="demo" else "real"
    if mode=="real" and not client().token:
        raise BoostyError("Сначала подключите аккаунт Boosty.",401)
    result=enqueue(data.get("ids",[]),data.get("tags",[]),data.get("quality","best"),mode)
    worker.notify()
    return jsonify(result)

@app.post("/api/queue/<int:queue_id>/action")
def queue_action(queue_id):
    data=body()
    mode="demo" if data.get("mode")=="demo" else "real"
    change_job(queue_id,data.get("action"),mode)
    worker.notify()
    return jsonify(ok=True)

@app.post("/api/queue/control")
def queue_control():
    data=body()
    bulk_control(data.get("action"),"demo" if data.get("mode")=="demo" else "real")
    worker.notify()
    return jsonify(ok=True)

def save_folder(folder):
    if not isinstance(folder,str) or not folder.strip() or len(folder)>500:
        raise BoostyError("Укажите корректный путь.",400)
    path=Path(folder.strip()).expanduser()
    if not path.is_absolute():
        raise BoostyError("Укажите полный путь к папке.",400)
    try:
        path.mkdir(parents=True,exist_ok=True)
        path=path.resolve()
        if not path.is_dir():
            raise OSError()
    except OSError:
        raise BoostyError("Не удалось создать папку.",400) from None
    with connect() as db:
        db.execute("UPDATE settings SET value=? WHERE key='download_dir'",(str(path),))
    return str(path)

@app.post("/api/settings/pick-folder")
def pick_folder():
    body()
    if sys.platform!="win32":
        raise BoostyError("Системный диалог поддерживается в Windows. Введите путь вручную.",400)
    if not folder_dialog_lock.acquire(blocking=False):
        raise BoostyError("Диалог выбора папки уже открыт.",409)
    try:
        with connect() as db:
            prior=db.execute("SELECT value FROM settings WHERE key='download_dir'").fetchone()[0]
        # A separate Python process owns the native GUI event loop.
        script=ROOT/"app"/"folder_picker.py"
        proc=subprocess.run([sys.executable,str(script),prior],capture_output=True,encoding="utf-8",timeout=300,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if proc.returncode:
            raise BoostyError("Не удалось открыть выбор папки. Введите путь вручную.",400)
        selected=json.loads(proc.stdout)
        return jsonify(folder=save_folder(selected) if selected else None)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        raise BoostyError("Не удалось получить папку. Введите путь вручную.",400) from None
    finally:
        folder_dialog_lock.release()

def local_file(file_id):
    with connect() as db:
        row=db.execute("SELECT path FROM media_files WHERE id=?",(file_id,)).fetchone()
    if not row or not Path(row["path"]).is_file():
        raise BoostyError("Файл не найден на диске.",404)
    return Path(row["path"])

@app.get("/api/media/<int:file_id>")
def play_media(file_id):
    return send_file(local_file(file_id),mimetype="video/mp4",conditional=True)

@app.post("/api/media/<int:file_id>/folder")
def open_media_folder(file_id):
    body()
    path=local_file(file_id)
    if sys.platform!="win32":
        raise BoostyError("Открытие проводника поддерживается только в Windows.",400)
    try:
        os.startfile(str(path.parent))
    except OSError:
        raise BoostyError("Не удалось открыть папку.",400) from None
    return jsonify(ok=True)

@app.post("/api/update/check")
def check_app_update():
    body()
    if not update_lock.acquire(blocking=False):
        raise BoostyError("Проверка обновлений уже идёт.",409)
    try:
        return jsonify(update=updater.check_update(ROOT))
    finally:
        update_lock.release()


@app.post("/api/update/settings")
def update_settings():
    data=body()
    enabled=data.get("enabled")
    pending=data.get("pending")
    if (enabled is not None and type(enabled) is not bool) or (pending is not None and type(pending) is not bool):
        raise BoostyError("Некорректная настройка обновления.",400)
    if not update_lock.acquire(blocking=False):
        raise BoostyError("Проверка обновлений уже идёт.",409)
    try:
        updater.set_settings(ROOT,enabled=enabled,pending=pending)
        return jsonify(update=updater.status(ROOT))
    finally:
        update_lock.release()


@app.post("/api/settings/parallelism")
def change_parallelism():
    value=body().get("value")
    try:
        set_parallelism(value)
    except ValueError as e:
        raise BoostyError(str(e),400) from None
    worker.notify()
    return jsonify(parallelism=value)

@app.post("/api/settings/folder")
def set_folder():
    return jsonify(folder=save_folder(body().get("folder","")))

if __name__=="__main__":
    init_db()
    worker.start()
    logging.info("Boosty Downloader started")
    Timer(1.1,lambda:webbrowser.open("http://127.0.0.1:8765")).start()
    app.run(host="127.0.0.1",port=8765,debug=False,threaded=True)
