# 读取证据与轻量输出

## 可复核来源
- X 官方公开嵌入（无需付费）：https://publish.x.com/oembed（旧 publish.twitter.com 已 301 至该域） 。长帖经常截断；返回 HTML 不是媒体清单。
- FxTwitter (FxEmbed): https://github.com/FxEmbed/FxEmbed/wiki/Status-Fetch-API；公开 JSON、无需密钥，`fxtwitter` 命令先验证目标 ID 和作者，仅返回紧凑正文及原媒体链接；引用、文章需单独核查。遇拒绝、限流或网络失败立即停用该路径；不自动重试、切换代理或缓存未核验结果。
- Teapawt、Sotwe、XTI 是公开检索索引的备选来源；公开搜索可能有旧快照或转载，先匹配确切帖子 ID 或独特正文，不能把个人主页其他帖子当目标。
- Agent Reach 是可选的公开关键词检索工具；不自动添加实验 Twitter 渠道，不复制账号会话。
- AgentLens Basic: https://agentlensapi.io/pricing；固定 POST https://agentlensapi.io/api/v1/fetch，使用受保护的 AGENT_LENS_API_KEY，仅发送规范化公有帖子 URL，不跟随带认证的重定向。不读或展示密钥，不在聊天/命令行参数中粘贴。官方 Skill: https://github.com/inkad-code/AgentLens-Social-Connector 。使用前查免费计划和余量；它可能只返回部分媒体，按实际响应评价。
- 只在确有需要且用户允许操作浏览器时打开其已登录 X 网页；禁止 X 官方付费 API 路线。官方项目主页用于核实技术声明，不扩大搜索。

- 可选 Exa: https://exa.ai/docs；固定 POST https://api.exa.ai/search，使用 `EXA_API_KEY`，Lite 搜索最多 3 条结果；免费额度已确认才调用。返回仅为检索线索，不代表正文或媒体完整。

- Keenable: https://docs.keenable.ai/ （[定价](https://keenable.ai/pricing)、[隐私](https://docs.keenable.ai/data-privacy)）。仅调用匿名 `POST https://api.keenable.ai/v1/fetch/public` 和 `/v1/search/public`；不读 KEENABLE_API_KEY，不发送账户凭证。免费共享每 IP 每小时 1000 次（可能变更）；无账号，无自动付费。搜索仅返回最多三条精简候选，抓取只抽目标帖主正文和真实媒体候选，过滤头像、登录界面和评论。若结果不匹配、拒绝、超时、限流、返回结构不完整，停止该路径。匿名抓取可能不支持所有网站；图片链接不等于实际看图、视频和引用帖另行核验。服务默认记录查询、URL 和结果，勿发送私密内容。

- Muse-tan：https://github.com/nyanshiba/muse-tan 。公开访客 GraphQL，不使用用户凭证；单帖只查指定 ID，线程返回正文、引用、祖先链，回复正文仅明确要求时输出。最多单帖4／线程18次请求，正常系统网络，拒绝或限流立即停止；不启用原项目的直连模式、token 刷新重试或 JS queryId 刷新。接口未正式文档化，可能变化。只提供照片链接，不证明图片已查看；视频、GIF 和文章附件需单独核验。不得用于批量采集或轮询。

## 记录格式
只有当精确来源正文已核对且媒体完整性已确认，才通过本地缓存记录。先将以下结构写到一次性 JSON 文件：
```json
{
  "id": "1234567890123456789",
  "author": "example",
  "source": "https://x.com/example/status/1234567890123456789",
  "source_match": true,
  "text": "从确切来源读取的完整正文",
  "text_status": "verified",
  "media_status": "verified",
  "media_count": 1,
  "media": [{"type":"photo","url":"https://pbs.twimg.com/media/EXAMPLE.jpg","obtained":true,"interpreted":true}],
  "links": []
}
```
无附图且已确认，使用 `media_status: "none_confirmed"`、`media_count: 0`、空 media。发现视频但未看完、媒体短链未取得原媒体、仅有嵌入或未经验证的转载，使用 `partial` 或 `unknown`，不要提交为完整记录。若仅回答一般摘要，不必写缓存。记录命令：`python scripts/xread.py record "<原链接>" --input <JSON文件>`。默认缓存 7 天，仅存确定的公共资料。不写入知识库。用户提出删除此缓存时才删除指定文件。
