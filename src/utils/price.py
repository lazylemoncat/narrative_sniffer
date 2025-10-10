from typing import Literal, Optional

import requests

COINGECKO_API = "https://api.coingecko.com/api/v3"
BINANCE_API = "https://api.binance.com/api/v3"
OKX_API = "https://www.okx.com/api/v5"
KRAKEN_API = "https://api.kraken.com/0/public"


def get_historical_price(
    exchange: str,
    timestamp: int,
    interval: Literal["1m", "5m", "1h", "1d"] = "1h"
) -> Optional[float]:
    """
    获取历史价格
    - Binance: 官方 K 线
    - OKX: 官方 K 线
    - Kraken: 官方 OHLC
    - 其他: fallback CoinGecko 综合价
    """
    exchange = exchange.lower()

    try:
        if exchange == "binance":
            url = f"{BINANCE_API}/klines"
            params = {
                "symbol": "ETHUSDT",
                "interval": interval,
                "limit": 2,
                "endTime": timestamp * 1000
            }
            resp = requests.get(url, params=params, timeout=10).json()
            if len(resp) > 0:
                return float(resp[-1][4])  # 收盘价

        elif exchange == "okx":
            bar_map = {"1m": "1m", "5m": "5m", "1h": "1H", "1d": "1D"}
            bar = bar_map.get(interval, "1H")
            url = f"{OKX_API}/market/candles"
            params = {
                "instId": "ETH-USDT",
                "bar": bar,
                "limit": 2,
                "before": timestamp * 1000
            }
            resp = requests.get(url, params=params, timeout=10).json()
            if "data" in resp and len(resp["data"]) > 0:
                return float(resp["data"][0][4])  # 收盘价

        elif exchange == "kraken":
            interval_map = {"1m": 1, "5m": 5, "1h": 60, "1d": 1440}
            kraken_interval = interval_map.get(interval, 60)
            url = f"{KRAKEN_API}/OHLC"
            params = {"pair": "ETHUSD", "interval": kraken_interval, "since": timestamp}
            resp = requests.get(url, params=params, timeout=10).json()
            result = resp.get("result", {})
            if result:
                key = [k for k in result.keys() if k.startswith("XETH")][0]
                ohlc = result[key]
                if len(ohlc) > 0:
                    return float(ohlc[-1][4])  # 收盘价

        # fallback CoinGecko
        url = f"{COINGECKO_API}/coins/ethereum/market_chart/range"
        params = {"vs_currency": "usd", "from": timestamp - 300, "to": timestamp + 300}
        resp = requests.get(url, params=params, timeout=10).json()
        prices = resp.get("prices", [])
        if len(prices) > 0:
            return float(prices[-1][1])

    except Exception as e:
        print(f"[ERROR] 获取历史价格失败: {e}")
        return None