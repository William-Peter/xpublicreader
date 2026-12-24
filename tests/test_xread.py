"""Offline tests: no accounts or network."""
import sys, unittest, pathlib, os
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts"))
import xread
T=xread.normalize("https://x.com/example/status/1234567890123456789")
class TestReader(unittest.TestCase):
    def test_selftest(self):xread.selftest()
    def test_secret_url(self):
        for url in ("https://x.com/example/status/1234567890123456789?token=", "https://x.com/example/status/1234567890123456789?signature=abc"):
            with self.assertRaises(ValueError):xread.normalize(url)
    def test_exa_free_guard(self):
        with patch.dict(os.environ,{"EXA_API_KEY":"synthetic-test-value"}):
            with patch.object(xread,"request_json") as req:
                self.assertEqual(xread.exa(T,False,None)["code"],"FREE_PLAN_NOT_CONFIRMED")
                req.assert_not_called()
    def test_exa_compact_unverified(self):
        with patch.dict(os.environ,{"EXA_API_KEY":"synthetic-test-value"}):
            with patch.object(xread,"request_json",return_value={"results":[{"url":T["url"],"title":"Test","highlights":["one"]}]}):
                v=xread.exa(T,True,None);self.assertTrue(v["ok"]);self.assertFalse(v["complete"])
                self.assertTrue(v["candidates"][0]["exact_x_id_match"])
    def test_agentlens_canonical_url(self):
        with patch.dict(os.environ,{"AGENT_LENS_API_KEY":"synthetic-test-value"}):
            with patch.object(xread,"request_json",return_value={"success":True,"data":{"text":"test","media":[]}}) as req:
                v=xread.agentlens(T,T["url"]+"?a=tracking",True,None);self.assertFalse(v["complete"])
                self.assertEqual(req.call_args.args[1],{"url":T["url"]})
    def fx_response(self):
        return {"code":200,"tweet":{"id":T["id"],"url":T["url"],"text":"public body","author":{"screen_name":"example"},
            "media":{"photos":[{"type":"photo","url":"https://pbs.twimg.com/media/SAMPLE.jpg"}],
            "videos":[{"type":"video","url":"https://video.twimg.com/test.mp4?tag=29"}]}}}
    def test_fx_public_compact(self):
        with patch.object(xread,"request_json",return_value=self.fx_response()) as req:
            r=xread.fxtwitter(T,None);self.assertTrue(r["ok"]);self.assertFalse(r["complete"])
            self.assertEqual(r["reported_media_count"],2);self.assertEqual(r["safe_media_count"],2)
            self.assertEqual(req.call_args.args[0],xread.FXTWITTER+"/example/status/"+T["id"])
            self.assertNotIn("key",req.call_args.kwargs)
    def test_fx_identity(self):
        for field,bad in (("id","1234"),("author",{"screen_name":"wrong"}),("url","https://x.com/other/status/1234567890123456789")):
            v=self.fx_response();v["tweet"][field]=bad
            with patch.object(xread,"request_json",return_value=v):
                r=xread.fxtwitter(T,None);self.assertEqual(r["code"],"FX_IDENTITY_MISMATCH")
    def test_fx_no_retry(self):
        with patch.object(xread,"request_json",return_value={"ok":False,"code":"HTTP_403","stop":True}) as req:
            self.assertEqual(xread.fxtwitter(T,None)["code"],"HTTP_403");req.assert_called_once()
    def test_fx_bad_media(self):
        v=self.fx_response();v["tweet"]["media"]["photos"][0]["url"]="https://pbs.twimg.com/media/SAMPLE.jpg?token=private"
        v["tweet"]["article"]={"title":"article"}
        with patch.object(xread,"request_json",return_value=v):
            r=xread.fxtwitter(T,None);self.assertEqual(r["safe_media_count"],1);self.assertEqual(r["reported_media_count"],2)
            self.assertTrue(r["article_requires_separate_read"]);self.assertFalse(r["complete"])
    def test_auth_destination(self):
        with self.assertRaises(ValueError):xread.request_json("https://example.org",key="synthetic-test-value")
    def keen_response(self):
        md=("## Conversation\n\n[example](https://x.com/example)[@example](https://x.com/example)\n\n"
            "Show translation\n\npublic body [docs](https://t.co/abc \"https://example.org/docs\")\n\n"
            "![Image 2: Image](https://pbs.twimg.com/media/SAMPLE?format=jpg&name=large)\n\n"
            "[View media](https://x.com/example/status/1234567890123456789/photo/1)\n\n"
            "[2:48 AM](https://x.com/example/status/1234567890123456789)\n\n## Log in\nignored reply")
        return {"results":[{"status":"ok","url":T["url"],"title":"example (@example) on X",
                 "content":md,"truncated":False,"images":[{"url":"https://pbs.twimg.com/profile_images/OTHER.jpg"}]}]}
    def test_keenable_fetch_keyless_compact(self):
        with patch.dict(os.environ,{"KEENABLE_API_KEY":"not-used"}):
            with patch.object(xread,"request_json",return_value=self.keen_response()) as req:
                v=xread.keenable_fetch(T,None)
                self.assertTrue(v["ok"]);self.assertFalse(v["complete"])
                self.assertEqual(v["text"],"public body docs")
                self.assertEqual(v["links"],["https://example.org/docs"])
                self.assertEqual(v["safe_media_count"],1)
                self.assertNotIn("ignored reply",v["text"])
                self.assertEqual(req.call_args.args[0],xread.KEENABLE_FETCH)
                self.assertNotIn("key",req.call_args.kwargs)
    def test_keenable_inline_conversation(self):
        r=self.keen_response();v=r["results"][0]
        prefix,content=v["content"].split("## Conversation",1)
        main,rest=content.split("## Log in",1)
        v["content"]=prefix+"## Conversation\n\n* "+ " ".join(main.split())+"\n* [@other](https://x.com/other) unrelated reply\n## Log in"+rest
        with patch.object(xread,"request_json",return_value=r):
            x=xread.keenable_fetch(T,None);self.assertTrue(x["ok"]);self.assertEqual(x["text"],"public body docs")
            self.assertEqual(x["safe_media_count"],1)
    def test_keenable_mismatch_and_login(self):
        for field,bad in (("url","https://x.com/example/status/1234567890123456780"),("title","wrong (@wrong) on X"),("content","## Log in")):
            d=self.keen_response();d["results"][0][field]=bad
            with patch.object(xread,"request_json",return_value=d):
                self.assertFalse(xread.keenable_fetch(T,None)["ok"])
    def test_keenable_deny_single_try(self):
        with patch.object(xread,"request_json",return_value={"ok":False,"code":"HTTP_429","stop":True}) as req:
            self.assertEqual(xread.keenable_fetch(T,None)["code"],"HTTP_429")
            req.assert_called_once()
    def test_keenable_search_exact_candidates(self):
        with patch.object(xread,"request_json",return_value={"results":[{"url":T["url"],"snippet":"x"*800},{"url":"https://example.org/other"},{"url":T["url"]} ]}) as req:
            v=xread.keenable_search("public topic",None);self.assertTrue(v["ok"]);self.assertFalse(v["complete"])
            self.assertEqual(len(v["candidates"]),1);self.assertEqual(len(v["candidates"][0]["snippet"]),500)
            self.assertEqual(req.call_args.args[0],xread.KEENABLE_SEARCH)
            self.assertEqual(req.call_args.args[1]["query"],"site:x.com public topic")
    def test_keenable_search_title_author_mismatch(self):
        with patch.object(xread,"request_json",return_value={"results":[{"url":T["url"],"title":"Different (@different) on X"}]}):
            self.assertEqual(xread.keenable_search("public topic",None)["candidates"],[])
    def test_keenable_credential_query(self):
        with patch.object(xread,"request_json") as req:
            self.assertEqual(xread.keenable_search("api_key=secret",None)["code"],"CREDENTIAL_QUERY_REJECTED")
            req.assert_not_called()
if __name__=="__main__":unittest.main()
