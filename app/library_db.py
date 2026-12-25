from pathlib import Path
import sqlite3
import json
import time

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB = DATA / "library.sqlite3"
SEED_AUTHORS = [
    ("Digital Art Studio", "@digitalart", "🎨"),
    ("Tech & Code", "@techcode", "💻"),
    ("Creative World", "@creative", "📷"),
]
SEED_ITEMS = [
    ("Большой урок по цифровой живописи", 1, "Видео", "Обучение", "1.4 ГБ", "🎨", "2026-12-24", 1),
    ("Исходники проекта — декабрь", 1, "Архив", "Файлы", "840 МБ", "📦", "2026-12-22", 0),
    ("Создание интерфейсов с нуля", 2, "Видео", "Обучение", "920 МБ", "💻", "2026-12-20", 0),
    ("Подборка референсов", 3, "Фото", "Фото", "120 МБ", "📷", "2026-12-18", 1),
    ("Новый рабочий процесс", 2, "Пост", "Статьи", "2 МБ", "📝", "2026-12-15", 0),
    ("Музыкальные зарисовки", 3, "Аудио", "Музыка", "86 МБ", "🎧", "2026-12-12", 0),
    ("Материалы для практики", 1, "Архив", "Файлы", "450 МБ", "🗂️", "2026-12-10", 0),
    ("Разбор инструментов", 2, "Пост", "Статьи", "4 МБ", "📝", "2026-12-08", 1),
]


class ManagedConnection(sqlite3.Connection):
    """The default SQLite context manager commits but does not close the handle."""
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    db=sqlite3.connect(DB, timeout=15, factory=ManagedConnection)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS authors (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, handle TEXT DEFAULT '', emoji TEXT DEFAULT '👤'
        );
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, author_id INTEGER REFERENCES authors(id),
            kind TEXT NOT NULL, category TEXT DEFAULT '', size TEXT DEFAULT '', emoji TEXT DEFAULT '📄',
            published TEXT DEFAULT '', downloaded INTEGER DEFAULT 0, source_id TEXT UNIQUE DEFAULT NULL
        );
        CREATE TABLE IF NOT EXISTS queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
            progress INTEGER DEFAULT 0, status TEXT DEFAULT 'В очереди'
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        cols={r[1] for r in db.execute("PRAGMA table_info(authors)")}
        for name, spec in [("slug","TEXT"),("avatar_url","TEXT DEFAULT ''"),("cover_url","TEXT DEFAULT ''"),("origin","TEXT DEFAULT 'demo'"),("level","TEXT DEFAULT ''")]:
            if name not in cols:
                db.execute(f"ALTER TABLE authors ADD COLUMN {name} {spec}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS author_slug ON authors(slug)")
        item_cols={r[1] for r in db.execute("PRAGMA table_info(items)")}
        for name,spec in [("tags_json","TEXT"),("available","INTEGER NOT NULL DEFAULT 1"),("downloaded_at","INTEGER NOT NULL DEFAULT 0"),("published_at","INTEGER NOT NULL DEFAULT 0"),("excerpt","TEXT NOT NULL DEFAULT ''")]:
            if name not in item_cols:
                db.execute(f"ALTER TABLE items ADD COLUMN {name} {spec}")
        queue_cols={r[1] for r in db.execute("PRAGMA table_info(queue)")}
        for name,spec in [("dest_root","TEXT DEFAULT ''"),("dest_tag","TEXT DEFAULT ''"),("quality","TEXT DEFAULT 'best'"),
                          ("bytes_done","INTEGER DEFAULT 0"),("bytes_total","INTEGER DEFAULT 0"),("speed","INTEGER DEFAULT 0"),
                          ("detail","TEXT DEFAULT ''"),("part_no","INTEGER DEFAULT 0"),("parts_total","INTEGER DEFAULT 0")]:
            if name not in queue_cols:
                db.execute(f"ALTER TABLE queue ADD COLUMN {name} {spec}")
        db.execute("""CREATE TABLE IF NOT EXISTS media_files(
            id INTEGER PRIMARY KEY AUTOINCREMENT,item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            part_no INTEGER NOT NULL, quality TEXT NOT NULL, path TEXT NOT NULL, bytes INTEGER NOT NULL,
            UNIQUE(item_id,part_no)
        )""")
        had_tag_history = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='author_tag_history'").fetchone()
        db.execute("""CREATE TABLE IF NOT EXISTS author_tag_history(
            author_id INTEGER NOT NULL REFERENCES authors(id) ON DELETE CASCADE,
            tag_key TEXT NOT NULL, first_seen INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(author_id,tag_key)
        )""")
        db.execute("UPDATE queue SET status='paused',detail='Приложение было закрыто во время загрузки',speed=0 WHERE status='downloading'")
        if not db.execute("SELECT 1 FROM authors WHERE origin='demo'").fetchone():
            for a in SEED_AUTHORS:
                db.execute("INSERT INTO authors(name,handle,emoji,origin) VALUES(?,?,?,'demo')",a)
        if not db.execute("SELECT 1 FROM items i JOIN authors a ON a.id=i.author_id WHERE a.origin='demo'").fetchone():
            demo_ids=[r[0] for r in db.execute("SELECT id FROM authors WHERE origin='demo' ORDER BY id")]
            for title,author,kind,cat,size,emoji,date,done in SEED_ITEMS:
                db.execute("""INSERT INTO items(title,author_id,kind,category,size,emoji,published,downloaded,source_id)
                VALUES(?,?,?,?,?,?,?,?,?)""",(title,demo_ids[author-1],kind,cat,size,emoji,date,done,"demo:"+str(author)+":"+title))
        # Existing tags predate observation tracking: their first local detection is unknown.
        if not had_tag_history:
            for row in db.execute("SELECT author_id,tags_json,category FROM items"):
                for t in normalized_tags(row):
                    db.execute("INSERT OR IGNORE INTO author_tag_history VALUES(?,?,0)",(row["author_id"],t["key"]))
        db.execute("INSERT OR IGNORE INTO settings VALUES('download_dir',?)",(str(ROOT/"downloads"),))
        db.execute("INSERT OR IGNORE INTO settings VALUES('download_parallelism','3')")

def upsert_authors(authors):
    with connect() as db:
        for a in authors:
            db.execute("""INSERT INTO authors(name,handle,emoji,slug,avatar_url,cover_url,origin,level)
              VALUES(?,?,'👤',?,?,?,?,?)
              ON CONFLICT(slug) DO UPDATE SET name=excluded.name,handle=excluded.handle,
                 avatar_url=excluded.avatar_url,cover_url=excluded.cover_url,
                 origin=CASE WHEN authors.origin='subscription' THEN authors.origin ELSE excluded.origin END,
                 level=CASE WHEN excluded.origin='subscription' THEN excluded.level ELSE authors.level END""",
              (a["name"],"@"+a["slug"],a["slug"],a["avatar_url"],a["cover_url"],a["origin"],a["level"]))
    return len(authors)

def tag_titles(item):
    raw=item["tags_json"] if "tags_json" in item.keys() else None
    if raw is not None:
        try:
            values=json.loads(raw)
            if isinstance(values,list):
                return [v for v in values if isinstance(v,str) and v.strip()]
        except ValueError:
            pass
    return [v.strip() for v in (item["category"] or "").split(",") if v.strip()]

def normalized_tags(item):
    tags={}
    for title in tag_titles(item):
        tags.setdefault(title.strip().casefold(),title.strip())
    return [{"key":key,"title":title} for key,title in tags.items()]

def save_posts(author_id, slug, posts):
    with connect() as db:
        for p in posts:
            tags=p.get("tags")
            if tags is None:
                tags=[t.strip() for t in p["category"].split(",") if t.strip()]
            db.execute("""INSERT INTO items(title,author_id,kind,category,size,emoji,published,downloaded,source_id,tags_json,available,published_at,excerpt)
              VALUES(?,?,?,?,'',?,?,0,?,?,1,?,?) ON CONFLICT(source_id) DO UPDATE SET
              title=excluded.title,kind=excluded.kind,category=excluded.category,emoji=excluded.emoji,published=excluded.published,
              tags_json=excluded.tags_json,available=1,published_at=excluded.published_at,excerpt=excluded.excerpt""",
              (p["title"],author_id,p["kind"],p["category"],p["emoji"],p["published"],slug+":"+p["post_id"],json.dumps(tags,ensure_ascii=False),p.get("published_at",0),p.get("excerpt","")))
            for title in tags:
                if isinstance(title,str) and title.strip():
                    db.execute("INSERT OR IGNORE INTO author_tag_history VALUES(?,?,?)",(author_id,title.strip().casefold(),int(time.time())))
        keep={slug+":"+p["post_id"] for p in posts}
        for row in db.execute("SELECT id,source_id,downloaded FROM items WHERE author_id=?",(author_id,)).fetchall():
            if row["source_id"] not in keep:
                db.execute("UPDATE items SET available=0 WHERE id=?",(row["id"],))
                db.execute("UPDATE queue SET status='error',detail='Публикация больше не доступна по итогам синхронизации' WHERE item_id=? AND status IN ('queued','paused')",(row["id"],))
    return len(posts)

def parallelism(conn):
    row=conn.execute("SELECT value FROM settings WHERE key='download_parallelism'").fetchone()
    try:
        return max(1,min(4,int(row[0]))) if row else 3
    except (ValueError,TypeError):
        return 3

def set_parallelism(value):
    if type(value) is not int or not 1<=value<=4:
        raise ValueError("Допустимо от 1 до 4 одновременных загрузок.")
    with connect() as db:
        db.execute("INSERT INTO settings(key,value) VALUES('download_parallelism',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(value),))

def file_present(f):
    try:
        p=Path(f['path'])
        return p.is_file() and p.stat().st_size==f['bytes']
    except (OSError,ValueError):
        return False

def state_for(mode):
    op="=" if mode=="demo" else "!="
    with connect() as db:
        items=db.execute(f"""SELECT i.*, a.name AS author_name, a.emoji AS author_emoji, a.slug, a.origin
                FROM items i JOIN authors a ON a.id=i.author_id WHERE a.origin {op} 'demo' AND (i.available=1 OR i.downloaded=1)
                ORDER BY published DESC,i.id DESC""").fetchall()
        authors=db.execute(f"""SELECT a.*, (SELECT COUNT(*) FROM items i WHERE i.author_id=a.id AND (i.available=1 OR i.downloaded=1)) AS post_count
                FROM authors a WHERE a.origin {op} 'demo' ORDER BY a.name COLLATE NOCASE""").fetchall()
        queue=db.execute(f"""SELECT q.*,i.title,a.name AS author_name FROM queue q JOIN items i ON i.id=q.item_id
                JOIN authors a ON a.id=i.author_id WHERE a.origin {op} 'demo' ORDER BY q.id""").fetchall()
        folder=db.execute("SELECT value FROM settings WHERE key='download_dir'").fetchone()[0]
        slots=parallelism(db)
        file_rows=db.execute("SELECT * FROM media_files ORDER BY part_no").fetchall()
        first_seen={(r["author_id"],r["tag_key"]):r["first_seen"] for r in db.execute("SELECT * FROM author_tag_history")}
    grouped={}
    for f in file_rows:
        exists=file_present(f)
        grouped.setdefault(f["item_id"],[]).append({**dict(f),"exists":exists})
    shaped=[]
    for x in items:
        d=dict(x)
        d["tags"]=normalized_tags(x)
        d["tag_first_seen"]={t["key"]:first_seen.get((x["author_id"],t["key"]),0) for t in d["tags"]}
        d["files"]=grouped.get(x["id"],[])
        if not d["downloaded_at"] and d["files"]:
            # Legacy 0.3 did not record timestamps; estimate from the last local file modification.
            times=[]
            for f in d["files"]:
                if f["exists"]:
                    try: times.append(int(Path(f["path"]).stat().st_mtime))
                    except OSError: pass
            d["downloaded_at"]=max(times,default=0)
        if x["origin"]!="demo" and x["downloaded"] and (not d["files"] or any(not f["exists"] for f in d["files"])):
            d["downloaded"]=0
            d["missing_files"]=True
        shaped.append(d)
    return {"items":shaped,"authors":[dict(x) for x in authors],"queue":[dict(x) for x in queue],
            "download_dir":folder,"parallelism":slots,"demo":mode=="demo"}
