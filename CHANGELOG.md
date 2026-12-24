# Changelog

## 0.2.0
- Add anonymous Keenable public X search and exact-post fetch, with no API key or paid endpoint.
- Keep FxTwitter as primary exact-post fallback, limit discovery to three compact X leads; do not cache unverified media.
- Preserve zero required and two optional free accounts. Fail closed on identity mismatch, login-only pages, denial or rate limit.

## 0.1.0
- Add keyless FxTwitter public JSON fallback with strict identity and media-link verification.
- Preserve free-first routing, no retries on refusal, and verified-cache requirements.
- Add CLI version, source documentation and offline parser/identity/error tests.
- Four API probes and one real command succeeded; media links are not interpreted media.
