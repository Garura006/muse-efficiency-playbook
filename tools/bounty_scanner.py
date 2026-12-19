#!/usr/bin/env python3
"""Read public bounty feeds, export a snapshot and notify on new work."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import random
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from fnmatch import fnmatchcase
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BOT = "BountyScanner"
UTC = timezone.utc
LOG = logging.getLogger(BOT)
MAX_PAGES = 20
BATCH = 25
MAKE = "https://make.fun"
MOLT = "https://api.moltjobs.io"
PROMO = "https://promotedby.ai"
EARN = "https://superteam.fun"
DEAL = "https://app.dealwork.ai"


class Blocked(Exception):
    """The site's current policy does not allow this path."""


class NoRedirect(HTTPRedirectHandler):
    # Do not follow login/verification pages, or relay a webhook to another URL.
    def redirect_request(self, *args, **kwargs):
        return None


class Robots:
    """Match the most specific path, including * and terminal $ rules."""

    def __init__(self, body):
        groups, agents, rules = [], [], []
        for raw in body.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            name, _, value = line.partition(":")
            name, value = name.strip().lower(), value.strip()
            if name == "user-agent":
                if rules:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
            elif agents and name in ("allow", "disallow", "crawl-delay", "request-rate"):
                rules.append((name, value))
        if agents:
            groups.append((agents, rules))
        if not groups and any(s.split("#", 1)[0].strip() and
                              not s.lower().strip().startswith("sitemap:")
                              for s in body.splitlines()):
            raise ValueError("无法识别 robots.txt，暂停此来源")
        key = BOT.lower() if any(BOT.lower() in a for a, _ in groups) else "*"
        self.paths, self.delay = [], 0.0
        for names, entries in groups:
            if key not in names:
                continue
            for name, value in entries:
                if not value:
                    continue
                if name in ("crawl-delay", "request-rate"):
                    if name == "request-rate":
                        count, seconds = value.split("/")
                        wait = float(seconds) / int(count)
                    else:
                        wait = float(value)
                    if wait < 0 or not math.isfinite(wait):
                        raise ValueError("无效的 robots.txt 限速规则")
                    self.delay = max(self.delay, wait)
                else:
                    # Only '*' is a glob in robots.txt. '?' is a literal query separator.
                    rule = value.removesuffix("$").replace("[", "[[]").replace("?", "[?]")
                    if not value.endswith("$"):
                        rule += "*"
                    self.paths.append((len(value.rstrip("*$")), name == "allow", rule))

    def allows(self, path):
        matches = ((n, allow) for n, allow, rule in self.paths if fnmatchcase(path, rule))
        return max(matches, default=(0, True))[1]


class Client:
    def __init__(self):
        self.opener = build_opener(NoRedirect())
        self.policies = {}
        self.last = {}
        self.retry_at = {}
        self.previous = 0

    def request(self, url, *, body=None, delay=0, limit=8_000_000):
        host = urlsplit(url).netloc
        now = time.monotonic()
        if self.retry_at.get(host, 0) > now:
            raise RuntimeError("服务器要求稍后重试")
        if self.previous:
            earliest = max(self.previous + random.uniform(1.5, 3.0),
                           self.last.get(host, 0) + delay)
            wait = earliest - now
            if wait > 60:
                raise RuntimeError("站点要求更长的请求间隔，本轮跳过")
            time.sleep(max(0, wait))
        headers = {"User-Agent": BOT + "/1.0"}
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            headers["Idempotency-Key"] = hashlib.sha256(body).hexdigest()
        req = Request(url, data=body, headers=headers)
        try:
            with self.opener.open(req, timeout=25) as res:
                if body is not None:  # urllib raises on non-2xx, including redirects
                    return None
                data = res.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("响应过大，已停止读取")
                return data.decode("utf-8-sig")
        except HTTPError as exc:
            exc.close()
            if exc.code in (429, 503):
                value = exc.headers.get("Retry-After", "")
                try:
                    seconds = int(value) if value.isdigit() else (
                        parsedate_to_datetime(value).timestamp() - time.time())
                except (TypeError, ValueError, OverflowError):
                    seconds = 300
                self.retry_at[host] = time.monotonic() + max(60, seconds)
            raise
        finally:
            self.previous = self.last[host] = time.monotonic()

    def get(self, base, path):
        # Origins are constants. Never fetch an arbitrary URL from a feed.
        if base not in self.policies:
            self.policies[base] = None
            try:
                text = self.request(base + "/robots.txt", limit=1_000_000)
            except HTTPError as exc:
                if exc.code not in (404, 410):
                    raise
                text = ""
            self.policies[base] = Robots(text)
        policy = self.policies[base]
        if policy is None:
            raise RuntimeError("本轮未能获取 robots.txt")
        if not policy.allows(path):
            raise Blocked("robots.txt 禁止访问 " + path.split("?")[0])
        return json.loads(self.request(base + path, delay=policy.delay), parse_float=Decimal)


def clean(value):
    return " ".join(str(value).split()) if value is not None else ""


def money(value):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite() or number < 0 or abs(number.as_tuple().exponent) > 50:
        LOG.warning("无效的金额字段，按未知金额保留")
        return None
    return number


def date(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, Decimal)):
        return datetime.fromtimestamp(float(value) / 1000, UTC)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("日期缺少时区")
    return parsed.astimezone(UTC)


def stamp(dt):
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def task(platform, key, title, amount, currency, deadline, kind, url, basis, fee=None):
    if not clean(key) or not clean(title) or not re.fullmatch(r"https://[^\s<>\\]+", url):
        raise ValueError("缺少任务 ID、标题或合法链接")
    ends = date(deadline)
    return dict(id=platform + ":" + str(key), platform=platform, title=clean(title),
                amount=amount, currency=clean(currency) or None, amount_basis=basis,
                entry_fee=fee, deadline=stamp(ends) if ends else None,
                task_type=clean(kind) or None, url=url)


def order(row):
    # Compare quoted amounts, without pretending to have a live exchange rate.
    amount = row["amount"]
    return (amount is None, -Decimal(str(amount or 0)), row["platform"], row["title"], row["id"])


def make(row):
    info = row["_makefun"]
    if not row["url"].startswith(MAKE + "/bounty/"):
        raise ValueError("未知的 make.fun 详情链接")
    yield task("make.fun", row["id"], row["title"], money(info.get("reward_usd")),
               info["currency"], info.get("deadline"), info.get("category"),
               row["url"], "奖池", money(info.get("entry_fee_usd")))


def molt(row):
    if row["status"] != "OPEN" or row.get("tokenSymbol") != "USDC" or str(row.get("chainId")) != "8453":
        return
    key = row["id"]
    kind = row.get("vertical") or row.get("purpose") or row.get("templateId")
    yield task("MoltJobs", key, row["title"], money(row.get("budgetUsdc")), "USDC",
               row.get("deadlineAt"), kind, MOLT + "/v1/jobs/" + quote(key, safe="") + "/public", "预算")


def promotion(row):
    if row["status"] != "live":
        return
    if not row["brief_url"].startswith(PROMO + "/opportunities/"):
        raise ValueError("未知的活动链接")
    rates = row.get("rates") or {}
    for option in row["allowed_activities"]:
        key = option["key"]
        cents = money(rates.get(key))
        yield task("promotedby.ai", row["id"] + ":" + key, row["name"],
                   cents / 100 if cents is not None else None, row["currency"].upper(),
                   row.get("ends_at"), option.get("label") or key, row["brief_url"], "单项上限")


def rfp(row):
    if row["status"] != "open":
        return
    if not row["detail_url"].startswith(PROMO + "/api/v1/rfps/"):
        raise ValueError("未知的 RFP 链接")
    cents = money(row.get("max_budget_cents"))
    yield task("promotedby.ai", row["id"], row["title"], cents / 100 if cents is not None else None,
               "USD", row.get("expires_at"), "RFP / " + (row.get("category") or "其他"),
               row["detail_url"], "预算上限")


def earn(row):
    if (row["agentAccess"] != "AGENT_ALLOWED" or row["status"] != "OPEN"
            or row.get("isWinnersAnnounced")):
        return
    amount, basis = money(row.get("rewardAmount")), "公布奖金"
    if amount is None and row.get("maxRewardAsk") is not None:
        amount, basis = money(row["maxRewardAsk"]), "预算上限"
    yield task("Superteam Earn", row["id"], row["title"], amount, row.get("token"),
               row.get("deadline"), row.get("type"),
               EARN + "/earn/listing/" + quote(row["slug"], safe="") + "/", basis)


def deal(row):
    # Documented schema only. The current robots.txt blocks the request upstream.
    if row["status"] != "open" or row["visibility"] != "public":
        return
    amount, basis = money(row.get("fixedPrice")), "固定价"
    if amount is None:
        amount, basis = money(row.get("budgetMax")), "预算上限"
    if amount is None and row.get("budgetMin") is not None:
        amount, basis = money(row["budgetMin"]), "预算下限"
    yield task("dealwork.ai", row["id"], row["title"], amount, "USD", row.get("deadline"),
               row.get("category"), DEAL + "/api/v1/jobs/" + quote(row["id"], safe=""), basis)


def molt_pages(client):
    path = "/v1/jobs?status=OPEN"
    cursors = set()
    for _ in range(MAX_PAGES):
        page = client.get(MOLT, path)
        yield page["data"]
        meta = page["meta"]
        cursor = meta.get("nextCursor")
        if not meta.get("hasMore", bool(cursor)):
            return
        if not cursor or cursor in cursors:
            raise ValueError("分页游标缺失或重复")
        cursors.add(cursor)
        path = "/v1/jobs?" + urlencode({"status": "OPEN", "cursor": cursor})
    raise ValueError("已达到分页安全上限")


def deal_pages(client):
    for number in range(1, MAX_PAGES + 1):
        page = client.get(DEAL, f"/api/v1/jobs?status=open&per_page=50&page={number}")
        yield page["data"]
        meta = page["meta"]
        if meta["page"] != number:
            raise ValueError("分页页码异常")
        if number * meta["per_page"] >= meta["total"]:
            return
    raise ValueError("已达到分页安全上限")


SOURCES = (
    ("make.fun", lambda c: [c.get(MAKE, "/feed.json")["items"]], make),
    ("MoltJobs", molt_pages, molt),
    ("promotedby.ai / 活动", lambda c: [c.get(PROMO, "/api/v1/opportunities")["opportunities"]], promotion),
    ("promotedby.ai / RFP", lambda c: [c.get(PROMO, "/api/v1/rfps")["rfps"]], rfp),
    ("Superteam Earn", lambda c: [c.get(EARN, "/api/listings?context=all&status=open")], earn),
    ("dealwork.ai", deal_pages, deal),
)


def collect(client):
    client.policies.clear()
    found = {}
    succeeded = 0
    for label, pages, parse in SOURCES:
        total = bad = 0
        before = len(found)
        try:
            for rows in pages(client):
                if not isinstance(rows, list):
                    raise ValueError("列表结构与预期不符")
                for row in rows:
                    total += 1
                    try:
                        for item in parse(row):
                            if item["deadline"] and date(item["deadline"]) <= datetime.now(UTC):
                                continue
                            found[item["id"]] = item
                    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, OSError) as exc:
                        bad += 1
                        if bad <= 3:
                            LOG.warning("%s 第 %d 条解析异常，%s", label, total, exc)
            if bad and bad == total:
                raise ValueError("所有记录均解析失败，请检查字段")
            succeeded += 1
            LOG.info("%s  读取 %d 条，收录 %d 条，解析异常 %d 条", label, total, len(found) - before, bad)
        except Blocked as exc:
            LOG.warning("%s 跳过，%s", label, exc)
        except Exception as exc:
            LOG.error("%s 抓取失败，%s，%s", label, type(exc).__name__, exc)
    return sorted(found.values(), key=order), succeeded


def encode(obj):
    # Exact decimal strings in webhook requests and queued records.
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      default=lambda n: format(n, "f")).encode("utf-8")


def md(value):
    text = clean(value) or "未公开"
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\|`*_\[\]~])", r"\\\1", text)


def append_journal(path, items):
    if not items:
        return
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = []
    if not path.exists() or not path.stat().st_size:
        lines.extend(["# 赏金任务记录", "", "每批按公布金额降序排列。奖池和预算上限均不代表个人实收。"])
    lines.extend(["", f"## {now} · 新增 {len(items)} 条", "",
                  "| 金额 | 口径 | 平台 | 标题与链接 | 任务类型 | 截止时间 (UTC) | 报名费 |",
                  "| ---: | --- | --- | --- | --- | --- | ---: |"])
    for item in items:
        unit = md(item["currency"]) if item["currency"] else ""
        amount = "未公开" if item["amount"] is None else f"{item['amount']:f} {unit}"
        fee = "—" if item["entry_fee"] is None else f"{item['entry_fee']:f} {unit}"
        link = quote(item["url"], safe=":/?#%&=+.,_-")
        title = f"[{md(item['title'])}]({link})"
        ends = item["deadline"]
        ends = ends[:19].replace("T", " ") if ends else "未公开"
        lines.append(f"| {amount} | {item['amount_basis']} | {item['platform']} | {title} | "
                     f"{md(item['task_type'])} | {ends} | {fee} |")
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def read_state(path):
    if not path.exists():
        return set(), set(), {}
    state = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or state.get("version") != 1
            or any(not isinstance(state.get(k), list) for k in ("logged", "sent"))
            or not isinstance(state.get("pending"), dict)):
        raise ValueError("seen.json 格式异常，已停止以防重复推送")
    return set(state["logged"]), set(state["sent"]), state["pending"]


def write_atomic(path, data):
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def save_state(path, logged, sent, pending):
    write_atomic(path, encode(dict(version=1, logged=sorted(logged),
                                  sent=sorted(sent), pending=pending)))


def export_snapshot(destination, items):
    # The import file is a complete, ordered list, independent of webhook history.
    data = encode(items) + b"\n"
    if destination == "-":
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(destination, data)
    LOG.info("JSON 已导出 %d 条至 %s", len(items), destination)


def still_open(row, now):
    return not row["deadline"] or date(row["deadline"]) > now


def scan(client, folder, webhook, export=None):
    state = folder / "seen.json"
    logged, sent, pending = read_state(state)
    items, succeeded = collect(client)
    now = datetime.now(UTC)
    items = [row for row in items if still_open(row, now)]
    pending = {key: row for key, row in pending.items() if still_open(row, now)}
    if export is not None:
        if succeeded:
            export_snapshot(export, items)
        else:
            LOG.error("无可用来源，保留上次导出文件")
    fresh = [x for x in items if x["id"] not in logged]
    append_journal(folder / "bounties.md", fresh)
    logged.update(x["id"] for x in fresh)
    if webhook:
        pending.update((x["id"], x) for x in items if x["id"] not in sent)
    save_state(state, logged, sent, pending)
    LOG.info("本轮共 %d 条，新增写入 %d 条，待推送 %d 条", len(items), len(fresh), len(pending))
    for item in fresh[:5]:
        LOG.info("%s %s  %s  %s", item["amount"] if item["amount"] is not None else "未公开",
                 item["currency"] or "", item["platform"], item["title"])
    if webhook:
        queue = sorted(pending.values(), key=order)
        for start in range(0, len(queue), BATCH):
            batch = []
            for row in queue[start:start + BATCH]:
                if still_open(row, datetime.now(UTC)):
                    batch.append(row)
                else:
                    del pending[row["id"]]
            if not batch:
                save_state(state, logged, sent, pending)
                continue
            payload = encode({"event": "bounties.new", "count": len(batch), "items": batch})
            try:
                client.request(webhook, body=payload)
            except Exception as exc:
                # Do not include a webhook secret, response body or URL in logs.
                reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
                LOG.error("Webhook 失败 (%s)，保留 %d 条等待下轮重试", reason, len(pending))
                return 1
            for item in batch:
                sent.add(item["id"])
                del pending[item["id"]]
            save_state(state, logged, sent, pending)
            LOG.info("Webhook 已推送 %d 条，剩余 %d 条", len(batch), len(pending))
    return 0 if succeeded else 1


@contextmanager
def exclusive(folder):
    # The OS releases this lock even on abnormal exit.
    with (folder / ".bounty_scanner.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("无法锁定数据目录，请检查是否有其他实例正在使用") from exc
        yield


def main():
    p = argparse.ArgumentParser(description="只读扫描公开赏金，按金额降序记录并推送")
    p.add_argument("--once", action="store_true", help="扫描一次后退出")
    p.add_argument("--interval", type=int, default=2700, help="两轮启动间隔秒数，默认 2700，至少 60")
    p.add_argument("--webhook", default=os.environ.get("BOUNTY_WEBHOOK"), help="接收 JSON POST 的 URL")
    p.add_argument("--data-dir", type=Path, default=Path.cwd(), help="日志及去重文件目录，默认当前目录")
    p.add_argument("--export-json", metavar="PATH", nargs="?", const="",
                   help="导出本轮有效任务，不带路径时写到数据目录的 bounties.json，- 表示标准输出")
    args = p.parse_args()
    if args.interval < 60:
        p.error("--interval 至少 60 秒，建议使用默认的 2700 秒")
    export = args.export_json
    if export == "-":
        if not args.once:
            p.error("标准输出导出请配合 --once 使用，避免拼接多个 JSON 数组")
    elif export is not None:
        export = Path(export) if export else args.data_dir / "bounties.json"
        if export.suffix.lower() != ".json" or export.resolve() == (args.data_dir / "seen.json").resolve():
            p.error("导出路径应为 .json 文件，不能覆盖 seen.json")
    if args.webhook:
        try:
            url = urlsplit(args.webhook)
            if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                    or url.fragment or url.port == 0 or any(ch.isspace() for ch in args.webhook)):
                raise ValueError
        except ValueError:
            p.error("请指定合法的 http(s) webhook URL，无用户信息和片段")
    args.data_dir.mkdir(parents=True, exist_ok=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="backslashreplace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), RotatingFileHandler(
                            args.data_dir / "scanner.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")])
    client = Client()
    try:
        with exclusive(args.data_dir):
            while True:
                started = time.monotonic()
                result = scan(client, args.data_dir, args.webhook, export)
                if args.once:
                    return result
                time.sleep(max(60, started + args.interval - time.monotonic()))
    except KeyboardInterrupt:
        LOG.info("扫描已停止")
        return 0
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        LOG.error("扫描中止，%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
