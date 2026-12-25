# Derived from nyanshiba/muse-tan (MIT); upstream blob 37a243ffa72e99953ee9d5908c984633b89f419a. See MUSE_LICENSE.txt.
# Patched: no direct-network mode, no access-denial retry, no CLI or media file downloads.
#!/usr/bin/env python3
"""MIT-derived, keyless public X post/thread parsing using normal HTTPS.
This vendored module is only a library for muse_adapter.py. The adapter
limits requests, checks identity and stops on denial. No alternate network
transport, automatic retries, standalone CLI, debug output or media writes.
The upstream interface is undocumented and may disappear without notice.
Standalone use, bulk collection and polling are not supported.
"""

import argparse
import base64
import html as htmlmod
import http.client
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs, quote

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# The widely known public X Web app Bearer. It is not a user
# credential: paired with a guest token it reads public data without
# an account. It is not an official API contract and X can revoke or
# rotate it without notice.
PUBLIC_WEB_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

# GraphQL operation IDs of the current x.com web build. They rotate
# with deploys; on a 404/422 the helper re-extracts them from the
# status page's JS chunks (see refresh_query_ids). ArticleByTweetId
# was not present in the status page chunks measured 2026-12-19, so
# its embedded value may not be re-extractable that way.
QUERY_IDS = {
    "TweetResultByRestId": "crh53lQpIWmyLnuFHbQZBA",
    "TweetDetail": "iWMJEy_rWIJ0kgAUcIY2Og",
    "ArticleByTweetId": "cdlQRFp3jA0rkHZOQqZM7Q",
}
QUERY_NAMES = tuple(QUERY_IDS)

# Relay provider variables the operations declare. Every one must be
# present (false is fine); omitting them is a 422.
RID_RELAY_FLAGS = [
    "__relay_internal__pv__xclientsfeaturesappviewerisloggedinrelayprovider",
    "__relay_internal__pv__replydownvoteenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentspostctapostctafetchenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsgrokanalyzepostrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationgroktranslatedpostenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestranslationnoteautotranslationenabledrelayprovider",
    "__relay_internal__pv__brandpartnerlabelenabledrelayprovider",
    "__relay_internal__pv__brandpartnerreviewenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetcomponentsmediavideochaptersfetchenabledrelayprovider",
    "__relay_internal__pv__composerv2enabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetliveeventpostcontextliveeventpostcontextenabledrelayprovider",
    "__relay_internal__pv__xclientsfeaturestweetsportspostcontextenabledrelayprovider",
]
DETAIL_RELAY_FLAGS = [
    RID_RELAY_FLAGS[0],
    "__relay_internal__pv__xclientsfeaturestweetcomponentssupplementaryframeenabledrelayprovider",
    *RID_RELAY_FLAGS[1:],
    "__relay_internal__pv__timelineuserbioautotranslationrelayprovider",
]

PARENT_CAP = 500
DETAIL_CALL_CAP = 16
ARTICLE_CALL_CAP = 8
QUOTE_REFETCH_CAP = 30
QUERY_REFRESH_CHUNK_CAP = 40
REFRESH_COOLDOWN_S = 60.0

STATUS_URL = re.compile(
    r"https?://(?:www\.|mobile\.|m\.)?(?:x|twitter)\.com/([^/]+)/status(?:es)?/(\d+)"
)
MIRROR_HOST = re.compile(r"^(?:api\.)?(?:fxtwitter|vxtwitter)\.com$")


def dlog(_message):
    pass


def id_cmp_key(post_id: str):
    # Snowflake IDs exceed float/int53 safety in some languages. Python ints
    # are exact, but keep the original length-then-lexicographic rule so the
    # ordering matches the reference implementation bit for bit.
    return (len(post_id), post_id)


def status_target(url: str):
    """Return (author, start_id) for direct, mirror and oembed URLs."""
    m = STATUS_URL.search(url)
    if m:
        return m.group(1), m.group(2)
    try:
        u = urlparse(url)
    except ValueError:
        return None
    if u.hostname and MIRROR_HOST.match(u.hostname):
        m = re.match(r"^/([^/]+)/status(?:es)?/(\d+)", u.path)
        if m:
            return m.group(1), m.group(2)
        return None
    if u.hostname == "publish.twitter.com":
        inner = parse_qs(u.query).get("url", [None])[0]
        if inner:
            m = STATUS_URL.search(inner)
            if m:
                return m.group(1), m.group(2)
    if re.fullmatch(r"\d{5,25}", url.strip()):
        return None, url.strip()
    return None

# --- transport ---------------------------------------------------------------
# One normal configured HTTPS connection per host; no alternate routing.
def _is_direct_error(_error):
    return False


class ResponseTooLarge(Exception):
    """A response body exceeded the client's size cap. Not retried:
    re-asking would just download the same oversize body again."""


class ProxyConfigError(Exception):
    """The configured proxy cannot be used as configured. Not retried."""


class KeepAliveHTTPS:
    """One reusable HTTPS connection to a single host, proxy-aware."""

    def __init__(self, host: str, timeout: float, max_bytes: int):
        self.host = host
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.conn = None

    def _open(self):
        proxy = None
        if not urllib.request.proxy_bypass(self.host):
            proxies = urllib.request.getproxies()
            proxy = proxies.get("https") or proxies.get("http")
        if proxy:
            pu = urlparse(proxy if "://" in proxy else f"http://{proxy}")
            if pu.scheme != "http":
                # An https:// (or other-scheme) proxy would silently be
                # spoken to in plaintext CONNECT, Proxy-Authorization
                # included. Fail closed instead.
                raise ProxyConfigError(
                    f"proxy scheme {pu.scheme!r} is not supported; "
                    "only http:// proxies can be used for CONNECT"
                )
            conn = http.client.HTTPSConnection(
                pu.hostname, pu.port or 80, timeout=self.timeout
            )
            headers = {}
            if pu.username:
                raw = f"{pu.username}:{pu.password or ''}".encode()
                headers["Proxy-Authorization"] = (
                    "Basic " + base64.b64encode(raw).decode()
                )
            conn.set_tunnel(self.host, 443, headers=headers)
        else:
            conn = http.client.HTTPSConnection(
                self.host, 443, timeout=self.timeout
            )
        conn.connect()
        dlog(f"connect {self.host}")
        self.conn = conn

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None

    def get(self, path: str, headers: dict):
        return self.request("GET", path, headers)

    def request(self, method: str, path: str, headers: dict, body=None):
        """One request on this host. Return (status, headers, body bytes).

        Same-host redirects are followed for GET (up to 5), matching
        the old urllib behaviour. Raises on transport failure after
        one retry on a fresh connection, which also covers stale
        keep-alive connections dropped by the server.
        """
        for _hop in range(6):
            status, resp_headers, resp_body = self._once(method, path, headers, body)
            location = resp_headers.get("location") if resp_headers else None
            if (
                method != "GET"
                or status not in (301, 302, 303, 307, 308)
                or not location
            ):
                return status, resp_headers, resp_body
            lu = urlparse(location)
            if lu.hostname and lu.hostname != self.host:
                return status, resp_headers, resp_body
            path = lu.path or "/"
            if lu.query:
                path += "?" + lu.query
        return status, resp_headers, resp_body

    def _read_capped(self, res) -> bytes:
        """Read a response body up to this client's cap. On overflow
        the connection is discarded (the unread remainder would poison
        keep-alive reuse) and ResponseTooLarge is raised."""
        chunks = []
        total = 0
        while True:
            chunk = res.read(min(65536, self.max_bytes + 1 - total))
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
            total += len(chunk)
            if total > self.max_bytes:
                self.close()
                raise ResponseTooLarge(
                    f"response from {self.host} exceeded "
                    f"{self.max_bytes} byte cap"
                )

    def _once(self, method: str, path: str, headers: dict, body):
        try:
            if self.conn is None:
                self._open()
            self.conn.request(method, path, body=body, headers=headers)
            res = self.conn.getresponse()
            data = self._read_capped(res)
            out = (res.status, res.headers, data)
            if res.will_close:
                self.close()
            return out
        except Exception:
            self.close()
            raise


MEDIA_MAX_BYTES = 20 * 1024 * 1024

# Response size caps, enforced while reading (see _read_capped): a
# pathological or hostile response cannot OOM the process. JS chunks
# are the largest legitimate bodies; media matches MEDIA_MAX_BYTES.
X_CLIENT = KeepAliveHTTPS("x.com", 20, 16 * 1024 * 1024)
GUEST_CLIENT = KeepAliveHTTPS("api.twitter.com", 60, 16 * 1024 * 1024)
CHUNK_CLIENT = KeepAliveHTTPS("abs.twimg.com", 20, 32 * 1024 * 1024)
MEDIA_CLIENT = KeepAliveHTTPS("pbs.twimg.com", 60, MEDIA_MAX_BYTES)

MEDIA_ENABLED = False
MEDIA_DIR = os.path.expanduser("~/workspace/x-thread-media")
MEDIA_VARIANT = "small"
MEDIA_MAX_FILES = 20


# --- GraphQL transport -------------------------------------------------------
# Guest token only in memory. Access denial and operation errors stop.
class GqlFailure(Exception):
    """A GraphQL call failed; carries the classify_failure() dict."""

    def __init__(self, failure):
        super().__init__(failure.get("detail") or failure.get("kind"))
        self.failure = failure


_guest_token = None
_last_refresh_at = 0.0


def _failure(kind: str, detail=None, status=None) -> dict:
    out = {"kind": kind}
    if detail:
        out["detail"] = detail
    if status is not None:
        out["status"] = status
    return out


def _guest_token_fetch() -> str:
    try:
        status, _h, body = GUEST_CLIENT.request(
            "POST",
            "/1.1/guest/activate.json",
            headers={
                "authorization": f"Bearer {PUBLIC_WEB_BEARER}",
                "user-agent": USER_AGENT,
            },
        )
    except Exception as e:
        if _is_direct_error(e):
            raise
        raise GqlFailure(_failure("transport_error", f"guest token: {e}"))
    if status != 200:
        raise GqlFailure(
            _failure(f"http_{status}", "guest token activation failed", status)
        )
    try:
        token = json.loads(body.decode("utf-8", "replace")).get("guest_token")
    except Exception:
        token = None
    if not isinstance(token, str) or not token:
        raise GqlFailure(_failure("transport_error", "guest token missing"))
    dlog("guest activate ok")
    return token


def _get_guest_token(force: bool = False) -> str:
    global _guest_token
    if force:
        _guest_token = None
    if _guest_token is None:
        _guest_token = _guest_token_fetch()
    return _guest_token


def _gql_request(op: str, query_id: str, variables: dict, guest: str):
    """Return (status, parsed_json_or_None). Raises GqlFailure on
    transport failure."""
    params = "variables={}&features={}".format(
        quote(json.dumps(variables, separators=(",", ":")), safe=""),
        quote("{}", safe=""),
    )
    path = f"/i/api/graphql/{query_id}/{op}?{params}"
    try:
        status, _h, body = X_CLIENT.get(
            path,
            headers={
                "authorization": f"Bearer {PUBLIC_WEB_BEARER}",
                "x-guest-token": guest,
                "user-agent": USER_AGENT,
                "accept": "application/json",
            },
        )
    except Exception as e:
        if _is_direct_error(e):
            raise
        raise GqlFailure(_failure("transport_error", str(e)[:80]))
    dlog(f"gql: op={op} id={query_id} status={status} bytes={len(body)}")
    try:
        return status, json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return status, None


def _token_rejected(status: int, data) -> bool:
    if status == 403:
        return True
    errors = (data or {}).get("errors") if isinstance(data, dict) else None
    return any(
        isinstance(e, dict) and e.get("code") in (239, 32) for e in (errors or [])
    )


def gql(op: str, variables: dict, seed_id: str) -> dict:
    """Run one GraphQL operation; return the parsed JSON dict.

    Raises GqlFailure on failure.
    """
    guest = _get_guest_token()
    status, data = _gql_request(op, QUERY_IDS[op], variables, guest)
    if _token_rejected(status, data):
        raise GqlFailure(_failure("access_denied", "guest access denied", status))
    if status != 200:
        raise GqlFailure(_failure(f"http_{status}", f"HTTP {status}", status))
    if not isinstance(data, dict):
        raise GqlFailure(_failure("transport_error", "invalid JSON"))
    if data.get("errors") and data.get("data") is None:
        raise GqlFailure(_failure("transport_error", "graphql error"))
    return data


def rid_variables(rest_id: str) -> dict:
    return {"restId": rest_id, "withFocalTweet": False,
            **{k: False for k in RID_RELAY_FLAGS}}


def detail_variables(focal_id: str) -> dict:
    return {
        "focalTweetId": focal_id,
        "rankingMode": "Relevance",
        "referrer": "tweet",
        "withRuxInjections": False,
        "withFocalTweet": True,
        **{k: False for k in DETAIL_RELAY_FLAGS},
    }


# --- payload shaping ---------------------------------------------------------

_UNAVAILABLE_KINDS = {
    "Protected": ("protected", "protected account"),
    "Suspended": ("suspended", "suspended account"),
    "NsfwLoggedOut": ("sensitive", "sensitive content (login required)"),
    "NsfwViewerHasNoStatedAge": ("sensitive", "sensitive content (age restricted)"),
    "NsfwViewerIsUnderage": ("sensitive", "sensitive content (age restricted)"),
    "Blocked": ("blocked", "blocked"),
    "Bounced": ("rules_violation", "rules violation"),
    "BounceDeleted": ("rules_violation", "rules violation"),
    "ExclusiveTweet": ("subscribers_only", "subscribers only"),
    "PremiumTweet": ("subscribers_only", "subscribers only"),
}


def _obj(v):
    return v if isinstance(v, dict) else {}


def _arr(v):
    return v if isinstance(v, list) else []


def _str(v):
    return v if isinstance(v, str) else None


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _valid_id(v):
    """A payload-supplied post ID, or None. ASCII digits only:
    [0-9], not \\d or str.isdigit(), both of which accept Unicode
    digits. IDs end up in request paths and filesystem paths, so
    anything else (../ included) is rejected at the shaping boundary."""
    if isinstance(v, str) and re.fullmatch(r"[0-9]+", v):
        return v
    return None


def decode_entities(text: str) -> str:
    # GraphQL full_text carries HTML entities (&gt; and friends) where
    # the syndication payload mostly did not need decoding. html.unescape
    # covers the reference implementation's hand-rolled set and more.
    return htmlmod.unescape(text)


def _tombstone_failure(obj: dict) -> dict:
    tomb = _obj(obj.get("tombstone"))
    raw = _str(_obj(tomb.get("text")).get("text")) or _str(
        _obj(_obj(tomb.get("blurredMediaTombstone")).get("text")).get("text")
    )
    if raw:
        text = decode_entities(raw)
        if re.search(r"age-restricted", text, re.I):
            return _failure("sensitive", "sensitive content (age restricted)")
        return _failure("tombstone", text[:160])
    return _failure("reason_unknown", "reason unknown")


def _interstitial_reason(inter: dict) -> str:
    display = _str(inter.get("display_type"))
    if display:
        return f"visibility restricted ({display})"
    text = _str(_obj(inter.get("text")).get("text")) or _str(
        _obj(inter.get("notice")).get("text")
    )
    if text:
        return decode_entities(text)
    return "visibility restricted"


def _screen_name(obj: dict) -> str:
    user = _obj(_obj(_obj(obj.get("core")).get("user_results")).get("result"))
    return (
        _str(_obj(user.get("core")).get("screen_name"))
        or _str(_obj(user.get("legacy")).get("screen_name"))
        or ""
    )


def _add_link(out: list, seen: set, tco, url) -> None:
    if not isinstance(tco, str) or not isinstance(url, str):
        return
    if not tco.startswith("https://t.co/") or not url or tco in seen:
        return
    seen.add(tco)
    out.append({"tco": tco, "url": url})


def _links_of(obj: dict) -> list:
    out, seen = [], set()
    for raw in _arr(obj.get("url_entities")):
        u = _obj(raw)
        _add_link(out, seen, u.get("url"), u.get("expanded_url"))
    note = _obj(_obj(_obj(obj.get("note_tweet")).get("note_tweet_results")).get("result"))
    entity_set = _obj(note.get("entity_set"))
    for raw in _arr(entity_set.get("urls")):
        u = _obj(raw)
        _add_link(out, seen, u.get("url"), u.get("expanded_url"))
    for raw in _arr(entity_set.get("media")):
        m = _obj(raw)
        _add_link(out, seen, m.get("url"),
                  m.get("expanded_url") or m.get("media_url_https"))
    for raw in _arr(_obj(_obj(obj.get("legacy")).get("entities")).get("urls")):
        u = _obj(raw)
        _add_link(out, seen, u.get("url"), u.get("expanded_url"))
    return out


def _media_of(obj: dict, index_texts: list, links: list, seen: set) -> list:
    """Photo attachments as download descriptors; also registers the
    media t.co link for expansion. Only type "photo" entries are
    returned. Videos and animated GIFs are dropped here, at the
    shaping boundary, so they never reach the media download or the
    output at all: videos and GIFs are not supported."""
    out = []
    for raw in _arr(obj.get("media_entities2")):
        m = _obj(raw)
        media_url = _str(m.get("media_url_https"))
        expanded = _str(m.get("expanded_url"))
        url = expanded or media_url
        if not url:
            continue
        tco = _str(m.get("url"))
        indices = _arr(m.get("indices"))
        if not tco and len(indices) >= 2:
            start, end = _int(indices[0]), _int(indices[1])
            if start is not None and end is not None and end > start:
                for text in index_texts:
                    # Indices count code points; Python str slicing
                    # already counts code points.
                    sliced = text[start:end]
                    if re.fullmatch(r"https://t\.co/\w+", sliced):
                        tco = sliced
                        break
        if tco:
            _add_link(links, seen, tco, url)
        if m.get("type") != "photo" or not media_url:
            continue
        info = _obj(m.get("original_info"))
        out.append(
            {"url": media_url, "width": _int(info.get("width")),
             "height": _int(info.get("height"))}
        )
    return out


def _article_info(obj: dict):
    results = _obj(_obj(obj.get("article")).get("article_results"))
    art = _obj(results.get("result"))
    if not art:
        return None
    info = {
        "id": _valid_id(art.get("rest_id")) or _valid_id(results.get("id")),
        "title": _str(art.get("title")) or "",
        "preview": _str(art.get("preview_text")),
        "text": _str(art.get("plain_text")),
    }
    if not any(info.values()):
        return None
    return info


def _quote_of(obj: dict):
    wrap = _obj(obj.get("quoted_tweet_results"))
    if not wrap:
        return None
    wrapper_id = _valid_id(wrap.get("rest_id"))
    res = wrap.get("result")
    if not res:
        if wrapper_id:
            return {"id": wrapper_id, "author": "?", "favorite_count": None,
                    "text": "", "links": [], "media": [],
                    "unavailable": "reason unknown"}
        return None
    parsed = parse_result(res, wrapper_id)
    if parsed[0] == "unavailable":
        failure = parsed[1]
        qid = failure.get("id") or wrapper_id or ""
        if not qid:
            return None
        return {"id": qid, "author": _screen_name(_obj(res)) or "?",
                "favorite_count": None, "text": "", "links": [], "media": [],
                "unavailable": failure.get("detail") or failure["kind"]}
    tw = parsed[1]
    if not tw["id"]:
        return None
    return {
        "id": tw["id"],
        "author": tw["author"],
        "favorite_count": tw["favorite_count"],
        "text": tw["text"],
        "full_text": tw["full_text"],
        "is_note": tw["is_note"],
        "links": tw["links"],
        "media": tw["media"],
        "visibility": tw["visibility"],
        "empty_body": tw["empty_body"],
        "article": tw["article"],
    }


def _created_at(details: dict):
    ms = details.get("created_at_ms")
    if not isinstance(ms, (int, float)) or isinstance(ms, bool):
        return None
    try:
        dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{int(ms) % 1000:03d}Z"


def _tweet_from_obj(obj: dict, id_hint, visibility) -> dict:
    details = _obj(obj.get("details"))
    note = _obj(_obj(_obj(obj.get("note_tweet")).get("note_tweet_results")).get("result"))
    raw_note = _str(note.get("text"))
    full_text = decode_entities(raw_note) if raw_note else None
    raw_text = _str(details.get("full_text")) or _str(
        _obj(obj.get("legacy")).get("full_text")
    ) or ""
    text = decode_entities(raw_text)
    index_texts = [s for s in (raw_note, raw_text) if s]
    links = _links_of(obj)
    seen = {l["tco"] for l in links}
    media = _media_of(obj, index_texts, links, seen)
    counts = _obj(obj.get("counts"))
    article = _article_info(obj)
    quote = _quote_of(obj)
    return {
        "id": _valid_id(obj.get("rest_id")) or "",
        "author": _screen_name(obj),
        "created_at": _created_at(details),
        "favorite_count": _int(counts.get("favorite_count")),
        "reply_count": _int(counts.get("reply_count")),
        "text": text,
        "is_note": full_text is not None,
        "is_article": article is not None,
        "article_title": article["title"] if article else None,
        "article_preview": article["preview"] if article else None,
        "article": article,
        "full_text": full_text,
        "parent": _valid_id(_obj(obj.get("reply_to_results")).get("rest_id"))
        or _valid_id(_obj(obj.get("legacy")).get("in_reply_to_status_id_str")),
        "quotes": [quote] if quote else [],
        "links": links,
        "media": media,
        "visibility": visibility,
        "empty_body": not text and not full_text and not media and not article,
    }


def parse_result(result, id_hint=None):
    """Return ("tweet", post_dict) or ("unavailable", failure_dict).

    The failure dict carries the observed reason classification and,
    when known, the post id under "id" (internal; stripped before it
    reaches the --json error object)."""
    if not isinstance(result, dict):
        failure = _failure("reason_unknown", "reason unknown")
        failure["id"] = _valid_id(id_hint)
        return "unavailable", failure
    obj = result
    visibility = None
    for _guard in range(6):
        if obj.get("__typename") in ("TweetWithVisibilityResults", "TweetPreviewDisplay"):
            inter = _obj(obj.get("tweet_interstitial")) or _obj(
                obj.get("contextualTweetInterstitial")
            )
            if inter and not visibility:
                visibility = _interstitial_reason(inter)
            nxt = obj.get("tweet")
            if not isinstance(nxt, dict):
                break
            obj = nxt
            continue
        break
    typename = obj.get("__typename")
    if typename == "TweetUnavailable":
        kind, detail = _UNAVAILABLE_KINDS.get(
            obj.get("unavailable_reason"),
            ("reason_unknown", obj.get("unavailable_reason") or "reason unknown"),
        )
        failure = _failure(kind, detail)
        failure["id"] = _valid_id(obj.get("rest_id")) or _valid_id(id_hint)
        return "unavailable", failure
    if typename == "TweetTombstone":
        failure = _tombstone_failure(obj)
        failure["id"] = _valid_id(obj.get("rest_id")) or _valid_id(id_hint)
        return "unavailable", failure
    if typename and typename != "Tweet" and not (
        obj.get("details") or obj.get("core") or obj.get("legacy")
    ):
        failure = _failure("reason_unknown", "reason unknown")
        failure["id"] = _valid_id(obj.get("rest_id")) or _valid_id(id_hint)
        return "unavailable", failure
    return "tweet", _tweet_from_obj(obj, id_hint, visibility)


def parse_rid(data: dict, id_hint=None):
    container = _obj(_obj(data.get("data")).get("tweet_result_by_rest_id"))
    if not container:
        failure = _failure("reason_unknown", "reason unknown")
        failure["id"] = id_hint
        return "unavailable", failure
    pid = _valid_id(container.get("rest_id")) or _valid_id(id_hint)
    if not container.get("result"):
        # Deleted and nonexistent posts land here in the same shape;
        # the payload does not distinguish them.
        failure = _failure("reason_unknown", "reason unknown")
        failure["id"] = pid
        return "unavailable", failure
    kind, value = parse_result(container["result"], pid)
    if kind == "tweet" and (not value.get("id") or (id_hint and value["id"] != str(id_hint))):
        return "unavailable", _failure("identity_mismatch")
    return kind, value


def _id_hint_from_entry(entry_id):
    if not isinstance(entry_id, str):
        return None
    m = re.search(r"tweet-([0-9]+)$", entry_id) or re.search(r"([0-9]{15,})$", entry_id)
    return m.group(1) if m else None


def parse_detail(data: dict):
    """Return (focal_parsed_or_None, [parsed, ...]) for TweetDetail."""
    payload = _obj(data.get("data"))
    focal = None
    entries = []
    if not payload:
        return focal, entries
    container = _obj(payload.get("tweet_result_by_rest_id"))
    if container:
        pid = _valid_id(container.get("rest_id"))
        if container.get("result"):
            focal = parse_result(container["result"], pid)
        else:
            failure = _failure("reason_unknown", "reason unknown")
            failure["id"] = pid
            focal = ("unavailable", failure)
    seen = set()

    def push(result, entry_id=None):
        if result is None:
            return
        parsed = parse_result(result, _id_hint_from_entry(entry_id))
        pid = parsed[1]["id"] if parsed[0] == "tweet" else parsed[1].get("id")
        if pid:
            if pid in seen:
                return
            seen.add(pid)
        entries.append(parsed)

    tcv = _obj(payload.get("threaded_conversation_with_injections_v2"))
    for raw_ins in _arr(tcv.get("instructions")):
        ins = _obj(raw_ins)
        for raw_entry in _arr(ins.get("entries")):
            entry = _obj(raw_entry)
            content = _obj(entry.get("content"))
            ctype = content.get("__typename")
            if ctype == "TimelineTimelineItem":
                tr = _obj(_obj(content.get("itemContent")).get("tweet_results"))
                push(tr.get("result"), entry.get("entry_id"))
            elif ctype == "TimelineTimelineModule":
                for raw_item in _arr(content.get("items")):
                    item = _obj(raw_item)
                    tr = _obj(
                        _obj(_obj(item.get("item")).get("itemContent")).get(
                            "tweet_results"
                        )
                    )
                    push(tr.get("result"), item.get("entry_id"))
    return focal, entries


def expand_links(text: str, links: list) -> str:
    if not links:
        return text
    # Single pass: cascading str.replace would re-replace a t.co
    # string that appears inside an already-expanded URL. Longest
    # t.co first in the alternation so overlapping keys match whole.
    by_tco = {l["tco"]: l["url"] for l in links}
    pattern = re.compile(
        "|".join(re.escape(t) for t in sorted(by_tco, key=len, reverse=True))
    )
    return pattern.sub(lambda m: by_tco[m.group(0)], text)


# --- article full text -------------------------------------------------------
# ArticleByTweetId returns the article's content_state blocks and its
# entity_map. plain_text alone drops the markdown (code block)
# entities, so the body is rebuilt block by block like the old page
# path did, with markdown entities spliced in at their atomic
# positions, headings kept, and list items marked.


def article_body(article: dict):
    """Rebuild an article body from its content_state, or None."""
    cs = _obj(article.get("content_state"))
    blocks = _arr(cs.get("blocks"))
    if not blocks:
        return None
    entities = {}
    for raw in _arr(cs.get("entity_map")):
        entry = _obj(raw)
        if entry.get("key") is not None:
            entities[str(entry["key"])] = _obj(entry.get("value"))
    parts = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        btype = b.get("type") or "unstyled"
        text = b.get("text") or ""
        if btype == "atomic":
            for rng in _arr(b.get("entity_ranges")):
                entity = entities.get(str(_obj(rng).get("key"))) or {}
                data = _obj(entity.get("data"))
                markdown = _str(data.get("markdown"))
                if markdown and markdown.strip():
                    parts.append(markdown.strip())
            continue
        if not text.strip():
            continue
        if btype.startswith("header"):
            parts.append(f"## {text}")
        elif btype == "unordered-list-item":
            parts.append(f"- {text}")
        elif btype == "ordered-list-item":
            parts.append(text)
        elif btype == "blockquote":
            parts.append(f"> {text}")
        else:
            parts.append(text)
    if not parts:
        return None
    return "\n\n".join(parts)


def fetch_article(post_id: str, seed_id: str):
    """Return (title, body) for an article post, or raise GqlFailure."""
    data = gql("ArticleByTweetId", {"restId": post_id}, seed_id)
    container = _obj(_obj(data.get("data")).get("tweet_result_by_rest_id"))
    obj = container.get("result")
    if not isinstance(obj, dict):
        raise GqlFailure(_failure("reason_unknown", "no article body"))
    for _guard in range(6):
        if obj.get("__typename") in ("TweetWithVisibilityResults", "TweetPreviewDisplay"):
            nxt = obj.get("tweet")
            if not isinstance(nxt, dict):
                break
            obj = nxt
            continue
        break
    art = _obj(_obj(_obj(obj.get("article")).get("article_results")).get("result"))
    if not art:
        raise GqlFailure(_failure("reason_unknown", "no article body"))
    body = article_body(art)
    if not body:
        body = _str(art.get("plain_text"))
    if not body:
        raise GqlFailure(_failure("reason_unknown", "no article body"))
    return _str(art.get("title")), body


# --- thread assembly ---------------------------------------------------------


class Unavailable(Exception):
    """The start post could not be fetched; carries the failure dict."""

    def __init__(self, failure):
        super().__init__("start post unavailable")
        self.failure = {k: v for k, v in failure.items() if k != "id"}


def failure_suffix(failure: dict) -> str:
    kind = failure.get("kind")
    detail = failure.get("detail")
    if kind and kind.startswith("http_"):
        return f" (reason: http {failure.get('status')})"
    if detail:
        return f" (reason: {detail})"
    return " (reason: transport error)"


class Thread:
    def __init__(self, start_id: str):
        self.start_id = start_id
        self.posts = []
        self.ancestors = []
        self.replies = []
        self.quoted = []
        self.excluded = 0
        self.incomplete = []
        self.uncompleted_longform = 0
        self.media_notes = []


def build(start_id: str) -> Thread:
    t0 = time.time()
    t = Thread(start_id)
    note_seen = set()

    def add_note(line: str) -> None:
        if line not in note_seen:
            note_seen.add(line)
            t.incomplete.append(line)

    memo = {}

    def get_tweet(post_id: str):
        if post_id not in memo:
            try:
                data = gql("TweetResultByRestId", rid_variables(post_id), start_id)
                memo[post_id] = parse_rid(data, post_id)
            except GqlFailure as e:
                failure = dict(e.failure)
                failure["id"] = post_id
                memo[post_id] = ("unavailable", failure)
        return memo[post_id]

    # Feature 1, up: walk to the root.
    walked = []
    seen_walk = set()
    cur = start_id
    parent_stop = None
    while cur and cur not in seen_walk and len(walked) < PARENT_CAP:
        seen_walk.add(cur)
        kind, value = get_tweet(cur)
        if kind != "tweet" or not value["id"]:
            if not walked and cur == start_id:
                raise Unavailable(value)
            t.excluded += 1
            parent_stop = (cur, value)
            break
        if cur == start_id and value["empty_body"]:
            raise Unavailable(_failure("empty_body", "empty body"))
        walked.append(value)
        cur = value["parent"]
    if cur and len(walked) >= PARENT_CAP and cur not in seen_walk:
        add_note(f"parent walk stopped at limit {PARENT_CAP}")
    if parent_stop:
        pid, failure = parent_stop
        add_note(
            f"parent {pid} unavailable "
            f"({failure.get('detail') or failure['kind']})"
        )
    if not walked:
        raise Unavailable(_failure("transport_error", "transport error"))
    walked.sort(key=lambda p: id_cmp_key(p["id"]))
    root_author = walked[0]["author"]
    post_map, ancestor_map, reply_map = {}, {}, {}
    for tw in walked:
        if tw["author"] == root_author:
            post_map[tw["id"]] = tw
        else:
            ancestor_map[tw["id"]] = tw
    root_candidates, other_candidates = {}, {}
    dlog(
        f"up-walk: start={start_id} posts={len(post_map)} walked={len(walked)} "
        f"root={walked[0]['id']} author=@{root_author} excluded={t.excluded}"
    )

    def refresh_closure() -> None:
        changed = True
        while changed:
            changed = False
            for pid, tw in root_candidates.items():
                if pid in post_map or pid in ancestor_map:
                    continue
                parent = tw["parent"]
                connected = pid == start_id or (
                    parent is not None
                    and (parent in post_map or parent in ancestor_map)
                )
                if not connected:
                    connected = any(p["parent"] == pid for p in post_map.values())
                if connected:
                    post_map[pid] = tw
                    changed = True
            for pid, tw in other_candidates.items():
                if pid in reply_map or pid in post_map or pid in ancestor_map:
                    continue
                parent = tw["parent"]
                if parent is not None and (
                    parent in post_map or parent in ancestor_map or parent in reply_map
                ):
                    reply_map[pid] = tw
                    changed = True

    def add_detail_tweet(parsed) -> None:
        kind, value = parsed
        if kind != "tweet":
            t.excluded += 1
            if value.get("id"):
                add_note(
                    f"post {value['id']} unavailable "
                    f"({value.get('detail') or value['kind']})"
                )
            return
        tw = value
        if not tw["id"]:
            return
        if tw["author"] == root_author:
            if tw["id"] not in post_map and tw["id"] not in ancestor_map:
                root_candidates[tw["id"]] = tw
        elif (
            tw["id"] not in post_map
            and tw["id"] not in ancestor_map
            and tw["id"] not in reply_map
        ):
            other_candidates[tw["id"]] = tw

    def direct_child_counts() -> dict:
        counts = {}
        for tw in list(post_map.values()) + list(ancestor_map.values()) + list(
            reply_map.values()
        ):
            if tw["parent"]:
                counts[tw["parent"]] = counts.get(tw["parent"], 0) + 1
        return counts

    def sorted_posts():
        return sorted(post_map.values(), key=lambda p: id_cmp_key(p["id"]))

    def sorted_replies():
        return sorted(reply_map.values(), key=lambda p: id_cmp_key(p["id"]))

    # Feature 1, down + Feature 2: TweetDetail enumeration. The newest
    # body post is focused first (self-chain continuation), then any
    # post or reply whose reply_count exceeds the replies enumerated
    # so far (nested replies), up to the call cap.
    focused = set()
    detail_failures = []
    detail_calls = 0

    def focus_detail(post_id: str) -> None:
        nonlocal detail_calls
        if post_id in focused:
            return
        focused.add(post_id)
        if detail_calls >= DETAIL_CALL_CAP:
            return
        detail_calls += 1
        try:
            data = gql("TweetDetail", detail_variables(post_id), start_id)
        except GqlFailure as e:
            detail_failures.append((post_id, e.failure))
            dlog(f"detail fail: id={post_id} reason={e.failure}")
            return
        focal, entries = parse_detail(data)
        if focal:
            add_detail_tweet(focal)
        for entry in entries:
            add_detail_tweet(entry)
        refresh_closure()
        dlog(
            f"detail done: focal={post_id} entries={len(entries)} "
            f"posts={len(post_map)} replies={len(reply_map)} calls={detail_calls}"
        )

    def next_detail_target():
        counts = direct_child_counts()
        posts = sorted_posts()
        if posts and posts[-1]["id"] not in focused:
            return posts[-1]["id"]
        for tw in posts:
            if tw["id"] in focused:
                continue
            if tw["reply_count"] is not None and counts.get(tw["id"], 0) < tw["reply_count"]:
                return tw["id"]
        for tw in sorted_replies():
            if tw["id"] in focused:
                continue
            if tw["reply_count"] is not None and counts.get(tw["id"], 0) < tw["reply_count"]:
                return tw["id"]
        return None

    initial_ids = []
    for pid in (start_id, walked[0]["id"], sorted_posts()[-1]["id"] if post_map else None):
        if pid and pid not in initial_ids:
            initial_ids.append(pid)
    for pid in initial_ids:
        if detail_calls >= DETAIL_CALL_CAP:
            break
        focus_detail(pid)
    while detail_calls < DETAIL_CALL_CAP:
        refresh_closure()
        nxt = next_detail_target()
        if not nxt:
            break
        focus_detail(nxt)
    refresh_closure()

    t.posts = sorted_posts()
    t.ancestors = sorted(ancestor_map.values(), key=lambda p: id_cmp_key(p["id"]))
    t.replies = sorted_replies()

    # Incompleteness accounting: caps, failures, chain gaps, and
    # reply_count vs enumerated mismatches are named, not hidden.
    counts = direct_child_counts()
    skipped_posts, skipped_replies = [], []
    if t.posts and t.posts[-1]["id"] not in focused:
        skipped_posts.append(t.posts[-1]["id"])
    for tw in t.posts:
        if tw["id"] in focused:
            continue
        if tw["reply_count"] is not None and counts.get(tw["id"], 0) < tw["reply_count"]:
            if tw["id"] not in skipped_posts:
                skipped_posts.append(tw["id"])
    for tw in t.replies:
        if tw["id"] in focused:
            continue
        if tw["reply_count"] is not None and counts.get(tw["id"], 0) < tw["reply_count"]:
            skipped_replies.append(tw["id"])
    if skipped_replies:
        add_note(
            f"nested replies: not expanded for {', '.join(skipped_replies)} "
            f"(TweetDetail limit {DETAIL_CALL_CAP})"
        )
    if skipped_posts:
        add_note(
            f"replies incomplete: TweetDetail not called for "
            f"{', '.join(skipped_posts)} (limit {DETAIL_CALL_CAP})"
        )
    for pid, failure in detail_failures:
        add_note(
            f"TweetDetail failed for {pid} "
            f"({failure.get('detail') or failure['kind']})"
        )
    for p in t.posts:
        if p["parent"] and p["parent"] not in post_map and p["parent"] not in ancestor_map:
            add_note(f"self-chain: post {p['id']} has missing parent {p['parent']}")
    for tw in t.posts + t.replies:
        if tw["reply_count"] is None:
            continue
        got = counts.get(tw["id"], 0)
        if got >= tw["reply_count"]:
            continue
        kind = "nested replies" if tw["id"] in reply_map else "replies"
        add_note(f"{kind} to {tw['id']}: reply_count={tw['reply_count']}, enumerated={got}")

    # Feature 3: follow quotes until no new quote appears.
    post_ids = {p["id"] for p in t.posts}
    quoted, quote_ids = [], set()

    def add_quote(q, quote_of):
        if not q or not q["id"] or q["id"] in post_ids or q["id"] in quote_ids:
            return
        quote_ids.add(q["id"])
        quoted.append({**q, "quote_of": quote_of})

    for p in t.posts:
        for q in p["quotes"]:
            add_quote(q, p["id"])
    i = 0
    refetched = 0
    while i < len(quoted):
        entry = quoted[i]
        i += 1
        if refetched >= QUOTE_REFETCH_CAP:
            # Beyond the cap quotes keep their embedded text; nested
            # quotes past this point are not discovered either.
            add_note(
                f"quote refetch stopped at limit {QUOTE_REFETCH_CAP}; "
                "remaining quotes keep embedded text"
            )
            break
        refetched += 1
        kind, value = get_tweet(entry["id"])
        if kind == "unavailable":
            if not entry.get("unavailable"):
                entry["unavailable"] = value.get("detail") or value["kind"]
            t.excluded += 1
            dlog(f"quote unavailable: id={entry['id']} reason={value}")
            continue
        tw = value
        entry["author"] = tw["author"] or entry["author"]
        if tw["full_text"] or tw["text"]:
            entry["text"] = tw["text"]
            entry["full_text"] = tw["full_text"]
            entry["is_note"] = tw["is_note"]
        if tw["links"]:
            entry["links"] = tw["links"]
        if tw["media"]:
            entry["media"] = tw["media"]
        if tw["favorite_count"] is not None:
            entry["favorite_count"] = tw["favorite_count"]
        if tw["visibility"]:
            entry["visibility"] = tw["visibility"]
        if tw["article"]:
            entry["article"] = tw["article"]
        entry["empty_body"] = tw["empty_body"]
        if tw["empty_body"] and not entry.get("unavailable"):
            entry["unavailable"] = "empty body"
        for nested in tw["quotes"]:
            add_quote(nested, entry["id"])
    t.quoted = quoted
    dlog(f"quoted walk: quoted={len(quoted)}")

    # Feature 4: Article full text for body posts. Note full text
    # already arrives in the payload; Articles need ArticleByTweetId.
    article_calls = 0
    for p in t.posts:
        if not p["is_article"] or p["full_text"]:
            continue
        if article_calls >= ARTICLE_CALL_CAP:
            t.uncompleted_longform += 1
            add_note(
                f"article {p['id']}: full text not fetched "
                f"(limit {ARTICLE_CALL_CAP})"
            )
            continue
        article_calls += 1
        try:
            title, body = fetch_article(p["id"], start_id)
        except GqlFailure as e:
            t.uncompleted_longform += 1
            add_note(
                f"article {p['id']}: full text unavailable "
                f"({e.failure.get('detail') or e.failure['kind']})"
            )
            continue
        if title:
            p["article_title"] = title
        if title and title not in body:
            body = f"# {title}\n\n{body}"
        p["full_text"] = body
        dlog(f"article completed: {p['id']} -> {len(body)} chars")

    dlog(f"build total: ms={int((time.time() - t0) * 1000)}")
    return t


# --- media download (opt-in, --media) ----------------------------------------
# Photos only: videos and animated GIFs never reach this code (_media_of
# drops them). Downloads are the small variant; each JSON record also
# carries the medium URL so the reader can escalate on its own. Files land
# under MEDIA_DIR/<post id>/ and an existing file is reused, not refetched.


def _media_path(post_id: str, index: int, url: str) -> str:
    ext = os.path.splitext(urlparse(url).path)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    # post_id comes from the payload; only an ASCII-digit ID may name
    # the directory, so the path cannot escape MEDIA_DIR.
    safe_id = _valid_id(post_id) or "unknown"
    return os.path.join(MEDIA_DIR, safe_id, f"{index}-{MEDIA_VARIANT}{ext}")


def _fav_suffix(p: dict) -> str:
    n = p.get("favorite_count")
    return f" · fav {n}" if isinstance(n, int) else ""


def _media_line(f: dict) -> str:
    dims = f"{f['width']}x{f['height']}" if f.get("width") and f.get("height") else ""
    return f"[media] photo {dims} -> {f['path']}".replace("  ", " ")


# --- rendering ---------------------------------------------------------------


def post_text(p: dict) -> str:
    return expand_links(p.get("full_text") or p["text"], p["links"])


def _flat(text: str) -> str:
    return text.replace("\n", " ")


def render(t: Thread) -> str:
    head = (
        f"[x-thread] @{t.posts[0]['author']} / {len(t.posts)} posts / "
        f"root={t.posts[0]['id']} / start={t.start_id}"
    )
    lines = [head]
    for i, p in enumerate(t.posts):
        lines += ["", f"{i + 1}. {p['id']} · {p.get('created_at') or '?'}{_fav_suffix(p)}", post_text(p)]
        if p.get("visibility"):
            lines.append(f"visibility: {p['visibility']}")
        for f in p.get("media_files") or []:
            lines.append(_media_line(f))
    if t.quoted:
        lines += ["", f"[x-thread] quoted by the thread ({len(t.quoted)}):"]
        for q in t.quoted:
            lines.append(f"- {q['id']} · @{q['author']} · quoted by {q['quote_of']}{_fav_suffix(q)}")
            qtext = expand_links(q.get("full_text") or q["text"], q["links"])
            if qtext:
                lines.append(f"  {_flat(qtext)}")
            if q.get("unavailable"):
                lines.append(f"  unavailable: {q['unavailable']}")
            elif not qtext:
                lines.append("  unavailable: reason unknown")
            if q.get("visibility"):
                lines.append(f"  visibility: {q['visibility']}")
            for f in q.get("media_files") or []:
                lines.append(f"  {_media_line(f)}")
    if t.ancestors:
        lines += [
            "",
            f"[x-thread] start path between the start post and the root, "
            f"by other authors ({len(t.ancestors)}):",
        ]
        for p in t.ancestors:
            lines.append(f"- {p['id']} · @{p['author']} · {p.get('created_at') or '?'}{_fav_suffix(p)} → {p['parent'] or '-'}")
            lines.append(f"  {_flat(post_text(p))}")
            for f in p.get("media_files") or []:
                lines.append(f"  {_media_line(f)}")
    if t.replies:
        lines += ["", f"[x-thread] replies by others ({len(t.replies)}):"]
        for p in t.replies:
            lines.append(f"- {p['id']} · @{p['author']} · {p.get('created_at') or '?'} → {p['parent']}")
            lines.append(f"  {_flat(post_text(p))}")
    notes = list(t.incomplete)
    if t.uncompleted_longform:
        notes.append(
            f"{t.uncompleted_longform} long-form post(s) could not be completed, "
            "so their text may be truncated."
        )
    notes += t.media_notes
    if notes:
        lines += ["", "[x-thread] notes:"]
        lines += [f"- {n}" for n in notes]
    return "\n".join(lines)


def to_json(t: Thread) -> dict:
    def shape(p, fav=True):
        d = {
            "id": p["id"],
            "author": p["author"],
            "created_at": p.get("created_at"),
            "text": post_text(p),
            "is_note": p["is_note"],
            "is_article": p.get("is_article", False),
            "article_title": p.get("article_title"),
            "note_completed": bool(p.get("full_text")),
            "parent": p["parent"],
            "url": f"https://x.com/{p['author']}/status/{p['id']}",
        }
        if fav and isinstance(p.get("favorite_count"), int):
            d["favorite_count"] = p["favorite_count"]
        if isinstance(p.get("reply_count"), int):
            d["reply_count"] = p["reply_count"]
        if p.get("visibility"):
            d["visibility"] = p["visibility"]
        if p.get("media_files"):
            d["media"] = p["media_files"]
        return d

    def _shape_quoted(q):
        d = {
            "id": q["id"],
            "author": q["author"],
            "text": expand_links(q.get("full_text") or q["text"], q["links"]),
            "quote_of": q["quote_of"],
            "url": f"https://x.com/{q['author']}/status/{q['id']}",
        }
        if isinstance(q.get("favorite_count"), int):
            d["favorite_count"] = q["favorite_count"]
        if q.get("unavailable"):
            d["unavailable"] = q["unavailable"]
        if q.get("media_files"):
            d["media"] = q["media_files"]
        return d

    # chain_ok: every body post after the first names a parent that
    # is present in the body or on the start path. A self-chain gap
    # (missing parent) makes it false; reply enumeration gaps do not
    # (they are reported in diagnostics.incomplete instead).
    present = {p["id"] for p in t.posts} | {p["id"] for p in t.ancestors}
    chain_ok = all(
        i == 0 or p["parent"] in present for i, p in enumerate(t.posts)
    )
    return {
        "start_id": t.start_id,
        "root_id": t.posts[0]["id"] if t.posts else None,
        "author": t.posts[0]["author"] if t.posts else None,
        "posts": [shape(p) for p in t.posts],
        "ancestors": [shape(p) for p in t.ancestors],
        "replies": [shape(p, fav=False) for p in t.replies],
        "quoted": [_shape_quoted(q) for q in t.quoted],
        "excluded": t.excluded,
        "diagnostics": {
            "chain_ok": chain_ok,
            "start_included": any(
                p["id"] == t.start_id for p in t.posts + t.ancestors + t.replies
            ),
            "notes_completed": sum(1 for p in t.posts if p.get("full_text")),
            "tco_remaining": len(re.findall(r"https://t\.co/\w+", render(t))),
            "incomplete": list(t.incomplete),
            "uncompleted_longform": t.uncompleted_longform,
        },
    }
