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
if __name__=="__main__":unittest.main()
