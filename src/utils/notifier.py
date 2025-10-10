import json
from dataclasses import asdict
from datetime import datetime
from typing import List

from src.utils.tweet_coin_output import Signal, TweetCoinOutput


def log_alerts_to_text(signals: List[Signal], filepath: str = "data/alerts.log"):
    """
    将信号以文本格式写入文件
    """
    with open(filepath, "a", encoding="utf-8") as f:
        for s in signals:
            ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
            authors = ", ".join([m["author"] for m in s.mentions])
            line = (
                f"[{ts}] New Narrative Signal: {s.token} ({s.count} mentions)\n"
                f"Mentioned by: {authors}\n"
                f"Type: {s.signal_type}\n"
                f"Detected at: {s.detected_at}\n"
                "----------------------------------------\n"
            )
            f.write(line)


def log_alerts_to_jsonl(signals: List[Signal], filepath: str = "data/alerts.jsonl"):
    """
    将信号以 JSONL 格式写入文件，方便后续分析 / 回测
    """
    with open(filepath, "a", encoding="utf-8") as f:
        for s in signals:
            f.write(json.dumps(asdict(s), ensure_ascii=False) + "\n")