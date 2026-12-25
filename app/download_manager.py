"""Persistent, bounded concurrent, authorized direct-MP4 download queue."""
import os
import re
import hashlib
import threading
import time
import uuid
from pathlib import Path
from urllib import request, error, parse
from boosty_client import BoostyError
import library_db as db

QUALITIES=("ultra_hd","quad_hd","full_hd","high","medium","low","lowest","tiny")
QUALITY_LABELS={"ultra_hd":"2160p","quad_hd":"1440p","full_hd":"1080p","high":"720p","medium":"480p","low":"360p","lowest":"240p","tiny":"144p"}
CDNS=("okcdn.ru","mycdn.me","boosty.to","vkuser.net","vkvideo.ru","userapi.com")
UNTAGGED="Без тега"

class Interrupted(Exception):
    pass

def safe_name(value, maxlen=70):
    original=" ".join(str(value or "").split()).strip()
    out=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",original).strip(" .")
    if not out or out in (".",".."):
        out="Без названия"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)",out,re.I):
        out="_"+out
    if len(out)>maxlen or out!=original:
        suffix="-"+hashlib.sha256(original.casefold().encode()).hexdigest()[:7]
        out=out[:maxlen-len(suffix)].rstrip(" .")+suffix
    return out

def permitted_url(value):
    try:
        u=parse.urlsplit(value)
        h=u.hostname or ""
        return u.scheme=="https" and not u.username and not u.password and u.port in (None,443) and any(h==x or h.endswith("."+x) for x in CDNS)
    except (ValueError,TypeError):
        return False

class MediaRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not permitted_url(newurl):
            raise BoostyError("Переадресация на неподдерживаемый медиа-сервер.")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def best_options(block,quality):
    urls={}
    for x in block.get("playerUrls") or []:
        if isinstance(x,dict) and x.get("type") in QUALITIES and permitted_url(x.get("url")):
            urls.setdefault(x["type"],x["url"])
    allowed=QUALITIES if quality=="best" else QUALITIES[QUALITIES.index(quality):]
    return [(q,urls[q]) for q in allowed if q in urls]

def video_options(post,quality):
    blocks=[]
    seen=set()
    # Full content only. Never request media from inaccessible posts or from a teaser.
    if post.get("hasAccess") is not True:
        raise BoostyError("Нет доступа к публикации.",403)
    for i,block in enumerate(post.get("data") or []):
        if not isinstance(block,dict) or block.get("type") not in ("ok_video","video"):
            continue
        key=str(block.get("vid") or block.get("id") or i)
        if key in seen:
            continue
        seen.add(key)
        options=best_options(block,quality)
        if not options:
            raise BoostyError("Видео не содержит прямого MP4 выбранного качества. Потоковые форматы не поддерживаются.")
        blocks.append(options)
    if not blocks:
        raise BoostyError("В доступной публикации не найдено видео.")
    return blocks

def route_tag(item,keys):
    tags=db.normalized_tags(item)
    for key in keys:
        for t in tags:
            if key==t["key"]:
                return t["title"]
    return tags[0]["title"] if tags else UNTAGGED

def enqueue(ids,keys,quality,mode="real"):
    if not isinstance(ids,list) or len(ids)>5000 or not isinstance(keys,list) or len(keys)>5000 or not all(isinstance(k,str) and len(k)<=500 for k in keys):
        raise BoostyError("Некорректный выбор публикаций.",400)
    if quality not in ("best",*QUALITIES):
        raise BoostyError("Некорректное качество.",400)
    added,skipped=0,0
    with db.connect() as conn:
        root=conn.execute("SELECT value FROM settings WHERE key='download_dir'").fetchone()[0]
        if mode=="real" and not Path(root).is_absolute():
            raise BoostyError("Сначала выберите папку сохранения.",400)
        for id in dict.fromkeys(x for x in ids if type(x) is int):
            row=conn.execute("""SELECT i.*,a.slug,a.origin FROM items i JOIN authors a ON a.id=i.author_id WHERE i.id=?""",(id,)).fetchone()
            if not row or (mode=="demo") != (row["origin"]=="demo") or (mode=="real" and (row["kind"]!="Видео" or not row["available"])):
                skipped+=1
                continue
            existing=conn.execute("SELECT * FROM queue WHERE item_id=?",(id,)).fetchone()
            if mode=="demo":
                if row["downloaded"] or existing:
                    skipped+=1
                    continue
                conn.execute("INSERT INTO queue(item_id) VALUES(?)",(id,))
                added+=1
                continue
            files=conn.execute("SELECT path,bytes FROM media_files WHERE item_id=?",(id,)).fetchall()
            complete=row["downloaded"] and files and all(db.file_present(f) for f in files)
            if complete or (existing and existing["status"] in ("queued","downloading","paused","error")):
                skipped+=1
                continue
            tag=route_tag(row,keys)
            if existing:
                conn.execute("UPDATE queue SET status='queued',progress=0,bytes_done=0,bytes_total=0,speed=0,detail='',dest_root=?,dest_tag=?,quality=?,part_no=0,parts_total=0 WHERE id=?",(root,tag,quality,existing["id"]))
            else:
                conn.execute("INSERT INTO queue(item_id,status,dest_root,dest_tag,quality) VALUES(?,'queued',?,?,?)",(id,root,tag,quality))
            conn.execute("UPDATE items SET downloaded=0 WHERE id=?",(id,))
            added+=1
    return {"added":added,"skipped":skipped}

def change_job(id,action,mode="real"):
    with db.connect() as c:
        q=c.execute("""SELECT q.status,a.origin FROM queue q JOIN items i ON i.id=q.item_id JOIN authors a ON a.id=i.author_id WHERE q.id=?""",(id,)).fetchone()
        if not q or (mode=="demo")!=(q["origin"]=="demo"):
            raise BoostyError("Задача не найдена.",404)
        if action=="remove":
            c.execute("DELETE FROM queue WHERE id=?",(id,))
        elif q["origin"]!="demo":
            if action=="pause" and q["status"] in ("queued","downloading"):
                c.execute("UPDATE queue SET status='paused',speed=0,detail='На паузе' WHERE id=?",(id,))
            elif action=="resume" and q["status"] in ("paused","error"):
                c.execute("UPDATE queue SET status='queued',speed=0,detail='' WHERE id=?",(id,))
            else:
                raise BoostyError("Это действие недоступно для задачи.",400)
        else:
            raise BoostyError("Это действие недоступно в демо.",400)

def bulk_control(action,mode):
    with db.connect() as c:
        clause="item_id IN (SELECT i.id FROM items i JOIN authors a ON i.author_id=a.id WHERE a.origin "+("=" if mode=="demo" else "!=")+" 'demo')"
        if action=="pause":
            c.execute("UPDATE queue SET status='paused',speed=0,detail='На паузе' WHERE status IN ('queued','downloading') AND "+clause)
        elif action=="resume":
            c.execute("UPDATE queue SET status='queued',detail='' WHERE status='paused' AND "+clause)
        elif action=="clear_done":
            c.execute("DELETE FROM queue WHERE status='done' AND "+clause)
        elif action=="clear" and mode=="demo":
            c.execute("DELETE FROM queue WHERE "+clause)
        else:
            raise BoostyError("Некорректное действие.",400)

class QueueWorker:
    def __init__(self,client_factory,opener=None):
        self.client_factory=client_factory
        self.opener=opener
        self.local=threading.local()
        self.condition=threading.Condition()
        self.inflight=set()
        self.threads=[]
        self.stop_event=threading.Event()

    def start(self):
        with self.condition:
            if self.threads:
                return
            for index in range(4):
                t=threading.Thread(target=self.loop,daemon=True,name=f"Boosty-download-{index+1}")
                self.threads.append(t)
                t.start()

    def notify(self):
        with self.condition:
            self.condition.notify_all()

    def wait(self):
        with self.condition:
            self.condition.wait(timeout=1.0)

    def media_opener(self):
        if self.opener is not None:
            return self.opener
        if not hasattr(self.local,"opener"):
            self.local.opener=request.build_opener(MediaRedirect())
        return self.local.opener

    def claim(self):
        # The in-memory lease remains held until the old worker has completely
        # unwound, even if a paused job is immediately resumed or removed.
        with self.condition:
            with db.connect() as c:
                c.execute("BEGIN IMMEDIATE")
                if len(self.inflight)>=db.parallelism(c):
                    return None
                rows=c.execute("""SELECT q.*,i.title,i.author_id,i.source_id,i.available,a.slug
                    FROM queue q JOIN items i ON i.id=q.item_id JOIN authors a ON a.id=i.author_id
                    WHERE q.status='queued' AND a.origin!='demo' ORDER BY q.id""").fetchall()
                row=next((r for r in rows if r["id"] not in self.inflight),None)
                if row:
                    c.execute("UPDATE queue SET status='downloading',detail='Проверяю доступ',speed=0,progress=0,bytes_done=0,bytes_total=0 WHERE id=?",(row["id"],))
            if row:
                self.inflight.add(row["id"])
            return dict(row) if row else None

    def release(self,id):
        with self.condition:
            self.inflight.discard(id)
            self.condition.notify_all()

    def live(self,id):
        with db.connect() as c:
            r=c.execute("SELECT status FROM queue WHERE id=?",(id,)).fetchone()
            return r is not None and r["status"]=="downloading"

    def update(self,id,**values):
        # Keys are supplied only by internal calls.
        with db.connect() as c:
            c.execute("UPDATE queue SET "+",".join(k+"=?" for k in values)+" WHERE id=? AND status='downloading'",(*values.values(),id))

    def loop(self):
        while not self.stop_event.is_set():
            try:
                client=self.client_factory()
                if not client.token:
                    self.wait()
                    continue
                q=self.claim()
                if not q:
                    self.wait()
                    continue
                self.run_job(q,client)
            except Exception:
                # A temporary SQLite or API failure must not stop other workers.
                self.wait()

    def check_live(self,id):
        if self.stop_event.is_set() or not self.live(id):
            raise Interrupted()

    def run_job(self,q,client):
        id=q["id"]
        try:
            self.check_live(id)
            if not q["available"]:
                raise BoostyError("Публикация больше не доступна. Обновите каталог.",403)
            post=client.accessible_post(q["slug"],q["source_id"].split(":")[-1])
            videos=video_options(post,q["quality"])
            total_parts=len(videos)
            folder=Path(q["dest_root"])/safe_name(q["slug"],40)/safe_name(q["dest_tag"] or UNTAGGED,65)
            folder.mkdir(parents=True,exist_ok=True)
            self.update(id,parts_total=total_parts)
            for part,options in enumerate(videos,1):
                self.check_live(id)
                with db.connect() as c:
                    old=c.execute("SELECT * FROM media_files WHERE item_id=? AND part_no=?",(q["item_id"],part)).fetchone()
                if old and db.file_present(old):
                    self.update(id,part_no=part,progress=int(part*100/total_parts),detail="Уже сохранённая часть")
                    continue
                self.update(id,part_no=part,detail=f"Видео {part} из {total_parts}",bytes_done=0,bytes_total=0,speed=0)
                quality,url=options[0]
                post_id=q["source_id"].split(":")[-1]
                stem=safe_name(q["title"],78)+f" [{post_id[:12]}]-{part}-{QUALITY_LABELS[quality]}"
                target=folder/(stem+".mp4")
                # Preserve existing untracked user files; never overwrite them.
                n=2
                while target.exists():
                    target=folder/(stem+f" ({n}).mp4");n+=1
                temp=folder/(target.name+"."+uuid.uuid4().hex[:8]+".part")
                try:
                    size=self.transfer(url,temp,q,part,total_parts)
                    self.check_live(id)
                    with db.connect() as c:
                        c.execute("BEGIN IMMEDIATE")
                        check=c.execute("SELECT status FROM queue WHERE id=?",(id,)).fetchone()
                        if not check or check["status"]!="downloading":
                            raise Interrupted()
                        # Exclusive reservation prevents replacement of a pre-existing path.
                        with target.open("xb"):
                            pass
                        try:
                            os.replace(temp,target)
                        except BaseException:
                            target.unlink(missing_ok=True)
                            raise
                        c.execute("""INSERT INTO media_files(item_id,part_no,quality,path,bytes) VALUES(?,?,?,?,?)
                           ON CONFLICT(item_id,part_no) DO UPDATE SET quality=excluded.quality,path=excluded.path,bytes=excluded.bytes""",
                           (q["item_id"],part,quality,str(target.resolve()),size))
                        c.execute("UPDATE queue SET progress=?,speed=0,bytes_done=?,bytes_total=? WHERE id=?",(int(part*100/total_parts),size,size,id))
                finally:
                    temp.unlink(missing_ok=True)
            self.check_live(id)
            with db.connect() as c:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("UPDATE queue SET status='done',progress=100,speed=0,detail='Готово' WHERE id=? AND status='downloading'",(id,)).rowcount:
                    c.execute("UPDATE items SET downloaded=1,downloaded_at=? WHERE id=?",(int(time.time()),q["item_id"]))
        except Interrupted:
            return
        except BoostyError as e:
            if e.status in (401,429):
                with self.condition:
                    with db.connect() as c:
                        c.execute("UPDATE queue SET status='error',speed=0,detail=? WHERE id=? AND status='downloading'",(str(e),id))
                        c.execute("""UPDATE queue SET status='paused',speed=0,detail=? WHERE status IN ('queued','downloading')
                          AND item_id IN (SELECT i.id FROM items i JOIN authors a ON i.author_id=a.id WHERE a.origin!='demo')""",
                          ("Лимит запросов Boosty. Возобновите очередь позже." if e.status==429 else "Токен истёк. Подключите аккаунт и возобновите.",))
            else:
                self.update(id,status="error",speed=0,detail=str(e))
        except OSError:
            self.update(id,status="error",speed=0,detail="Ошибка сети или записи файла. Проверьте подключение и свободное место.")
        except Exception:
            self.update(id,status="error",speed=0,detail="Не удалось обработать видео. Повторите загрузку или обновите каталог.")
        finally:
            self.release(id)

    def transfer(self,url,temp,q,part,parts):
        if not permitted_url(url):
            raise BoostyError("Ссылка не относится к поддерживаемому медиа-серверу.")
        # Deliberately separate from authenticated API requests: no Cookie or Authorization.
        req=request.Request(url,headers={"User-Agent":"BoostyDownloader/0.4","Referer":"https://boosty.to/","Accept":"video/mp4,application/octet-stream"})
        try:
            with self.media_opener().open(req,timeout=25) as r:
                if not permitted_url(r.geturl()):
                    raise BoostyError("Неподдерживаемый медиа-сервер.")
                if r.status!=200:
                    raise BoostyError(f"Медиа-сервер вернул HTTP {r.status}.")
                mime=r.headers.get("Content-Type","").split(";")[0].lower().strip()
                if mime and mime not in ("application/octet-stream","binary/octet-stream","video/mp4","application/mp4"):
                    raise BoostyError("Медиа-сервер не вернул MP4.")
                total=int(r.headers.get("Content-Length","0") or 0)
                done=0
                last=time.monotonic()
                last_done=0
                with temp.open("xb") as f:
                    chunk=r.read(1024*512)
                    if len(chunk)<12 or b"ftyp" not in chunk[:256]:
                        raise BoostyError("Ответ не распознан как MP4. Файл не сохранён.")
                    while chunk:
                        self.check_live(q["id"])
                        f.write(chunk);done+=len(chunk)
                        now=time.monotonic()
                        if now-last>=0.65:
                            fraction=min(done/total,1) if total>0 else 0
                            self.update(q["id"],bytes_done=done,bytes_total=total,
                                        progress=min(99,int(100*((part-1)+fraction)/parts)),
                                        speed=int((done-last_done)/max(now-last,0.1)))
                            last=now
                            last_done=done
                        chunk=r.read(1024*512)
                if total and done!=total:
                    raise BoostyError("Получен неполный файл. Повторите загрузку.")
                return done
        except error.HTTPError as e:
            raise BoostyError(f"Медиа-сервер вернул HTTP {e.code}. Повторите загрузку для новой ссылки.",429 if e.code==429 else 502) from None
        except (error.URLError,TimeoutError):
            raise BoostyError("Связь с медиа-сервером прервана. Повторите загрузку.") from None
