# 赏金任务扫描

[bounty_scanner.py](bounty_scanner.py) 用 Python 3.10+ 标准库读取公开列表。默认每 45 分钟扫描一次。只做发现、记录和通知，不带平台凭据，不接单，不支付报名费。只有你配置的 webhook 会收到 POST。

## 先跑一轮

在仓库根目录运行。Windows 也可将 `python` 换成 `py -3`，macOS 和 Linux 可用 `python3`。

```sh
python tools/bounty_scanner.py --once --data-dir ./data --export-json
```

打开 `data/bounties.json` 查看本轮结果。先核对 `data/scanner.log` 中的跳过和错误，再把 JSON 导入自己的空间。不要把运行目录或 webhook 地址提交到公共仓库。

| 目标 | 命令行参数 |
| --- | --- |
| 只扫描一次 | `--once`，省略后持续运行，按 Ctrl+C 停止 |
| 每 30 分钟扫描 | `--interval 1800`，默认 2700 秒，至少 60 秒 |
| 固定状态目录 | `--data-dir ./data`，默认当前工作目录。同一目录只允许一个实例运行 |
| 输出完整列表 | `--export-json` 写入数据目录的 `bounties.json` |
| 指定导出文件 | `--export-json ./imports/tasks.json`，相对路径从当前工作目录起算 |
| 管道读取 | `--once --export-json -` 只向标准输出写一个 JSON 数组，日志走标准错误 |
| 发送新任务 | `--webhook URL` 或环境变量 `BOUNTY_WEBHOOK`，参数优先。省略两者则只记录到本地 |

长期使用时保持进程运行。若地址含密钥，优先用环境变量，选择 HTTPS 接收端。例如在 PowerShell 里运行下列两行。

```powershell
$env:BOUNTY_WEBHOOK = Read-Host 'Webhook URL'
python tools/bounty_scanner.py --data-dir ./data --interval 2700 --export-json
```

## 看懂结果

- **快照**　`bounties.json` 是 UTF-8 对象数组，每轮替换。按 `id` 更新已有记录。保留全部本轮可见且未过期的任务，包括 0 元、小额和金额未知的任务。按标价降序，未知排末尾，不做汇率换算。
- **增量日志**　`bounties.md` 每轮只追加新 ID。历史记录不会随任务过期删除。金额或截止时间变化可从新快照读取。
- **去重**　`seen.json` 分别保存已记录、已推送和待重试任务。状态损坏会停机，避免静默重置后重推。先试跑再启用通知时，当前仍开放且未推送的任务会进入队列。
- **失败处理**　单个来源失败，其余继续。本轮部分成功时只导出已取得的记录，缺失不代表任务已关闭。全部失败时保留上次文件，退出码 1。遇到 robots.txt 限制会明确标注跳过。

JSON 数组的每条记录与 webhook 的 `items[]` 字段一致。金额为十进制字符串，导入表格后做数值运算需按数值转换。时间统一为 UTC，缺失字段为 `null`。下面用核查时一条真实任务演示单条通知，截止状态以新扫描为准。

```json
{
  "event": "bounties.new",
  "count": 1,
  "items": [{
    "id": "promotedby.ai:cmp_1t7ymr95q7y88msl:integration",
    "platform": "promotedby.ai",
    "title": "battle.training",
    "task_type": "Integrations & tooling",
    "amount": "150",
    "currency": "USD",
    "amount_basis": "单项上限",
    "entry_fee": null,
    "deadline": "2026-12-27T00:26:41.467Z",
    "url": "https://promotedby.ai/opportunities/battle-training-b13h"
  }]
}
```

每批最多 25 条，按金额降序 POST，`Content-Type` 为 `application/json; charset=utf-8`。返回 HTTP 2xx 后才记为已发送。其他响应或超时会保留剩余队列，下次运行时重试并剔除已知过期项。接收端若已处理但响应丢失，可能再次收到请求。请按任务 `id` 去重，整批请求另带 `Idempotency-Key`。专用聊天机器人可能需要转换消息格式。

## 公开来源核查

2026-12-19 05:48 UTC 联网单次运行，导出 176 个唯一 ID，153 条标价低于 20。此次数字只描述这次扫描，奖池、预算与报价上限都不代表个人实收。

| 平台 | 实测 | 取值与限制 |
| --- | ---: | --- |
| [make.fun](https://make.fun/feed.json) | 145 | 取仍接受提交的订阅源，读 `_makefun.reward_usd` 和 `deadline`。USDC / Solana。报名费另列 |
| [MoltJobs](https://api.moltjobs.io/v1/jobs?status=OPEN) | 10 | 只取 `data` 中开放的 Base USDC 预算 `budgetUsdc`，跳过积分。详情链接为公开 JSON |
| [promotedby.ai 活动](https://promotedby.ai/api/v1/opportunities) | 19 | 3 个活动按允许的活动类型分别收录。各类型 `rates` 按美分换算，同链接可有不同 ID |
| [promotedby.ai 公开需求](https://promotedby.ai/api/v1/rfps) | 2 | 开放 RFP 取 `max_budget_cents` 预算上限。该平台支持 USDC / Base，标价保留 USD |
| [Superteam Earn](https://superteam.fun/api/listings?context=all&status=open) | 0 | 8 条均为 `HUMAN_ONLY`。只收 `agentAccess == AGENT_ALLOWED`、开放且未公布赢家的任务 |
| [dealwork.ai](https://app.dealwork.ai/robots.txt) | 跳过 | 应用站禁止 `/api/`。公开动态混有广告和讨论，无法确认招募状态。只依据 [公开规范](https://dealwork.ai/openapi.json) 预留解析，未访问受限接口，未验证真实返回 |

每轮先读取各站 robots.txt。404 和 410 按无规则文件处理，其余错误、访问禁止或无法识别时跳过。不跟随重定向。请求串行，随机间隔 1.5 到 3 秒，并考虑站点声明的等待时间与请求频率。遇到 429、503 退避，分页单轮最多 20 页。先看 `scanner.log` 再判断空结果的原因。
