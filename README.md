# BiliBiliToolPro · GitHub Actions 云端版

B站每日任务跑在 GitHub Actions 上，不依赖家里电脑开机。与青龙里的 BiliBiliToolPro 等价（每日任务：登录 / 观看视频 / 分享视频 / 投币），但通知改为精简钉钉推送。

## 组成

| 文件 | 作用 |
|---|---|
| `.github/workflows/bili.yml` | 下载并运行上游 BiliBiliToolPro 4.2.3（Linux 自包含包）→ 精简钉钉通知 → 提交状态文件 |
| `bili_notify.py` | 从运行日志提取账号 / 会员 / 结果 / 当前经验与本次增量 / B币余额与较上次变化，加签推送钉钉 |
| `.bili_notify_state.json` | 自动生成并回写仓库：记录上次经验、B币余额、每日成功标记 |

## 定时

- **主力**：Cloudflare Worker `mcloud-cron-trigger` 的 cron `30 22 * * *`（UTC 22:30 = 北京 06:30）调用本仓库 `bili.yml` 的 `workflow_dispatch`，与贴吧、移动云盘共用同一条 cron。
- **兜底**：workflow 原生 schedule 同为 `30 22 * * *`（GitHub 原生定时有延迟/丢弃）。
- 两边撞车时，第二个开始的任务会看到 `.bili_notify_state.json` 里 `_meta.last_success_date` 已是今天，直接跳过，不会重复跑、不会重复推送。

## 需要配置的 Secrets（Settings → Secrets and variables → Actions）

| 名称 | 说明 |
|---|---|
| `BILI_COOKIE` | B站网页登录 Cookie 整串（含 `SESSDATA=...;`，从青龙环境变量 `Ray_BiliBiliCookies__1` 或浏览器复制） |
| `DD_BOT_TOKEN` | 钉钉机器人 Webhook 的 `access_token`（与青龙 `DD_BOT_TOKEN` 相同） |
| `DD_BOT_SECRET` | 钉钉机器人加签密钥（与青龙 `DD_BOT_SECRET` 相同；无加签可不填） |

## 手动运行 / 排查

Actions 标签页 → 左侧「B站每日任务」→ 右侧 **Run workflow**。
Cookie 失效时日志与钉钉都会提示「失败」，重新抓 Cookie 更新 `BILI_COOKIE` 即可。

## 钉钉通知样例

```
### B站签到 · 每日任务
- 账号：xxx（1个）
- 会员：年度大会员（状态 有效）
- 结果：成功
- 当前经验：43729（本次 +15：登录+5、观看+5、分享+5）
- 经验较上次：+15
- B币较上次：-5.0
- B币（硬币）余额：1375.8
- 耗时：160秒
- 时间：2026-12-28 20:03:00
```
