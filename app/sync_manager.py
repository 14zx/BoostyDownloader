"""One background subscription/catalog synchronization job, cancellable at request boundaries."""
import threading
import time
from boosty_client import BoostyError
import library_db as db
from download_manager import bulk_control

class Cancelled(Exception):
    pass

class SyncManager:
    def __init__(self):
        self.lock=threading.RLock()
        self.generation=0
        self.pending=None
        self.thread=None
        self.status={"status":"idle","total":0,"completed":0,"authors":0,"posts":0,"current":"","errors":0,"message":""}

    def snapshot(self):
        with self.lock:
            return dict(self.status)

    def running(self):
        return self.snapshot()["status"] in ("queued","running")

    def start(self,client):
        if not client.token:
            raise BoostyError("Сначала подключите аккаунт Boosty.",401)
        with self.lock:
            self.generation+=1
            g=self.generation
            self.pending=(g,client)
            self.status={"status":"queued","total":0,"completed":0,"authors":0,"posts":0,"current":"","errors":0,"message":"Начинаю импорт подписок"}
            if not self.thread:
                self.thread=threading.Thread(target=self.loop,daemon=True,name="Boosty-catalog-sync")
                self.thread.start()
        return self.snapshot()

    def cancel(self):
        with self.lock:
            self.generation+=1
            self.pending=None
            if self.status["status"] in ("queued","running"):
                self.status.update(status="cancelled",message="Синхронизация остановлена. Загруженные данные сохранены.",current="")

    def check(self,g):
        with self.lock:
            if g!=self.generation:
                raise Cancelled()

    def update(self,g,**values):
        with self.lock:
            self.check(g)
            self.status.update(values)

    def loop(self):
        while True:
            with self.lock:
                if self.pending is None:
                    self.thread=None
                    return
                g,client=self.pending
                self.pending=None
            try:
                self.do_sync(g,client)
            except Cancelled:
                pass
            except BoostyError as e:
                try:
                    with self.lock:
                        self.check(g)
                        if e.status in (401,429):
                            bulk_control("pause","real")
                        self.update(g,status="error",current="",message=str(e))
                except Cancelled: pass
            except Exception:
                try: self.update(g,status="error",current="",message="Не удалось обновить каталог. Повторите синхронизацию.")
                except Cancelled: pass

    def do_sync(self,g,client):
        self.update(g,status="running",message="Получаю список подписок")
        check=lambda:self.check(g)
        subscriptions=client.subscriptions(True,check=check)
        # Coordinate cancellation with DB writes; do not save an outdated account's late response.
        with self.lock:
            self.check(g)
            db.upsert_authors(subscriptions)
        slugs={a["slug"] for a in subscriptions}
        with db.connect() as conn:
            authors=[dict(a) for a in conn.execute("SELECT id,slug,name,origin FROM authors WHERE origin!='demo' ORDER BY name COLLATE NOCASE") if a["slug"] in slugs or a["origin"]=="manual"]
        self.update(g,authors=len(subscriptions),total=len(authors),message="Загружаю каталоги авторов")
        completed=posts_count=errors=0
        for a in authors:
            self.check(g)
            self.update(g,current=a["name"],message="Получаю доступные публикации")
            try:
                posts=client.posts(a["slug"],check=check)
                with self.lock:
                    self.check(g)
                    posts_count+=db.save_posts(a["id"],a["slug"],posts)
            except BoostyError as e:
                if e.status in (401,429):
                    raise
                errors+=1
                self.update(g,message=f"Не удалось обновить {a['name']}: {e}")
            completed+=1
            self.update(g,completed=completed,posts=posts_count,errors=errors)
            # Modest pacing across creators, never burst parallel API requests.
            time.sleep(0.35)
        self.update(g,status="done",current="",message=f"Готово: {len(subscriptions)} подписок, {posts_count} публикаций"+(f", ошибок авторов: {errors}" if errors else ""))
