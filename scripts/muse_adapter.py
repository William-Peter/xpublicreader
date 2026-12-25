"""Bounded, public, keyless Muse reader adapter. No login, no media file writes."""
import re, time
from vendor import muse_x_thread as mu

class Stop(Exception):
    pass

class Halt(BaseException):
    """Do not let upstream partial-thread handling swallow a transport refusal."""

def safe_post(p, safe_link, post_text):
    ident=str(p.get("id","")); author=p.get("author")
    if not re.fullmatch(r"\d{8,22}",ident) or not isinstance(author,str) or not re.fullmatch(r"[A-Za-z0-9_]{1,15}",author):
        raise Stop("MUSE_IDENTITY_MISMATCH")
    if p.get("visibility") or p.get("unavailable"):
        return {"id":ident,"author":author,"unavailable":True}
    body=post_text(p).strip()
    if not body:
        return {"id":ident,"author":author,"unavailable":True}
    manifest=[]; seen=set()
    for m in p.get("media",[]):
        url=safe_link(m.get("url"),media=True)
        if url and url not in seen:
            seen.add(url); manifest.append({"type":"photo","url":url,"requires_check":True})
    links=[]
    for value in [x.get("url") for x in p.get("links",[]) if isinstance(x,dict)]:
        if (url:=safe_link(value)) and url not in links: links.append(url)
    out={"id":ident,"author":author,"url":f"https://x.com/{author}/status/{ident}","text":body,
         "published_at":p.get("created_at"),"parent":p.get("parent"),
         "text_status":"partial" if (p.get("is_article") and not p.get("full_text")) or re.search(r"(?:…|\.\.\.)\s*$",body) else "provider_reported",
         "is_article":bool(p.get("is_article")),"is_note":bool(p.get("is_note")),
         "media":manifest,"media_status":"photos_only_unverified","reported_photo_count":len(p.get("media",[])),
         "links":links}
    if p.get("quote_of"): out["quote_of"]=p["quote_of"]
    return out

def adapt(target,safe_link,mode="post",include_replies=False):
    if mode not in ("post","thread"):
        raise Stop("MUSE_INVALID_MODE")
    result={**target,"ok":False,"complete":False,"source":"https://x.com/"+(target.get("author") or "i/web")+"/status/"+target["id"]}
    # Each invocation has a fixed deadline, fixed host set and bounded request count.
    # Use only the existing system proxy configuration; no alternate network mode.
    start=time.monotonic(); budget=18 if mode=="thread" else 4; calls=0
    old_once=mu.KeepAliveHTTPS._once; old_gql=mu.gql
    clients=(mu.X_CLIENT,mu.GUEST_CLIENT,mu.CHUNK_CLIENT,mu.MEDIA_CLIENT)
    old_timeouts=[c.timeout for c in clients]
    def bounded(client,method,path,headers,body):
        nonlocal calls
        if calls>=budget or time.monotonic()-start>=75:
            raise Halt("MUSE_REQUEST_BUDGET")
        if client.host not in {"api.twitter.com","x.com"}:
            raise Halt("MUSE_UNEXPECTED_HOST")
        if not ((client.host=="api.twitter.com" and method=="POST" and path=="/1.1/guest/activate.json") or
                (client.host=="x.com" and method=="GET" and path.startswith("/i/api/graphql/"))):
            raise Halt("MUSE_UNEXPECTED_ENDPOINT")
        remaining=max(1,75-(time.monotonic()-start))
        client.timeout=min(35,remaining)
        calls+=1
        value=old_once(client,method,path,headers,body)
        if value[0]!=200:
            raise Halt("HTTP_"+str(value[0]))
        return value
    def checked_gql(op,variables,seed):
        try:
            return old_gql(op,variables,seed)
        except mu.GqlFailure as exc:
            kind=exc.failure.get("kind")
            if kind in {"access_denied","transport_error"} or exc.failure.get("status") in (401,403,429):
                raise Halt("MUSE_ACCESS_OR_TRANSPORT_ERROR") from None
            raise
    # Strict parsing and exact author validation are required even for anonymous sources.
    mu.KeepAliveHTTPS._once=bounded; mu.gql=checked_gql
    try:
        if mode=="post":
            data=mu.gql("TweetResultByRestId",mu.rid_variables(target["id"]),target["id"])
            kind,p=mu.parse_rid(data,target["id"])
            if kind!="tweet": raise Stop("MUSE_UNAVAILABLE")
            if p.get("is_article") and not p.get("full_text") and not p.get("visibility"):
                try:
                    title,body=mu.fetch_article(target["id"],target["id"])
                    if title and title not in body: body=f"# {title}\n\n{body}"
                    p["full_text"]=body
                except mu.GqlFailure: pass
            picked=safe_post(p,safe_link,mu.post_text)
            if picked.get("id")!=target["id"] or (target.get("author") and picked.get("author","").lower()!=target["author"].lower()):
                raise Stop("MUSE_IDENTITY_MISMATCH")
            if picked.get("unavailable"): raise Stop("MUSE_UNAVAILABLE")
            result.update(picked)
        else:
            t=mu.build(target["id"])
            all_posts=t.posts+t.ancestors+t.replies
            matched=next((p for p in all_posts if str(p.get("id"))==target["id"]),None)
            if not matched: raise Stop("MUSE_IDENTITY_MISMATCH")
            picked=safe_post(matched,safe_link,mu.post_text)
            if (target.get("author") and picked.get("author","").lower()!=target["author"].lower()) or picked.get("unavailable"):
                raise Stop("MUSE_IDENTITY_MISMATCH")
            summary=mu.to_json(t)["diagnostics"]
            result.update(picked)
            # Target is represented once in the thread data; omit unrelated reply text unless asked.
            result.pop("text",None)
            result["posts"]=[safe_post(p,safe_link,mu.post_text) for p in t.posts]
            result["ancestors"]=[safe_post(p,safe_link,mu.post_text) for p in t.ancestors]
            result["quoted"]=[safe_post(p,safe_link,mu.post_text) for p in t.quoted if p.get("author")]
            if include_replies:
                result["replies"]=[safe_post(p,safe_link,mu.post_text) for p in t.replies]
            result["reply_count_returned"]=len(t.replies)
            result["diagnostics"]=summary
            if summary.get("incomplete") or not summary.get("chain_ok") or not summary.get("start_included"):
                result["text_status"]="partial"
        result.update(ok=True,source_match=True,complete=False,network_requests=calls,
                      next="Public guest endpoint; photos only, not a full media manifest. Inspect actual media, verify text and reported missing items before caching. Do not poll or bulk collect.")
        return result
    except (Stop,Halt) as e:
        return {**result,"ok":False,"code":str(e),"stop":True,"network_requests":calls}
    except (mu.GqlFailure,mu.Unavailable,ValueError,TypeError,KeyError,OSError):
        return {**result,"ok":False,"code":"MUSE_UNAVAILABLE_OR_INVALID_RESPONSE","stop":True,"network_requests":calls}
    finally:
        mu.KeepAliveHTTPS._once=old_once; mu.gql=old_gql
        for client,timeout in zip(clients,old_timeouts):
            client.close(); client.timeout=timeout
        mu._guest_token=None
