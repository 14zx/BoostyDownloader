import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import library_db as db
from boosty_client import BoostyClient, BoostyError
from download_manager import QueueWorker, enqueue, change_job, bulk_control
from sync_manager import SyncManager
from test_downloads import Response, MP4, URL, media_post

def wait_until(fn,timeout=8):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if fn():return True
        time.sleep(0.03)
    return False

class ParallelAndSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=(db.DATA,db.DB)
        db.DATA=Path(self.tmp.name);db.DB=db.DATA/"library.sqlite3"
        db.init_db()
        db.upsert_authors([{"name":"Manual","slug":"manual","avatar_url":"","cover_url":"","origin":"manual","level":""}])
        self.author=db.state_for("real")["authors"][0]["id"]
        self.posts=[f"{i:08d}-1234-1234-1234-123456789012" for i in range(1,7)]
        db.save_posts(self.author,"manual",[
            {"post_id":p,"title":f"Episode {i}","kind":"Видео","emoji":"🎬","category":"Series","tags":["Series"],"published":"2026-01-01"} for i,p in enumerate(self.posts)])
        with db.connect() as c:c.execute("UPDATE settings SET value=? WHERE key='download_dir'",(str(db.DATA/"saved"),))
        self.ids=[x["id"] for x in db.state_for("real")["items"]]
    def tearDown(self):
        db.DATA,db.DB=self.old
        self.tmp.cleanup()
    def client(self):return BoostyClient("fake-credential",lambda p,q:media_post(p.split("/")[-1]))
    def test_limit_live_changes_and_lease(self):
        enqueue(self.ids,[],"best")
        db.set_parallelism(2)
        w=QueueWorker(self.client)
        a,b=w.claim(),w.claim()
        self.assertNotEqual(a["id"],b["id"]);self.assertIsNone(w.claim())
        db.set_parallelism(1)
        change_job(a["id"],"pause");change_job(a["id"],"resume")
        w.release(b["id"])
        self.assertIsNone(w.claim()) # active old lease still occupies the one slot
        w.release(a["id"])
        again=w.claim()
        self.assertEqual(again["id"],a["id"])
        self.assertEqual(db.state_for("real")["parallelism"],1)
        for v in (0,5,True,"3"):
            with self.assertRaises(ValueError):db.set_parallelism(v)

    def test_real_thread_pool_synthetic_downloads(self):
        db.set_parallelism(3)
        enqueue(self.ids,[],"best")
        lock=threading.Lock()
        opened=peak=0
        class SlowResponse(Response):
            def __enter__(self):
                nonlocal opened,peak
                with lock:opened+=1;peak=max(peak,opened)
                return self
            def __exit__(self,*args):
                nonlocal opened
                with lock:opened-=1
                return super().__exit__(*args)
            def read(self,n=-1):
                time.sleep(.16)
                return super().read(n)
        class SlowOpener:
            def open(self,req,timeout):return SlowResponse()
        w=QueueWorker(self.client,SlowOpener());w.start()
        try:
            self.assertTrue(wait_until(lambda:all(q["status"]=="done" for q in db.state_for("real")["queue"])))
            self.assertEqual(peak,3)
            st=db.state_for("real")
            self.assertEqual(sum(x["downloaded"] for x in st["items"]),6)
            self.assertTrue(all(x["downloaded_at"]>0 for x in st["items"]))
            self.assertEqual(len(list((db.DATA/"saved").rglob("*.mp4"))),6)
        finally:
            w.stop_event.set();w.notify()
            for t in w.threads:t.join(timeout=3)

    def test_rate_limit_pauses_queue(self):
        enqueue(self.ids,[],"best")
        c=BoostyClient("fake-token",lambda p,q: (_ for _ in ()).throw(BoostyError("Rate limit",429)))
        w=QueueWorker(lambda:c);r=w.claim();w.run_job(r,c)
        statuses=[q["status"] for q in db.state_for("real")["queue"]]
        self.assertEqual(statuses.count("error"),1);self.assertEqual(statuses.count("paused"),5)
        self.assertIsNone(w.claim())

    def test_auto_sync_imports_subscriptions_and_catalogs(self):
        calls=[]
        def transport(p,q):
            calls.append(p)
            if p=="user/subscriptions":
                return {"total":1,"data":[{"id":1,"blog":{"blogUrl":"sub","title":"Sub"},"subscriptionLevel":{"name":"Level"}}]}
            author=p.split("/")[1]
            return {"data":[{"id":"12345678-4321-1234-1234-123456789012","title":"Auto post "+author,"hasAccess":True,"tags":[{"title":"Test"}],"data":[{"type":"ok_video"}]}],"extra":{"isLast":True}}
        manager=SyncManager();manager.start(BoostyClient("fake-token",transport))
        self.assertTrue(wait_until(lambda:manager.snapshot()["status"]=="done"))
        st=manager.snapshot()
        self.assertEqual((st["authors"],st["total"],st["completed"],st["posts"]),(1,2,2,2))
        self.assertEqual(calls,["user/subscriptions","blog/manual/post/","blog/sub/post/"])
        self.assertEqual(len(db.state_for("real")["items"]),2)

    def test_auto_sync_can_cancel_late_response(self):
        fetched=threading.Event();release=threading.Event()
        def transport(p,q):
            fetched.set()
            release.wait(3)
            return {"total":1,"data":[{"id":1,"blog":{"blogUrl":"late","title":"Late"}}]}
        m=SyncManager()
        m.start(BoostyClient("fake-token",transport))
        self.assertTrue(fetched.wait(2));m.cancel();release.set()
        self.assertTrue(wait_until(lambda:m.thread is None))
        self.assertEqual(m.snapshot()["status"],"cancelled")
        self.assertNotIn("late",[a["slug"] for a in db.state_for("real")["authors"]])

if __name__=="__main__":unittest.main()
