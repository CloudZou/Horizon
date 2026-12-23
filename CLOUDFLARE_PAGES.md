# 部署到 Cloudflare Pages（本 fork 的改动）

上游把日报发布到 GitHub Pages；这个 fork 改为发布到 Cloudflare Pages。

- `.github/workflows/daily-cloudflare.yml`：每天 23:00 UTC（北京时间 07:00）跑 `uv run horizon --hours 24`，
  把新日报（`docs/_posts/`、`data/summaries/`）提交回 `main`，再调用部署。
  `data/summaries/` 是 Horizon 回看历史、去重用的，所以必须留在仓库里。
- `.github/workflows/deploy-docs.yml`：用 Jekyll（`docs/Gemfile` 里的 `github-pages`，
  效果和 GitHub Pages 一致）构建 `docs/`，再用 `wrangler pages deploy` 发布。
  第一次运行时如果 Pages 项目不存在会自动创建。没有配 Cloudflare token 时只构建、不发布。
- 上游原来的 `daily-summary.yml.disabled` 保持不动。

## 需要配置

仓库 Settings → Secrets and variables → Actions：

| 名字 | 类型 | 说明 |
|---|---|---|
| `CLOUDFLARE_API_TOKEN` | Secret | 权限要有 Account → Cloudflare Pages → Edit |
| `CLOUDFLARE_ACCOUNT_ID` | Secret | Cloudflare 账号 ID |
| `DEEPSEEK_API_KEY` 等 | Secret | 用 `data/config.github.json` 里配置的那家模型的 key |
| `CF_PAGES_PROJECT` | Variable（可选） | Pages 项目名，默认 `horizon` |
| `SITE_URL` | Variable（可选） | 站点地址，用于 RSS 和绝对链接，默认 `https://<项目名>.pages.dev`；绑了自定义域名就填自定义域名 |

信息源、模型、profile 在 `data/config.github.json` 里改（它是用脚本生成的普通 JSON，直接改即可）。

## 当前信息源（2026-12-23）

模型 DeepSeek `deepseek-v4-flash`，只出中文日报，最多 65 条。限额按条目最终归入的 profile 算（`digest.group_by: profile`），
不按来源：AI 视频 / 图像（`ai-creator`）15 条，X 热点（`x-hot`，6 分以上）15 条，休闲小游戏（`casual-games`，5 分以上）12 条，社媒 / 新词 / SEO / GEO（`growth-radar`）15 条，科技 / 硬件（`tech-news`）10 条。

来源：

- **AI 视频 / 图像**：Google News 中英文关键词搜索、量子位、Google AI Blog、OpenAI News。`profiles/ai-creator/analysis.md` 给视频/图像生成内容加 1 分。
- **科技 / 硬件**：IT之家、爱范儿、少数派、The Verge、Tom's Hardware、Ars Technica、TechCrunch、Hacker News。
- **自媒体 / 社媒**：Google News 搜“抖音 / 小红书 / 视频号 / 快手”和“TikTok / YouTube Shorts / X”，Social Media Today。
- **SEO / GEO**：Google Search Central、Search Engine Roundtable、Search Engine Journal、Ahrefs、Google News 搜 GEO / AI Overviews。
- **新词 / 新产品**：Product Hunt、GitHub Trending 日榜。
- **休闲小游戏**（`profiles/casual-games/`，本 fork 新增）：Google News 中英文小游戏 / 网页游戏搜索、触乐、Pocket Gamer、MobileGamer.biz、itch.io 精选；X 上 TapTap 的 @DashHuang、@zkyo 和 @op7418，加 3 个关键词搜索（TapTap Play / 抖音小站 / 小红书小工具 / B 站 Toy 等平台名，中文“AI 做小游戏”，英文 vibe coded game）。小游戏圈讨论点赞少，这一类不看热度压分。
- **X**：21 个账号（AI 视频图像厂商、AI 新功能爆料、做站、SEO）加 2 个关键词搜索（AI 视频、AI 生图，300 赞以上）。

`profiles/growth-radar/` 是这个 fork 新增的 profile：评估平台规则、新词、搜索引擎变化能不能带来流量，每条给一个“可做：……”。
混合来源（IT之家、HN、GitHub Trending 等）由 AI 在三个 profile 里选一个。

X 的帖子全部走 `profiles/x-hot/`（本 fork 新增）：其他 profile 评的是新闻价值、明确不看热度，X 帖子几乎都过不了线；
`x-hot` 把点赞、浏览和账号身份算进分数，看重正在火的玩法、新模型/工具名和可跟进的做法。

### X 通过 Glasser

`sources.twitter.mode: "glasser"`（`src/scrapers/twitter_glasser.py`，本 fork 新增）调用 Glasser 的 X 搜索
（`x /search-posts`，每页 $0.00065，搜不到不收费）。账号合并成 `(from:a OR from:b ...)` 查询，18 个账号 3 次搜索；
每次搜索最多翻 3 页。实测一天约 5–11 次调用，每月约 $0.1–0.2。需要 secret `GLASSER_API_KEY`（在 app.glasser.ai 生成），
工作流里会装 `@glasser-ai/cli`。没配 key 时 X 记为失败，其他来源照常。

没接入的：Reddit（GitHub Actions 的 IP 被 Reddit 全部 403/429）、抖音站内热榜（没有稳定的免费 RSS）。

## 同步上游

```bash
git fetch upstream && git merge upstream/main
```

日报文件只在这个 fork 里存在，合并上游时一般不会冲突。
