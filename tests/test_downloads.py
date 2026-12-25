import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import library_db as db
from boosty_client import BoostyClient, BoostyError
from download_manager import QueueWorker, enqueue, change_job, bulk_control, safe_name, video_options, permitted_url

# Synthetic, non-playable container bytes; no external media or credentials.
MP4=b'\x00\x00\x00\x18ftypisom'+b'\x00'*32+b'test-data'*8000
POST1="12345678-1234-1234-1234-123456789012"
POST2="22345678-1234-1234-1234-123456789012"
URL="https://vd123.okcdn.ru/example"

class Response(io.BytesIO):
    status=200
    def __init__(self,data=MP4,declared=None,mime="video/mp4"):
        super().__init__(data)
        self.headers={"Content-Type":mime,"Content-Length":str(len(data) if declared is None else declared)}
    def geturl(self):
        return URL

class Opener:
    def __init__(self,data=MP4,declared=None):
        self.data=data;self.declared=declared;self.calls=[]
    def open(self,req,timeout):
        self.calls.append(req)
        return Response(self.data,self.declared)

def media_post(post_id,access=True,parts=1):
    return {"id":post_id,"hasAccess":access,"data":[{"type":"ok_video","id":str(i),"playerUrls":[{"type":"full_hd","url":URL},{"type":"high","url":URL+"?quality=720"}]} for i in range(parts)]}

class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=(db.DATA,db.DB)
        db.DATA=Path(self.tmp.name);db.DB=db.DATA/"library.sqlite3"
        self.dest=db.DATA/"saved"
        db.init_db()
        db.upsert_authors([{"name":"Author","slug":"author","avatar_url":"","cover_url":"","origin":"manual","level":""}])
        self.author=db.state_for("real")["authors"][0]["id"]
        db.save_posts(self.author,"author",[
            {"post_id":POST1,"title":"[1] Episode: test","kind":"Видео","emoji":"🎬","category":"Series, Other","tags":["Series","Other"],"published":"2026-01-01"},
            {"post_id":POST2,"title":"[2] Episode","kind":"Видео","emoji":"🎬","category":"Other","tags":["Other"],"published":"2026-01-02"},
        ])
        with db.connect() as c:
            c.execute("UPDATE settings SET value=? WHERE key='download_dir'",(str(self.dest),))
        self.ids={x["source_id"].split(":")[-1]:x["id"] for x in db.state_for("real")["items"]}

    def tearDown(self):
        db.DATA,db.DB=self.old
        self.tmp.cleanup()

    def queue(self,post_id=POST1,tags=None,quality="best"):
        return enqueue([self.ids[post_id]],tags or ["other","series"],quality)
    def client(self,post):
        return BoostyClient("fake-credential",lambda p,q:post)
    def run_job(self,post,opener=None):
        c=self.client(post);w=QueueWorker(lambda:c,opener or Opener())
        job=w.claim()
        self.assertIsNotNone(job)
        w.run_job(job,c)
        return job,w

    def test_multi_tag_priority_and_dedup(self):
        self.assertEqual(self.queue()["added"],1)
        self.assertEqual(self.queue()["skipped"],1)
        self.assertEqual(self.queue(POST2)["added"],1)
        state=db.state_for("real")
        self.assertEqual([x["dest_tag"] for x in state["queue"]],["Other","Other"])
        self.assertEqual(state["items"][1]["tags"],[{"key":"series","title":"Series"},{"key":"other","title":"Other"}])

    def test_success_multiple_parts_and_skip(self):
        self.queue()
        op=Opener();job,w=self.run_job(media_post(POST1,parts=2),op)
        state=db.state_for("real")
        item=next(x for x in state["items"] if x["id"]==self.ids[POST1])
        self.assertEqual(state["queue"][0]["status"],"done")
        self.assertEqual(state["queue"][0]["progress"],100)
        self.assertTrue(item["downloaded"])
        self.assertEqual(len(item["files"]),2)
        for f in item["files"]:
            p=Path(f["path"])
            self.assertEqual(p.parent.resolve(),(self.dest/"author"/"Other").resolve())
            self.assertEqual(p.read_bytes(),MP4)
            self.assertNotIn(":",p.name)
        self.assertTrue(all(not r.has_header("Authorization") and not r.has_header("Cookie") for r in op.calls))
        self.assertEqual(self.queue()["skipped"],1)
        self.assertFalse(list(self.dest.rglob("*.part")))

    def test_access_denied_no_media_request(self):
        self.queue();op=Opener()
        self.run_job(media_post(POST1,access=False),op)
        self.assertEqual(db.state_for("real")["queue"][0]["status"],"error")
        self.assertFalse(op.calls)
        self.assertFalse(list(self.dest.rglob("*.mp4")))

    def test_short_file_retry(self):
        self.queue()
        job,w=self.run_job(media_post(POST1),Opener(declared=len(MP4)+10))
        self.assertEqual(db.state_for("real")["queue"][0]["status"],"error")
        self.assertFalse(list(self.dest.rglob("*.mp4")))
        self.assertFalse(list(self.dest.rglob("*.part")))
        change_job(job["id"],"resume")
        self.run_job(media_post(POST1))
        self.assertEqual(db.state_for("real")["queue"][0]["status"],"done")

    def test_pause_resume_and_restart(self):
        self.queue()
        c=self.client(media_post(POST1));w=QueueWorker(lambda:c,Opener())
        q=w.claim();change_job(q["id"],"pause")
        w.run_job(q,c)
        self.assertEqual(db.state_for("real")["queue"][0]["status"],"paused")
        self.assertFalse(list(self.dest.rglob("*.mp4")))
        bulk_control("resume","real")
        self.assertIsNotNone(w.claim())
        db.init_db()
        self.assertEqual(db.state_for("real")["queue"][0]["status"],"paused")

    def test_folder_frozen_and_new_downloads_use_new_folder(self):
        self.queue()
        second=self.dest/"new"
        with db.connect() as c:
            c.execute("UPDATE settings SET value=? WHERE key='download_dir'",(str(second),))
        self.queue(POST2)
        q=db.state_for("real")["queue"]
        self.assertEqual(q[0]["dest_root"],str(self.dest));self.assertEqual(q[1]["dest_root"],str(second))

    def test_missing_file_detected(self):
        self.queue();self.run_job(media_post(POST1))
        item=next(x for x in db.state_for("real")["items"] if x["id"]==self.ids[POST1])
        Path(item["files"][0]["path"]).unlink()
        item=next(x for x in db.state_for("real")["items"] if x["id"]==self.ids[POST1])
        self.assertFalse(item["downloaded"])
        self.assertEqual(self.queue()["added"],1)

    def test_safe_paths_and_quality(self):
        self.assertNotIn("/",safe_name("../danger/CON"))
        self.assertNotEqual(safe_name("CON"),"CON")
        self.assertFalse(permitted_url("https://127.0.0.1/x"))
        self.assertFalse(permitted_url("https://okcdn.ru.evil.invalid/x"))
        self.assertEqual(video_options(media_post(POST1),"high")[0][0][0],"high")
        with self.assertRaises(BoostyError):
            video_options({"hasAccess":True,"data":[{"type":"ok_video","playerUrls":[{"type":"hls","url":URL}]}]},"best")

    def test_legacy_schema_migration(self):
        old_db=db.DB
        db.DB=db.DATA/"v02.sqlite3"
        try:
            with sqlite3.connect(db.DB,factory=db.ManagedConnection) as c:
                c.executescript("""
                CREATE TABLE authors(id INTEGER PRIMARY KEY,name TEXT,handle TEXT,emoji TEXT,slug TEXT,avatar_url TEXT,cover_url TEXT,origin TEXT,level TEXT);
                CREATE UNIQUE INDEX author_slug ON authors(slug);
                CREATE TABLE items(id INTEGER PRIMARY KEY,title TEXT,author_id INTEGER REFERENCES authors(id),kind TEXT,category TEXT,size TEXT,emoji TEXT,published TEXT,downloaded INTEGER,source_id TEXT UNIQUE);
                CREATE TABLE queue(id INTEGER PRIMARY KEY,item_id INTEGER UNIQUE REFERENCES items(id) ON DELETE CASCADE,progress INTEGER DEFAULT 0,status TEXT DEFAULT 'В очереди');
                CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                INSERT INTO authors VALUES(1,'Existing author','@author','X','author','','','manual','');
                INSERT INTO items VALUES(1,'Existing video',1,'Видео','Мир хорроров','','X','2026-01-01',0,'author:123');
                INSERT INTO settings VALUES('download_dir','existing-folder');
                """)
            db.init_db()
            state=db.state_for("real")
            self.assertEqual(len(state["items"]),1)
            self.assertEqual(state["items"][0]["tags"][0]["title"],"Мир хорроров")
            self.assertEqual(state["download_dir"],"existing-folder")
        finally:db.DB=old_db

    def test_old_tags_remain_usable(self):
        with db.connect() as c:
            c.execute("UPDATE items SET tags_json=NULL WHERE id=?",(self.ids[POST1],))
        self.assertEqual(self.queue(tags=["series"])["added"],1)
        self.assertEqual(db.state_for("real")["queue"][0]["dest_tag"],"Series")

if __name__=="__main__":
    unittest.main()
