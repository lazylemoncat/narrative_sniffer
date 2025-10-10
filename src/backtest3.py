import json
import os
import re
from dataclasses import asdict
from collections import defaultdict
from typing import List, Dict, Tuple
from datetime import datetime, timedelta

from dateutil import parser

from dataclasses import dataclass

@dataclass
class Mention:
    timestamp: str
    author: str
    token: str
    token_id: str
    source_tweet: str

@dataclass
class Signal:
    detected_at: str
    token: str
    token_id: str
    mentions: List[Dict[str, str]]  # [{"author": "...", "timestamp": "..."}]
    signal_type: str                # e.g. "new_hot"
    count: int                      # 提及作者数量


# ---------------- 参数可调 ----------------
WINDOW_HOURS   = 24   # “热”统计窗口（小时）
HISTORY_DAYS   = 7   # “新”的历史窗口（天）
MIN_AUTHORS    = 2   # 热阈值：窗口内不同作者数

MENTIONS_PATH  = "data/mentions.jsonl"
SIGNALS_PATH   = "data/signals.jsonl"
SUMMARY_PATH   = "data/signal_summary6.json"
# -----------------------------------------


def normalize_timestamp(ts: str) -> str:
    """将各种时间格式（含中文）标准化为 ISO8601（不带Z）"""
    if not ts:
        return ""
    s = str(ts).strip()
    # 处理中文格式：2025年09月21日 03:40:43 → 2025-09-21 03:40:43
    if re.match(r"\d{4}年\d{1,2}月\d{1,2}日", s):
        s = s.replace("年", "-").replace("月", "-").replace("日", " ")
        s = re.sub(r"\s+", " ", s).strip()
    # 统一 / 为 -
    s = s.replace("/", "-")
    # 去掉结尾的 Z
    s = s.rstrip("Z")
    try:
        dt = parser.parse(s)
        return dt.isoformat()
    except Exception:
        return ""


def load_mentions(jsonl_path: str) -> List[Mention]:
    """读取 mentions.jsonl 并标准化时间；跳过无法解析的记录"""
    mentions: List[Mention] = []
    skipped = 0
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            data = json.loads(line)
            ts_norm = normalize_timestamp(data.get("timestamp", ""))
            if not ts_norm:
                skipped += 1
                continue
            data["timestamp"] = ts_norm
            mentions.append(Mention(**data))
    print(f"📥 载入 {len(mentions)} 条代币提及记录，跳过 {skipped} 条时间异常")
    return mentions


def _window_bounds(now: datetime) -> Tuple[datetime, datetime]:
    start = now - timedelta(hours=WINDOW_HOURS)
    end = now
    return start, end


def detect_signals(
    jsonl_path: str = MENTIONS_PATH,
    signals_out: str = SIGNALS_PATH,
    summary_out: str = SUMMARY_PATH
):
    # 1) 载入 & 排序
    mentions = load_mentions(jsonl_path)
    mentions.sort(key=lambda m: datetime.fromisoformat(m.timestamp))

    # 2) 统计容器
    recent_ts_by_token: Dict[str, List[datetime]] = defaultdict(list)  # 近 HISTORY_DAYS 内的时间
    signals: List[Signal] = []
    signaled_tokens: set[str] = set()  # 已经发过信号的 token，避免重复
    unique_tokens_mentioned: set[str] = set()

    # “新 / 热”统计（事件级 & 代币级）
    new_events = 0
    hot_events = 0
    unique_new_tokens: set[str] = set()
    unique_hot_tokens: set[str] = set()

    for i, m in enumerate(mentions):
        token_id = m.token_id
        unique_tokens_mentioned.add(token_id)
        now = datetime.fromisoformat(m.timestamp)

        # 清理 7 天外的历史记录
        cutoff = now - timedelta(days=HISTORY_DAYS)
        recent_ts_by_token[token_id] = [t for t in recent_ts_by_token[token_id] if t >= cutoff]

        # 计算“新”——在加入当前 mention 之前，过去 HISTORY_DAYS 内没有出现
        was_recent = len(recent_ts_by_token[token_id]) > 0
        is_new = not was_recent

        # 将当前时间加入历史
        recent_ts_by_token[token_id].append(now)

        # 计算“热”——窗口内不同作者数 ≥ MIN_AUTHORS
        win_start, win_end = _window_bounds(now)
        # 找出该 token 在窗口内的所有 mention（为了计算作者数）
        window_mentions = []
        # 只遍历邻近区域能提速：但为简洁起见，这里全量过滤
        for mm in mentions:
            if mm.token_id != token_id:
                continue
            tmm = datetime.fromisoformat(mm.timestamp)
            if win_start <= tmm <= win_end:
                window_mentions.append(mm)
        authors = {mm.author for mm in window_mentions}
        is_hot = len(authors) >= MIN_AUTHORS

        # 累加统计（事件级）
        if is_new:
            new_events += 1
            unique_new_tokens.add(token_id)
        if is_hot:
            hot_events += 1
            unique_hot_tokens.add(token_id)

        # 同时满足“新 + 热” → 产生一次信号（一个 token 仅记录首次）
        if is_new and is_hot and (token_id not in signaled_tokens):
            signaled_tokens.add(token_id)
            # 构造 mentions 列表（仅带作者和时间，以免过大）
            slim_mentions = [
                {"author": mm.author, "timestamp": mm.timestamp}
                for mm in window_mentions
            ]
            signals.append(
                Signal(
                    detected_at=now.isoformat(),
                    token=m.token,
                    token_id=token_id,
                    mentions=slim_mentions,
                    signal_type="new_hot",
                    count=len(authors),
                )
            )

    # 3) 写出信号
    os.makedirs(os.path.dirname(signals_out), exist_ok=True)
    with open(signals_out, "w", encoding="utf-8") as f:
        for s in signals:
            f.write(json.dumps(asdict(s), ensure_ascii=False) + "\n")

    # 4) 写出统计摘要
    summary = {
        "window_hours": WINDOW_HOURS,
        "history_days": HISTORY_DAYS,
        "min_authors": MIN_AUTHORS,

        "total_mentions": len(mentions),
        "unique_tokens_mentioned": len(unique_tokens_mentioned),

        # 事件级（每次满足条件都+1）
        "new_events": new_events,
        "hot_events": hot_events,

        # 代币级（满足过条件的唯一代币个数）
        "unique_new_tokens": len(unique_new_tokens),
        "unique_hot_tokens": len(unique_hot_tokens),

        # 信号输出（满足“新+热”的 token 个数/记录数）
        "signals_emitted": len(signals),
        "unique_signaled_tokens": len(signaled_tokens),
    }
    with open(summary_out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f"共检测到 {len(signals)} 个信号，已保存至 {signals_out}")
    print(f"摘要统计已保存至 {summary_out}")


if __name__ == "__main__":
    detect_signals()
