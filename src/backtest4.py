import json
import os
import time
from datetime import datetime
from typing import Optional

from .utils.price import get_historical_price

OUTPUT_PATH = "data/backtest_results.jsonl"
SIGNALS_PATH = "data/signals.jsonl"


def timestamp_from_iso(iso_str: str) -> int:
    """将 ISO8601 时间转成 UNIX 时间戳（秒）"""
    try:
        return int(datetime.fromisoformat(iso_str.replace("Z", "")).timestamp())
    except Exception:
        return 0


def get_future_high_price(
    token: str,
    start_timestamp: int,
    days_ahead: int = 7,
) -> Optional[float]:
    """
    获取从 start_timestamp 开始未来 days_ahead 天内的最高价（CoinGecko）
    """
    from_ts = start_timestamp
    to_ts = start_timestamp + days_ahead * 24 * 3600
    url = f"https://api.coingecko.com/api/v3/coins/{token}/market_chart/range"
    params = {"vs_currency": "usd", "from": from_ts, "to": to_ts}
    try:
        resp = json.loads(os.popen(f"curl -s '{url}?vs_currency=usd&from={from_ts}&to={to_ts}'").read())
        prices = resp.get("prices", [])
        if not prices:
            return None
        high = max(float(p[1]) for p in prices)
        return high
    except Exception as e:
        print(f"[WARN] 获取未来价格失败 {token}: {e}")
        return None


def analyze_signal(signal: dict):
    """计算单个信号的价格变化"""
    token_id = signal["token_id"]
    detected_at = signal["detected_at"]

    ts = timestamp_from_iso(detected_at)
    if not ts:
        print(f"[WARN] 无法解析时间: {detected_at}")
        return None

    # 1️⃣ 获取信号当时价格
    price_now = get_historical_price("coingecko", ts, interval="1h")
    if price_now is None:
        print(f"[WARN] 无法获取当前价格: {token_id}")
        return None

    # 2️⃣ 获取未来7天最高价
    price_high = get_future_high_price(token_id, ts, days_ahead=7)
    if not price_high:
        print(f"[WARN] 无法获取未来价格: {token_id}")
        return None

    # 3️⃣ 计算涨幅
    change_pct = ((price_high - price_now) / price_now) * 100

    return {
        "token": signal["token"],
        "token_id": token_id,
        "detected_at": detected_at,
        "price_now": price_now,
        "price_high_7d": price_high,
        "change_pct": round(change_pct, 2),
    }


def main():
    if not os.path.exists(SIGNALS_PATH):
        print("❌ 未找到 data/signals.jsonl，请先运行 signal_detector.py")
        return

    with open(SIGNALS_PATH, "r", encoding="utf-8") as f:
        signals = [json.loads(line) for line in f]

    print(f"📊 共 {len(signals)} 个信号待回测")

    results = []
    for s in signals:
        r = analyze_signal(s)
        if r:
            results.append(r)
            print(f"{r['token']} | 涨幅 {r['change_pct']}%")

        time.sleep(1.2)  # 控制请求频率，避免429

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"已保存结果至 {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
