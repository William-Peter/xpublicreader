"""Public X evidence helper. No account actions, no X API, stdlib only."""
import argparse, hashlib, json, os, re, sys, tempfile, time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, urlencode, parse_qsl, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError, URLError

X_HOSTS = {"x.com","www.x.com","mobile.x.com","twitter.com","www.twitter.com","mobile.twitter.com"}
MEDIA_HOSTS = {"pbs.twimg.com","video.twimg.com"}
SECRET_NAMES = {"api_key","apikey","access_token","auth_token","authorization","password","session_token","credential","signature","sig","secret","token","key"}
OEMBED = "https://publish.x.com/oembed"
FXTWITTER = "https://api.fxtwitter.com"
VERSION = "0.3.0"
KEENABLE_FETCH = "https://api.keenable.ai/v1/fetch/public"
KEENABLE_SEARCH = "https://api.keenable.ai/v1/search/public"
AGENTLENS = "https://agentlensapi.io/api/v1/fetch"
EXA = "https://api.exa.ai/search"
MAX_BYTES = 2_000_000
TTL = 7 * 86400

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, separators=(",",":")))

def normalize(value):
    if not isinstance(value,str) or any(ord(c)<33 for c in value):
        raise ValueError("expected a public X status URL")
    u=urlsplit(value)
    if u.scheme not in ("http","https") or u.hostname not in X_HOSTS or u.username or u.password or u.port not in (None,80,443):
        raise ValueError("expected a public X status URL")
    if any(k.lower() in SECRET_NAMES for k,v in parse_qsl(u.query, keep_blank_values=True)):
        raise ValueError("credential-bearing URL rejected")
    m=re.fullmatch(r"/(?:([A-Za-z0-9_]{1,15})/status(?:es)?|i/(?:web/)?status)/(\d{8,22})(?:/(?:photo|video)/\d+)?/?",u.path)
    if not m:
        raise ValueError("expected an individual X status URL")
    author,ident=m.groups()
    if author and author.lower()=="i": author=None
    return {"id":ident,"author":author,"url":f"https://x.com/{author or 'i/web'}/status/{ident}"}

def safe_link(value, media=False):
    try:
        u=urlsplit(str(value))
        if u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443): return None
        if '.' not in u.hostname or u.hostname in {"localhost"} or u.hostname.endswith((".localhost",".local",".internal")): return None
        if any(k.lower() in SECRET_NAMES or k.lower().startswith(("x-amz-","x-goog-")) for k,v in parse_qsl(u.query, keep_blank_values=True)): return None
        if media and (u.hostname not in MEDIA_HOSTS or any(k not in {"format","name","tag"} for k,v in parse_qsl(u.query, keep_blank_values=True))): return None
        return urlunsplit((u.scheme,u.netloc,u.path,u.query,""))
    except (ValueError,TypeError):
        return None

class EmbedParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.inside=False;self.text=[];self.links=[];self.current=None
    def handle_starttag(self,tag,attrs):
        if tag=="p": self.inside=True
        if self.inside and tag=="br": self.text.append("\n")
        if self.inside and tag=="a":
            self.current={"href":dict(attrs).get("href",""),"label":""}
    def handle_data(self,data):
        if self.inside:
            self.text.append(data)
            if self.current is not None:self.current["label"]+=data
    def handle_endtag(self,tag):
        if tag=="a" and self.current is not None:
            self.links.append(self.current);self.current=None
        if tag=="p":self.inside=False

def parse_embed(obj, target):
    returned=normalize(obj.get("url",""))
    if returned["id"]!=target["id"]: raise ValueError("oEmbed result ID mismatch")
    if target["author"] and returned["author"] and target["author"].lower()!=returned["author"].lower():
        raise ValueError("oEmbed result author mismatch")
    parser=EmbedParser();parser.feed(obj.get("html",""))
    body="".join(parser.text).strip()
    if not body:raise ValueError("oEmbed has no post body")
    media_hints=[x["href"] for x in parser.links if "pic.twitter.com/" in x["label"]]
    for x in parser.links:
        if x["href"] in media_hints and body.endswith(x["label"]):body=body[:-len(x["label"])].rstrip()
    partial=bool(re.search(r"(?:…|\.\.\.)(?:\s|https?://\S+)*$",body))
    return {**target,"ok":True,"source":OEMBED,"author_display":obj.get("author_name"),
            "text":body,"text_status":"partial" if partial else "visible_unverified",
            "media_status":"unknown","media_hints":media_hints,
            "links":list(dict.fromkeys(u for x in parser.links if (u:=safe_link(x["href"])))),
            "complete":False,"next":"Verify missing/truncated text and actual media via public source; embed is not a full media manifest."}

def request_json(url,body=None,key=None,proxy=None,auth_header="Authorization"):
    handlers=[NoRedirect()]
    if proxy:handlers.append(ProxyHandler({"https":proxy,"http":proxy}))
    opener=build_opener(*handlers)
    headers={"User-Agent":"XPublicReader/1.0","Accept":"application/json"}
    if body is not None:headers["Content-Type"]="application/json"
    if url in (KEENABLE_FETCH, KEENABLE_SEARCH): headers["X-Keenable-Title"]="X Public Reader"
    if key:
        if url not in (AGENTLENS, EXA): raise ValueError("Unknown credential destination")
        headers[auth_header] = "Bearer "+key if auth_header=="Authorization" else key
    try:
        req=Request(url,method="POST" if body is not None else "GET",headers=headers,
                    data=json.dumps(body).encode("utf-8") if body is not None else None)
        with opener.open(req,timeout=35 if url in (KEENABLE_FETCH, KEENABLE_SEARCH) else 20) as r:
            data=r.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES:return {"ok":False,"code":"RESPONSE_TOO_LARGE","stop":True}
            parsed=json.loads(data)
            return parsed if isinstance(parsed,dict) else {"ok":False,"code":"INVALID_RESPONSE","stop":True}
    except HTTPError as e:
        # Never print messages, headers, auth data or raw error body.
        info={"ok":False,"code":f"HTTP_{e.code}","stop":True}
        retry=e.headers.get("Retry-After","") if e.headers else ""
        if retry.isdigit():info["retry_after_seconds"]=int(retry)
        return info
    except (URLError,OSError,ValueError):
        return {"ok":False,"code":"NETWORK_OR_RESPONSE_ERROR","stop":True}

def cache_dir():
    return Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".cache")))/"XPublicReader"/"cache"

def cache_load(target,directory=None):
    base=directory or cache_dir();f=base/(target["id"]+".json")
    try:
        v=json.loads(f.read_text(encoding="utf-8"))
        if v.get("id")!=target["id"] or not v.get("complete") or time.time()-v["cached_at"]>TTL:return None
        return {**v,"cache_hit":True}
    except (OSError,ValueError,KeyError,TypeError):return None

def validate_record(target,v):
    if not isinstance(v,dict) or str(v.get("id"))!=target["id"] or v.get("source_match") is not True:
        raise ValueError("record needs verified exact source identity")
    author=v.get("author")
    if target["author"] and (not isinstance(author,str) or author.lower()!=target["author"].lower()):
        raise ValueError("record author mismatch")
    if not isinstance(v.get("text"),str) or not v["text"].strip() or v.get("text_status")!="verified":
        raise ValueError("text not verified complete")
    source=safe_link(v.get("source"))
    if not source:raise ValueError("public HTTPS evidence source required")
    media=v.get("media")
    if not isinstance(media,list) or type(v.get("media_count")) is not int or v["media_count"]!=len(media):
        raise ValueError("media manifest count mismatch")
    if v.get("media_status") not in ("none_confirmed","verified") or (v["media_status"]=="none_confirmed" and media):
        raise ValueError("media completeness not verified")
    clean=[];seen=set()
    for m in media:
        if not isinstance(m,dict) or not m.get("obtained") or not m.get("interpreted"):
            raise ValueError("media not actually obtained and interpreted")
        u=safe_link(m.get("url"),media=True)
        if not u or u in seen or m.get("type") not in {"photo","image","video","gif"}:raise ValueError("duplicate or unverified public media source")
        seen.add(u);clean.append({"type":m["type"],"url":u,"obtained":True,"interpreted":True})
    links=v.get("links",[])
    if not isinstance(links,list):raise ValueError("links must be a list")
    return {**target,"author":author or target["author"],"source":source,"source_match":True,"text":v["text"],
            "text_status":"verified","media_status":v["media_status"],"media_count":len(clean),"media":clean,
            "links":list(dict.fromkeys(u for x in links if (u:=safe_link(x)))),
            "complete":True,"cached_at":time.time(),"text_sha256":hashlib.sha256(v["text"].encode("utf-8")).hexdigest()}

def record(target,v,directory=None):
    cleaned=validate_record(target,v);base=directory or cache_dir();base.mkdir(parents=True,exist_ok=True)
    dest=base/(target["id"]+".json")
    fd,path=tempfile.mkstemp(prefix="xread-",suffix=".tmp",dir=base)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(cleaned,f,ensure_ascii=False)
        os.replace(path,dest)
    finally:
        if os.path.exists(path):os.unlink(path)
    assert cache_load(target,base)["text_sha256"]==cleaned["text_sha256"]
    return {"ok":True,"id":target["id"],"cached":True,"media_count":cleaned["media_count"]}

def fxtwitter(target,proxy):
    # The API is public, no credentials, redirects or retries. Use only a normalized public status.
    endpoint=FXTWITTER+"/"+(target["author"] or "i")+"/status/"+target["id"]
    response=request_json(endpoint,proxy=proxy)
    if response.get("ok") is False:return {**response,"id":target["id"]}
    if response.get("code")!=200:return {"ok":False,"id":target["id"],"code":"FX_UNAVAILABLE","stop":True}
    tweet=response.get("tweet")
    if not isinstance(tweet,dict):return {"ok":False,"id":target["id"],"code":"FX_INVALID_RESPONSE","stop":True}
    auth=tweet.get("author")
    author=(auth.get("screen_name") or auth.get("username")) if isinstance(auth,dict) else None
    if not isinstance(author,str) or not re.fullmatch(r"[A-Za-z0-9_]{1,15}",author) or str(tweet.get("id"))!=target["id"] or (target["author"] and author.lower()!=target["author"].lower()):
        return {"ok":False,"id":target["id"],"code":"FX_IDENTITY_MISMATCH","stop":True}
    if tweet.get("url"):
        try:
            reported=normalize(tweet["url"])
            if reported["id"]!=target["id"] or (reported["author"] and reported["author"].lower()!=author.lower()):raise ValueError("URL mismatch")
        except (ValueError,TypeError):
            return {"ok":False,"id":target["id"],"code":"FX_IDENTITY_MISMATCH","stop":True}
    text=tweet.get("text")
    if not isinstance(text,str) or not text.strip():
        return {"ok":False,"id":target["id"],"code":"FX_NO_TEXT","stop":True}
    media=tweet.get("media")
    media=media if isinstance(media,dict) else {}
    reported=[]
    for key,default in (("photos","photo"),("videos","video")):
        items=media.get(key)
        if isinstance(items,list):reported.extend((v,default) for v in items)
    if not reported and isinstance(media.get("all"),list):
        reported.extend((v,"unknown") for v in media["all"] if isinstance(v,dict) and v.get("type")!="mosaic_photo")
    manifest=[];seen=set()
    for m,default in reported:
        if not isinstance(m,dict):continue
        typ=m.get("type") or default
        if typ not in ("photo","image","video","gif"):continue
        url=safe_link(m.get("url"),media=True)
        if not url and typ in ("video","gif") and isinstance(m.get("formats"),list):
            url=next((u for f in m["formats"] if isinstance(f,dict) and (u:=safe_link(f.get("url"),media=True))),None)
        if url and url not in seen:
            seen.add(url);manifest.append({"type":typ,"url":url,"requires_check":True})
    links=[]
    for u in re.findall(r"https://[^\s<>\"']+",text):
        clean=safe_link(u.rstrip(".,;:!?)）】。，"))
        if clean and clean not in links:links.append(clean)
    quote=tweet.get("quote")
    quote_url=safe_link(quote.get("url")) if isinstance(quote,dict) else None
    if quote_url and quote_url not in links:links.append(quote_url)
    article=bool(tweet.get("article"))
    partial=article or bool(re.search(r"(?:…|\.\.\.)(?:\s|https?://\S+)*$",text.strip()))
    # Provider's manifest is evidence of reported links, not proof the media was obtained or interpreted.
    return {**target,"author":author,"ok":True,"source":endpoint,"source_match":True,
            "published_at":tweet.get("created_at"),"text":text,
            "text_status":"partial" if partial else "provider_reported",
            "media_status":"provider_reported_unverified","reported_media_count":len(reported),
            "safe_media_count":len(manifest),"media":manifest,"links":links,"quote_url":quote_url,
            "article_requires_separate_read":article,"complete":False,
            "next":"Verify body against source when needed, inspect reported media, and read linked articles/quotes separately. Never cache unverified completeness."}

def agentlens(target,original,free,proxy):
    key=os.environ.get("AGENT_LENS_API_KEY")
    if not key:return {"ok":False,"id":target["id"],"code":"NEED_KEY","stop":True}
    if not free:return {"ok":False,"id":target["id"],"code":"FREE_PLAN_NOT_CONFIRMED","stop":True}
    if key in original:return {"ok":False,"code":"CREDENTIAL_URL_REJECTED","stop":True}
    response=request_json(AGENTLENS,{"url":target["url"]},key,proxy)
    if response.get("ok") is False:return {**response,"id":target["id"]}
    data=response.get("data") if isinstance(response.get("data"),dict) else {}
    if response.get("success") is not True:
        return {"ok":False,"id":target["id"],"code":"AGENTLENS_UNSUCCESSFUL","stop":True}
    media=data.get("media") if isinstance(data.get("media"),list) else []
    compact=[]
    for m in media:
        if not isinstance(m,dict):continue
        u=safe_link(m.get("source_url") or m.get("url"),media=True)
        typ=m.get("type") if m.get("type") in ("image","photo","video","gif","audio") else "unknown"
        compact.append({"type":typ,"url":u,"requires_check":True})
    return {**target,"ok":True,"source":AGENTLENS,"author_display":data.get("authorName"),
            "published_at":data.get("publishedAt"),"text":data.get("text") or "",
            "title":data.get("title"),"media":compact,"reported_media_count":len(media),
            "text_status":"unverified","media_status":"unverified","complete":False,
            "next":"Verify target ID/body and actual media. Do not print raw API response or signed media URLs."}

def exa(target,free,proxy):
    key=os.environ.get("EXA_API_KEY")
    if not key:return {"ok":False,"id":target["id"],"code":"NEED_EXA_KEY","stop":True}
    if not free:return {"ok":False,"id":target["id"],"code":"FREE_PLAN_NOT_CONFIRMED","stop":True}
    body={"query":target["url"]+" "+target["id"],"type":"lite","numResults":3,"contents":{"highlights":True}}
    response=request_json(EXA,body,key,proxy,auth_header="x-api-key")
    if response.get("ok") is False:return {**response,"id":target["id"]}
    results=response.get("results")
    if not isinstance(results,list):return {"ok":False,"id":target["id"],"code":"INVALID_RESPONSE","stop":True}
    candidates=[]
    for r in results[:3]:
        if not isinstance(r,dict):continue
        url=safe_link(r.get("url"))
        if not url:continue
        exact=False
        try:
            t=normalize(url)
            exact=t["id"]==target["id"] and (not target["author"] or not t["author"] or t["author"].lower()==target["author"].lower())
        except ValueError:pass
        highlights=r.get("highlights")
        if not isinstance(highlights,list):highlights=[]
        candidates.append({"url":url,"title":str(r.get("title") or "")[:180],"exact_x_id_match":exact,"highlights":[str(x)[:600] for x in highlights[:3] if isinstance(x,str)]})
    return {**target,"ok":True,"source":EXA,"candidates":candidates,"complete":False,"next":"Search results are leads, not proof of full text or media. Verify exact source."}

def keenable_error(code,target=None):
    return {**(target or {}),"ok":False,"code":code,"stop":True}

def keenable_fetch(target,proxy):
    # Keyless public endpoint only, even if the caller has a key in their environment.
    # Do not use an account endpoint or retry a denied/limited request.
    body={"urls":[target["url"]],"retrieval":{"max_age_hours":0},
          "content":{"max_chars":18000,"images":10}}
    response=request_json(KEENABLE_FETCH,body,proxy=proxy)
    if response.get("ok") is False:return {**target,**response}
    results=response.get("results")
    if not isinstance(results,list) or len(results)!=1 or not isinstance(results[0],dict):
        return keenable_error("KEENABLE_INVALID_RESPONSE",target)
    item=results[0]
    if item.get("status")!="ok":return keenable_error("KEENABLE_PAGE_UNAVAILABLE",target)
    try:returned=normalize(item.get("url",""))
    except (ValueError,TypeError):return keenable_error("KEENABLE_IDENTITY_MISMATCH",target)
    if returned["id"]!=target["id"] or (target["author"] and (returned["author"] or "").lower()!=target["author"].lower()):
        return keenable_error("KEENABLE_IDENTITY_MISMATCH",target)
    author=returned["author"] or target["author"]
    title=item.get("title")
    content=item.get("content")
    if not author or not isinstance(title,str) or not isinstance(content,str):
        return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    # Fetch output is Markdown of the entire page, sometimes including repeated
    # title, login UI, profile avatars and replies. Require the explicit handle
    # and a link to the exact status in the primary conversation, not a match
    # based only on returned request URL.
    if not re.search(r"@"+re.escape(author)+r"(?![A-Za-z0-9_])",title,re.I):
        return keenable_error("KEENABLE_IDENTITY_MISMATCH",target)
    conversation=re.search(r"(?im)^## Conversation\s*$",content)
    if not conversation:return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    block=content[conversation.end():]
    person=re.search(r"\[@"+re.escape(author)+r"\]\(https://x\.com/"+re.escape(author)+r"/?\)",block,re.I)
    if not person:return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    block=block[person.end():]
    # A date/status link or media control terminates the first post, before replies.
    post_date=re.search(r"\[[^\n\]]*?\d{1,2}:\d{2}[^\n\]]*?\]\(https://x\.com/"+re.escape(author)+r"/status/"+re.escape(target["id"])+r"\)",block,re.I)
    if not post_date:return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    block=block[:post_date.start()].strip()
    block=re.sub(r"(?i)^Show translation\s+","",block).strip()
    # Reject an unexpected secondary conversation, rather than returning other posts.
    if re.search(r"(?m)^## ",block) or not block:return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    media=[]; seen=set()
    # Only images directly embedded in the primary post; exclude profile images,
    # provider-global images and any signed/credential-bearing URLs.
    for u in re.findall(r"!\[[^\n]*?\]\((https://[^\s)]+)\)",block):
        clean=safe_link(u,media=True)
        if clean and urlsplit(clean).hostname=="pbs.twimg.com" and urlsplit(clean).path.startswith("/media/") and clean not in seen:
            seen.add(clean);media.append({"type":"photo","url":clean,"requires_check":True})
    # Remove Markdown media controls and avatar/other images from body. Keep actual
    # links compact; don't claim video/quote/thread completeness.
    body_text=re.sub(r"!\[[^\n]*?\]\(https://[^\s)]+\)","",block)
    body_text=re.sub(r"(?i)\[View media\]\(https://x\.com/[^\s)]+\)","",body_text)
    urls=[]
    for match in re.finditer(r"\[([^\n\]]+)\]\((https://[^\s)]+)(?:\s+\"(https://[^\s\"]+)\")?\)",body_text):
        clean=safe_link(match.group(3) or match.group(2))
        if clean and clean not in urls:urls.append(clean)
    body_text=re.sub(r"\[([^\n\]]+)\]\((https://[^\s)]+)(?:\s+\"https://[^\s\"]+\")?\)",lambda m:m.group(1),body_text).strip()
    if not body_text or len(body_text)>15000:return keenable_error("KEENABLE_UNVERIFIED_BODY",target)
    partial=bool(item.get("truncated")) or bool(re.search(r"(?:…|\.\.\.)\s*$",body_text))
    return {**target,"author":author,"ok":True,"source":KEENABLE_FETCH,
            "source_match":True,"published_at":item.get("published_at"),"text":body_text,
            "text_status":"partial" if partial else "provider_reported",
            "media_status":"provider_reported_unverified","safe_media_count":len(media),
            "media":media,"links":urls,"complete":False,
            "next":"Exact post URL and author checked. Image candidates only; verify original text and all media (including video/quotes) independently before caching."}

def keenable_search(query,proxy):
    # Search only public X posts. Queries are sent to the third party and logged.
    if not isinstance(query,str) or not 1<=len(query.strip())<=300 or any(ord(c)<32 for c in query):
        return keenable_error("INVALID_PUBLIC_QUERY")
    if re.search(r"(?i)\b(?:api[_ -]?key|password|authorization|access[_ -]?token|cookie)\s*[:=]",query):
        return keenable_error("CREDENTIAL_QUERY_REJECTED")
    response=request_json(KEENABLE_SEARCH,{"query":"site:x.com "+query.strip(),"max_results":3},proxy=proxy)
    if response.get("ok") is False:return response
    results=response.get("results")
    if not isinstance(results,list):return keenable_error("KEENABLE_INVALID_RESPONSE")
    candidates=[];seen=set()
    for item in results[:3]:
        if not isinstance(item,dict):continue
        try:target=normalize(item.get("url",""))
        except (ValueError,TypeError):continue
        title=str(item.get("title") or "")
        named=re.search(r"\(@([A-Za-z0-9_]{1,15})\)\s+on X\s*$",title,re.I)
        if named and target["author"] and named.group(1).lower()!=target["author"].lower():continue
        if target["id"] in seen:continue
        seen.add(target["id"])
        candidates.append({**target,"title":title[:160],
                           "snippet":str(item.get("snippet") or "")[:500],
                           "acquired_at":item.get("acquired_at")})
    return {"ok":True,"source":KEENABLE_SEARCH,"candidates":candidates,"complete":False,
            "next":"Search hits are leads only. Read each exact post and verify media separately. No account or paid endpoint used."}

def selftest():
    u="https://x.com/demo/status/1234567890123456789?a=abc&s=20";target=normalize(u)
    assert target["url"]=="https://x.com/demo/status/1234567890123456789"
    for bad in ["https://evil.example/demo/status/1234567890123456789","https://x.com/demo/status/1234567890123456789?token=abc","https://user@x.com/demo/status/1234567890123456789"]:
        try:normalize(bad)
        except ValueError:pass
        else:raise AssertionError("invalid URL accepted")
    a=parse_embed({"url":target["url"],"html":"<blockquote><p>text… <a href='https://t.co/test'>pic.twitter.com/test</a></p></blockquote>"},target)
    assert a["text_status"]=="partial" and not a["complete"] and a["media_hints"]
    b={"id":target["id"],"author":"demo","source":target["url"],"source_match":True,"text":"complete body","text_status":"verified","media_status":"none_confirmed","media_count":0,"media":[],"links":[]}
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp);assert record(target,b,base)["cached"];assert cache_load(target,base)["text"]=="complete body"
        try:validate_record(target,{**b,"media_status":"unknown"})
        except ValueError:pass
        else:raise AssertionError("partial evidence cached")
        try:validate_record(target,{**b,"media_status":"verified","media_count":1,"media":[{"type":"photo","url":"https://pbs.twimg.com/media/abc.jpg?token=private","obtained":True,"interpreted":True}]})
        except ValueError:pass
        else:raise AssertionError("signed URL accepted")
    emit({"ok":True,"tests":"normalization, rejected host/credential, truncated body, strict cache, signed URL rejection"})

def main():
    # JSON output must remain UTF-8 even on Windows legacy console code pages.
    if hasattr(sys.stdout,"reconfigure"):sys.stdout.reconfigure(encoding="utf-8")
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version",action="version",version=VERSION)
    sub=ap.add_subparsers(dest="command",required=True)
    for name in ("normalize","probe","record","fxtwitter","agentlens","exa","keenable","muse"):
        p=sub.add_parser(name);p.add_argument("url")
        if name=="probe":p.add_argument("--refresh",action="store_true");p.add_argument("--proxy")
        if name=="record":p.add_argument("--input",required=True)
        if name in ("fxtwitter","keenable"):p.add_argument("--proxy")
        if name=="muse":p.add_argument("--mode",choices=["post","thread"],default="post");p.add_argument("--replies",action="store_true")
        if name in ("agentlens","exa"):p.add_argument("--free-plan-confirmed",action="store_true");p.add_argument("--proxy")
    p=sub.add_parser("keenable-search");p.add_argument("query");p.add_argument("--proxy")
    sub.add_parser("selftest")
    a=ap.parse_args()
    if a.command=="selftest":selftest();return
    if a.command=="keenable-search":emit(keenable_search(a.query,a.proxy));return
    try:
        t=normalize(a.url)
        if a.command=="normalize":emit(t)
        elif a.command=="record":emit(record(t,json.loads(Path(a.input).read_text(encoding="utf-8-sig"))))
        elif a.command=="fxtwitter":emit(fxtwitter(t,a.proxy))
        elif a.command=="keenable":emit(keenable_fetch(t,a.proxy))
        elif a.command=="muse":
            from muse_adapter import adapt
            emit(adapt(t,safe_link,a.mode,a.replies))
        elif a.command=="agentlens":emit(agentlens(t,a.url,a.free_plan_confirmed,a.proxy))
        elif a.command=="exa":emit(exa(t,a.free_plan_confirmed,a.proxy))
        else:
            cached=None if a.refresh else cache_load(t)
            if cached:emit(cached);return
            r=request_json(OEMBED+"?"+urlencode({"url":t["url"],"omit_script":"true"}),proxy=a.proxy)
            if r.get("ok") is False:emit({**t,**r});return
            emit(parse_embed(r,t))
    except (ValueError,TypeError,KeyError,OSError):
        emit({"ok":False,"code":"INVALID_INPUT_OR_UNVERIFIED_RESPONSE","stop":True})
        sys.exit(1)

if __name__=="__main__":
    main()
