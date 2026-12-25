# Dependencies / 依赖
Core: Python 3.10+ standard library; no pip packages. The agent supplies available authorized web search, OCR, vision and video tools.

| Component | Required | Source |
|---|---|---|
| Python | Yes | 3.10+ (PSF) |
| X oEmbed | Network for probe | https://publish.x.com/oembed |
| FxTwitter / FxEmbed public API | Optional keyless fallback | https://github.com/FxEmbed/FxEmbed/wiki/Status-Fetch-API |
| Muse-tan X reader | Optional on-demand built-in, stdlib only | https://github.com/nyanshiba/muse-tan (MIT; pinned upstream blob 37a243ffa72e99953ee9d5908c984633b89f419a; patched for bounded normal access) |
| Keenable public search/fetch | Optional keyless, no package | https://docs.keenable.ai/ |
| AgentLens API | Optional | https://agentlensapi.io/docs |
| Exa API | Optional | https://exa.ai/docs |
| Agent Reach | Optional cross-platform search | pinned 1.6.3 official wheel (MIT) |
| AgentLens Social Connector | Optional independent skill | pinned upstream commit (MIT, Wiphox LLC); not required by built-in adapter |

## Account requirements / 账号数量

- **0 new accounts** for the core workflow (X public oEmbed, FxTwitter, Muse-tan, Keenable public endpoints, cache) and local Obsidian Markdown notes.
- **2 optional free-tier accounts** for both API fallbacks: **Exa** ([register](https://exa.ai/)) and **AgentLens** ([register](https://agentlensapi.io/)). Obtain one API key from each only if you choose to use the service. Free allowances vary and must be verified before use.
- Agent Reach is optional and does not add a required account. No paid X API is required; the host AI agent may have its own access or usage limits.

The optional APIs use `AGENT_LENS_API_KEY` and `EXA_API_KEY`. Set your own values in a protected environment or secret store. Never commit them. Verify the current free-plan balance before calling optional services. Core operations require no key.

`python install.py --with-agent-reach` verifies the official wheel SHA-256 then uses an existing uv installation to resolve and install its declared dependencies. Omit if already installed. AgentLens API adapter is built in; no external package is required. To install upstream Social Connector separately, consult its pinned source in dependencies.json. Third-party browser binaries and account-specific configuration are not vendored.
