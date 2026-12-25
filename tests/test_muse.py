import sys, unittest, pathlib
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts"))
import xread
from muse_adapter import adapt, safe_post, mu
T=xread.normalize("https://x.com/example/status/1234567890123456789")
def post(**extras):
    return {"id":T["id"],"author":"example","text":"body","full_text":None,"links":[],"media":[],**extras}
class MuseTests(unittest.TestCase):
    def test_public_compact(self):
        p=post(media=[{"url":"https://pbs.twimg.com/media/one.jpg"},{"url":"https://pbs.twimg.com/media/one.jpg"},{"url":"https://pbs.twimg.com/media/private.jpg?token=no"}])
        with patch.object(mu,"gql",return_value={}),patch.object(mu,"parse_rid",return_value=("tweet",p)):
            r=adapt(T,xread.safe_link)
        self.assertTrue(r["ok"]); self.assertFalse(r["complete"]); self.assertEqual(len(r["media"]),1)
        self.assertEqual(r["media_status"],"photos_only_unverified")
    def test_wrong_author_or_id(self):
        for p in (post(author="wrong"),post(id="9876543210987654321"),post(id="")):
            with patch.object(mu,"gql",return_value={}),patch.object(mu,"parse_rid",return_value=("tweet",p)):
                self.assertFalse(adapt(T,xread.safe_link)["ok"])
    def test_refusal_stops(self):
        for code in (401,403,429):
            with patch.object(mu.KeepAliveHTTPS,"_once",return_value=(code,{},b"{}")) as call:
                r=adapt(T,xread.safe_link)
            self.assertFalse(r["ok"]);self.assertEqual(r["code"],f"HTTP_{code}");call.assert_called_once()
    def test_article_no_body_is_partial(self):
        p=post(is_article=True)
        with patch.object(mu,"gql",return_value={}),patch.object(mu,"parse_rid",return_value=("tweet",p)),patch.object(mu,"fetch_article",side_effect=mu.GqlFailure({"kind":"unavailable"})):
            r=adapt(T,xread.safe_link)
        self.assertEqual(r["text_status"],"partial")
    def test_visibility_not_exposed(self):
        p=post(visibility="restricted")
        with patch.object(mu,"gql",return_value={}),patch.object(mu,"parse_rid",return_value=("tweet",p)):
            r=adapt(T,xread.safe_link)
        self.assertFalse(r["ok"]);self.assertNotIn("text",r)
    def test_thread_omits_replies_and_reports_missing(self):
        p=post(); t=mu.Thread(T["id"]); t.posts=[p]; t.replies=[post(id="9999999999999999999",author="other",text="reply")]
        diag={"chain_ok":True,"start_included":True,"incomplete":["one nested reply missing"]}
        with patch.object(mu,"build",return_value=t),patch.object(mu,"to_json",return_value={"diagnostics":diag}):
            r=adapt(T,xread.safe_link,"thread")
            r2=adapt(T,xread.safe_link,"thread",True)
        self.assertTrue(r["ok"]);self.assertNotIn("replies",r);self.assertEqual(r["text_status"],"partial")
        self.assertEqual(len(r2["replies"]),1);self.assertFalse(r["complete"])
if __name__=="__main__":unittest.main()
