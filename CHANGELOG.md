# Changelog

## 0.4.0
- Narrow scope to supplied public X posts and authorized Obsidian capture; remove general discovery CLI.
- Extract provider-reported article body from ordered FxTwitter blocks before invoking additional retrieval; retain explicit verification status.

## 0.3.0
- Add pinned, MIT-derived Muse-tan adapter for public Articles, threads and quote chains (on demand only).
- Keep FxTwitter as the ordinary single-post path. Bound requests, omit replies unless requested, report missing data and photo-only manifests. Disable alternate transport and retry on denial; preserve account requirements and strict cache.

## 0.2.0
- Add anonymous Keenable public X search and exact-post fetch, with no API key or paid endpoint.
- Keep FxTwitter as primary exact-post fallback, limit discovery to three compact X leads; do not cache unverified media.
- Preserve zero required and two optional free accounts. Fail closed on identity mismatch, login-only pages, denial or rate limit.

## 0.1.0
- Add keyless FxTwitter public JSON fallback with strict identity and media-link verification.
- Preserve free-first routing, no retries on refusal, and verified-cache requirements.
- Add CLI version, source documentation and offline parser/identity/error tests.
- Four API probes and one real command succeeded; media links are not interpreted media.
