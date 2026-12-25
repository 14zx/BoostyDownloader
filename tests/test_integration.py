import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from boosty_client import BoostyClient, BoostyError, blog_slug
import library_db as db

def sample(slug, ident, level=""):
    return {"id":ident,"blog":{"blogUrl":slug,"title":slug.title(),"owner":{"avatarUrl":"https://images.boosty.to/image/avatar"}},"subscriptionLevel":{"name":level}}

class BoostyTests(unittest.TestCase):
    def test_paginated_subscriptions(self):
        calls=[]
        def transport(path,params):
            calls.append((path,params))
            offset=params["offset"]
            return {"total":3,"data":[sample("first",1,"Basic"),sample("second",2)] if offset==0 else [sample("third",3)]}
        authors=BoostyClient("fake-token",transport).subscriptions()
        self.assertEqual([x["slug"] for x in authors],["first","second","third"])
        self.assertEqual(calls[1][1]["offset"],2)
        self.assertEqual(calls[0][1]["with_follow"],"true")
        self.assertEqual(authors[0]["level"],"Basic")
    def test_repeated_page_rejected(self):
        c=BoostyClient("fake-token",lambda p,q:{"total":5,"data":[sample("a",1)]})
        with self.assertRaises(BoostyError):
            c.subscriptions()
    def test_profile(self):
        c=BoostyClient(transport=lambda p,q:{"title":"Test","blogUrl":"hello","owner":{"name":"Owner"}})
        self.assertEqual(c.profile("https://boosty.to/Hello/posts/anything")["slug"],"hello")
        for value in ["https://evil.example/hello","../../x","https://boosty.to.evil.test/x"]:
            with self.assertRaises(BoostyError):blog_slug(value)
    def test_posts_access_and_cursor(self):
        calls=[]
        def transport(path,params):
            calls.append(params)
            if "offset" not in params:
                return {"data":[{"id":"12345678-1234-1234-1234-123456789012","title":"Video","hasAccess":True,"data":[{"type":"ok_video","playerUrls":[{"url":"private"}]}]},{"id":"22345678-1234-1234-1234-123456789012","hasAccess":False}],"extra":{"offset":"next","isLast":False}}
            return {"data":[{"id":"32345678-1234-1234-1234-123456789012","title":"Image","hasAccess":True,"data":[{"type":"image"}]}],"extra":{"isLast":True}}
        items=BoostyClient(transport=transport).posts("hello")
        self.assertEqual([i["kind"] for i in items],["Видео","Фото"])
        self.assertEqual(calls[1]["offset"],"next")
        self.assertNotIn("private",str(items))
    def test_persistence_and_separate_demo(self):
        old=(db.DATA,db.DB)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                db.DATA=Path(tmp);db.DB=db.DATA/"library.sqlite3"
                db.init_db();db.init_db()
                self.assertEqual(len(db.state_for("demo")["items"]),8)
                self.assertEqual(len(db.state_for("real")["authors"]),0)
                c=BoostyClient("fake-token",lambda p,q:{"total":1,"data":[sample("a",1)]})
                db.upsert_authors(c.subscriptions());db.upsert_authors(c.subscriptions())
                authors=db.state_for("real")["authors"]
                self.assertEqual(len(authors),1)
                self.assertEqual(authors[0]["slug"],"a")
                post={"post_id":"abc","title":"Title","kind":"Пост","emoji":"x","published":"2025-01-01","category":""}
                db.save_posts(authors[0]["id"],"a",[post]);db.save_posts(authors[0]["id"],"a",[post])
                self.assertEqual(len(db.state_for("real")["items"]),1)
                db.save_posts(authors[0]["id"],"a",[])
                self.assertEqual(len(db.state_for("real")["items"]),0)
                self.assertEqual(len(db.state_for("demo")["authors"]),3)
            finally:db.DATA,db.DB=old

if __name__=="__main__":unittest.main()
