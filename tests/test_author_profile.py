import sys
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import library_db as db
from boosty_client import BoostyClient

AUTHOR={"name":"Test","slug":"test","avatar_url":"","cover_url":"","origin":"manual","level":""}


class AuthorProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=(db.DATA,db.DB)
        db.DATA=Path(self.tmp.name);db.DB=db.DATA/"library.sqlite3"
        db.init_db()
        db.upsert_authors([AUTHOR])
        self.aid=db.state_for("real")["authors"][0]["id"]

    def tearDown(self):
        db.DATA,db.DB=self.old
        self.tmp.cleanup()

    def post(self,tags):
        return {"post_id":"abc","title":"Test","kind":"Видео","emoji":"x","published":"2025-01-02","published_at":1735779600,"excerpt":"Пример текста","category":", ".join(tags),"tags":tags}

    def test_connection_closes_after_commit(self):
        with db.connect() as conn:
            conn.execute("SELECT 1")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_first_observed_tag_is_persistent(self):
        with patch("library_db.time.time",return_value=1000):
            db.save_posts(self.aid,"test",[self.post(["Old"])])
        with patch("library_db.time.time",return_value=2000):
            db.save_posts(self.aid,"test",[self.post(["OLD","New"])])
        st=db.state_for("real")["items"][0]
        self.assertEqual(st["tag_first_seen"],{"old":1000,"new":2000})
        self.assertEqual((st["published_at"],st["excerpt"]),(1735779600,"Пример текста"))
        db.init_db()
        self.assertEqual(db.state_for("real")["items"][0]["tag_first_seen"],{"old":1000,"new":2000})

    def test_old_tags_remain_unknown_after_migration(self):
        db.save_posts(self.aid,"test",[self.post(["Legacy"])])
        with db.connect() as c:c.execute("DROP TABLE author_tag_history")
        db.init_db()
        db.save_posts(self.aid,"test",[self.post(["Legacy","Fresh"])])
        st=db.state_for("real")["items"][0]["tag_first_seen"]
        self.assertEqual(st["legacy"],0)
        self.assertGreater(st["fresh"],0)

    def test_exact_timestamp_text_and_access(self):
        row={"id":"12345678-1234-1234-1234-123456789012","title":"Accessible","hasAccess":True,"publishTime":1735779600000,
             "tags":[{"title":"Test"}],"data":[{"type":"text","content":"<p>Привет</p><p>Мир</p>"},{"type":"ok_video","playerUrls":[{"url":"private-url"}]}]}
        blocked={**row,"id":"22345678-1234-1234-1234-123456789012","hasAccess":False,"title":"Hidden"}
        posts=BoostyClient(transport=lambda p,q:{"data":[row,blocked],"extra":{"isLast":True}}).posts("test")
        self.assertEqual(len(posts),1)
        self.assertEqual(posts[0]["published_at"],1735779600)
        self.assertEqual(posts[0]["published"],"2025-01-02")
        self.assertIn("Привет",posts[0]["excerpt"])
        self.assertNotIn("private-url",str(posts))
        self.assertNotIn("Hidden",str(posts))


if __name__=="__main__":unittest.main()
