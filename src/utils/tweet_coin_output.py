import json
from dataclasses import asdict, dataclass
from typing import Dict, List


@dataclass
class TweetCoinOutput:
    """
    每条推文中检测到的代币提及结果
    """
    timestamp: str       # 推文时间（UTC 格式 ISO8601）
    author: str          # 作者（KOL handle）
    token: str           # 代币符号（如 $RNDR）
    token_id: str        # CoinGecko 或内部ID
    source_tweet: str    # 原推文内容


@dataclass
class Signal:
    """
    叙事信号（满足“新 + 热”条件）
    """
    detected_at: str                  # 检测时间
    token: str                        # 代币符号
    token_id: str                     # 代币ID
    mentions: List[Dict[str, str]]    # [{author: ..., timestamp: ...}, ...]
    signal_type: str                  # new_hot / hot / new 等
    count: int                        # 提及人数


def save_jsonl(objects, path):
    with open(path, "w", encoding="utf-8") as f:
        for obj in objects:
            f.write(json.dumps(asdict(obj), ensure_ascii=False) + "\n")