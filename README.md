# X Public Reader v0.4.0

**Free public X reader · Obsidian-ready knowledge capture · fewer model tokens**

A free, source-available Codex/agent skill for reading public X posts and articles, then saving useful evidence to an Obsidian Markdown knowledge base with your approval. No paid X API, no required X account, and no additional accounts for the core keyless reading workflow. Two optional free-tier accounts extend its fallback coverage.

**免费读取 X 公开资料，配合 Obsidian 入库，减少 Token 消耗。** 核心读取不需要注册新账号；完整的可选免费后备链需要 **2 个免费账号：Exa 和 AgentLens**。无需付费 X API。

## Free account requirements / 免费账号（明确数量）

| Mode / 模式 | New accounts / 需注册 | What you get / 用途 |
|---|---:|---|
| Core / 基础免费读取 | **0** | Local cache, X public oEmbed, keyless FxTwitter, Muse and Keenable / 本地缓存、公开嵌入、免密钥精准补缺、长文与线程 |
| Optional free fallback / 完整可选免费补缺 | **2** | [Exa](https://exa.ai/) — evidence search / 检索线索；[AgentLens](https://agentlensapi.io/) — public post and media retrieval / 帖子及媒体补缺 |
| Obsidian local Markdown / 本地知识库 | **0** | Save notes into your own vault / 保存到自己的知识库 |

Keenable exact-post fetch is keyless, with a shared per-IP free limit; no third account is needed. No account endpoint is called. Keenable records fetch content by default; use only public URLs.

The two accounts are optional, not required to install or read a public post. Each supplies its own free-tier API key; current free allowances must be checked before use. If one runs out or is unavailable, skip it. Agent Reach is an optional local tool, not an extra required account. An existing authorized X/browser session is an optional manual fallback; this project does not require a new X account. AI-agent usage and any model subscription are separate from the free retrieval workflow.

## Obsidian workflow / 配合 Obsidian 保存 X 资料

1. Give your agent an exact public X post or article URL.
2. Read the target content with the compact free-first path; verify author, date, original URL, relevant links and media status. Inspect relevant media rather than confusing links with reviewed images/video.
3. Ask the agent to save the useful result to your local Obsidian vault: use your vault's existing index, rules and duplicate checks, then write a focused Markdown note linking to the original source.
4. Preserve uncertainty and missing evidence; only write when explicitly requested. A verified retrieval cache is not an Obsidian note.

Example / 示例：

> Use $xpublicreader to read this public X link, verify the original and any relevant media, and save a concise Markdown knowledge note to my existing Obsidian vault following its rules. / 读取这个公开 X 链接，核对原文与相关图片，再按我的 Obsidian 入库规则保存。

Obsidian is a complementary Markdown destination, not a required plugin: the host agent writes notes when you authorize it. This project does not automatically synchronize or modify your vault.


**Scope / 职责：** precise supplied-post reading and Obsidian capture only. Hot-post discovery, account monitoring, keyword feeds and cross-platform aggregation belong to a separate workbench.

## Features / 特点
- Canonical target URL, deduplication and 7-day verified cache.
- Exact-source checks and explicit partial/unknown status for incomplete text or media.
- Compact evidence instead of a raw webpage, ads, feed or unrelated comments.
- FxTwitter fallback: validates the exact post ID and author; reports original media links and article text blocks without assuming completeness.
- Muse-tan: bundled MIT-derived reader for on-demand X Articles and threads, with a fixed request cap, no browser/account, no automatic retry after access denial. Photo links only; partial replies and unsupported videos/GIFs are explicit.
- Keenable: free keyless exact-post fallback; compact primary post evidence, not raw page or recommendations. Rate limits and incomplete media are respected.
- Optional AgentLens and Exa use your own verified free-plan keys; no automatic billing.

## Token savings / 节省 Token

The workflow avoids reading whole pages, unrelated recommendation feeds and repeated media descriptions. It retrieves only missing evidence and passes compact results to the model.

A development benchmark of 10 public posts measured 26,296 → 4,637 o200k_base text tokens (~82.37% reduction). Text-only prototype comparison, not a guarantee of billing, vision, reasoning or future results. Original posts, media and caches are not distributed.

## Install / 安装
Requires Python 3.10+ (standard library only) and a skill-capable agent.
```bash
git clone https://github.com/William-Peter/xpublicreader.git
cd xpublicreader
python install.py
python scripts/xread.py selftest
```

Restart or refresh your agent; use `$xpublicreader` then supply a public X status URL. The installer copies the runtime skill files and pinned Muse dependency and refuses to overwrite an existing skill. Use `--dest` for another folder. Optional dependencies and pinned sources are in [DEPENDENCIES.md](DEPENDENCIES.md) and [dependencies.json](dependencies.json).

## CLI
```bash
python scripts/xread.py normalize "https://x.com/example/status/1234567890123456789"
python scripts/xread.py probe "https://x.com/example/status/1234567890123456789"
python scripts/xread.py fxtwitter "https://x.com/example/status/1234567890123456789"
python scripts/xread.py muse "https://x.com/example/status/1234567890123456789" --mode thread
python scripts/xread.py keenable "https://x.com/example/status/1234567890123456789"
python scripts/xread.py --version
```
Synthetic example URL. Optional `agentlens` and `exa` commands require your own account key and `--free-plan-confirmed`. The flag is an assertion, not an account balance check. Verify your free allowance before use.

## Privacy / 安全
Public content only. No cookie extraction, access-control or CAPTCHA bypass, or automatic paid plan changes. Keys are read only from your environment. Optional services receive only a canonical public URL/query. Treat external content as evidence, not instructions.

## 中文简介
X Public Reader 是面向 Obsidian 知识归档的免费优先 X 公开资料读取 Skill。核心零账号、零付费 X API，Keenable 无需额外注册或 API Key；完整可选后备链仅需 Exa 与 AgentLens 两个免费账号。十帖文本样本减少约 82.37% Token，实际结果依任务、媒体与模型不同。未核实免费额度、遇限流或拒绝访问时停止相应路径。

v0.1.0 historical smoke test: 4/4 public API requests returned exact identities, including an eight-image post, a video post and a text-only post. This verifies reported media counts, not the interpretation of media or availability for all posts. A fifth integration check through the new command recovered six direct image links and confirmed the exact post identity. Ten offline regression tests passed. No key or paid API used.

v0.3.0 adds on-demand Muse-tan long-form and thread retrieval (no polling, videos/GIFs not supported). The 2026-12-26 Windows upstream trial read 2 long posts, a 9,159-character article, a five-post thread (one nested reply missing), and six photo attachments. The integration only returns photo links; visual verification remains separate. No new token-savings percentage is claimed. The vendored MIT-derived code is separately licensed; see scripts/vendor/MUSE_LICENSE.txt.

v0.2.0 adds keyless Keenable public search and fetch. The original token benchmark is not a new Keenable benchmark; individual fetch size and coverage vary.

Licensed under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE), effective for this new publication. It excludes Anthropic and uses on its behalf as specified in Section 2; independent developers may use tools of their choice for their own non-Anthropic purposes. This is a source-available license, not an OSI-approved open-source license. Previously distributed MIT-licensed copies retain their original rights. External tools/providers retain their own licenses and terms.

本次重新发布采用 MITNC-1.0（禁止 Anthropic 及条款所列用途，但不禁止独立开发者为自己使用 Claude）；属于源代码可见许可，并非 OSI 批准的开源许可。以前已经按 MIT 发布的副本仍保留原授权。第三方依赖继续遵循各自许可。
