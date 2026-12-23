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

模型 DeepSeek `deepseek-v4-flash`，只出中文日报，最多 45 条，按分类限额：

- **AI 视频 / 图像**（12 条，profile `ai-creator`）：Google News 中英文关键词搜索、量子位、Google AI Blog、OpenAI News，Reddit r/StableDiffusion、r/comfyui、r/aivideo。
- **科技 / 硬件**（10 条）：IT之家、爱范儿、少数派、The Verge、Tom's Hardware、Ars Technica、TechCrunch、Hacker News。
- **自媒体 / 社媒**（8 条，profile `growth-radar`）：Google News 搜“抖音 / 小红书 / 视频号 / 快手”和“TikTok / YouTube Shorts / X”，Social Media Today，r/NewTubers。
- **SEO / GEO**（8 条，`growth-radar`）：Google Search Central、Search Engine Roundtable、Search Engine Journal、Ahrefs、Google News 搜 GEO / AI Overviews，r/SEO、r/bigseo。
- **新词 / 新产品**（8 条）：Product Hunt、GitHub Trending 日榜。

`profiles/growth-radar/` 是这个 fork 新增的 profile：评估平台规则、新词、搜索引擎变化能不能带来流量，每条给一个“可做：……”。
混合来源（IT之家、HN、GitHub Trending 等）由 AI 在三个 profile 里选一个。

没接入的：X（需要 Apify，配好 `APIFY_TOKEN` secret 后把 `sources.twitter.enabled` 改成 true）、抖音站内热榜（没有稳定的免费 RSS）。

## 同步上游

```bash
git fetch upstream && git merge upstream/main
```

日报文件只在这个 fork 里存在，合并上游时一般不会冲突。
