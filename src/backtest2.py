import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Dict, List

import pandas as pd
import requests

from .utils.tweet_coin_output import TweetCoinOutput

CACHE_FILE = "data/tokens_cache.json"
CACHE_MAX_AGE_DAYS = 7

# Excel列配置类
@dataclass
class ExcelColumns:
    """
    用于定义 Excel 文件中列名的映射，方便兼容不同数据源
    """
    time_col: str = "时间"       # 时间列
    author_col: str = "作者"   # 作者列
    content_col: str = "内容" # 内容列


# 读取推文 Excel
def load_tweets_from_excel(file_path: str, columns: ExcelColumns) -> pd.DataFrame:
    """
    读取 Excel 文件的所有工作表，并标准化列名
    """
    all_data = []
    xls = pd.ExcelFile(file_path)
    for sheet in xls.sheet_names:
        df = pd.read_excel(file_path, sheet_name=sheet)
        df.columns = [c.lower() for c in df.columns]

        # 如果缺少列，报出提示
        for col in [columns.time_col, columns.content_col]:
            if col not in df.columns:
                raise ValueError(f"❌ 工作表 {sheet} 缺少列: {col}")

        # 增加作者列（取自工作表名或Excel本身列）
        if columns.author_col not in df.columns:
            df[columns.author_col] = sheet

        all_data.append(df[[columns.time_col, columns.author_col, columns.content_col]])

    tweets = pd.concat(all_data, ignore_index=True)
    tweets.rename(columns={
        columns.time_col: "time",
        columns.author_col: "author",
        columns.content_col: "content"
    }, inplace=True)
    return tweets

# 代币列表缓存配置
def get_token_list() -> list[dict]:
    """
    获取代币列表（带缓存）
    - 优先读取本地缓存(默认7天内有效)
    - 否则重新下载并保存缓存文件
    """
    # 检查缓存文件是否存在
    if os.path.exists(CACHE_FILE):
        file_mtime = datetime.fromtimestamp(os.path.getmtime(CACHE_FILE))
        if datetime.now() - file_mtime < timedelta(days=CACHE_MAX_AGE_DAYS):
            # 使用缓存
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            print(f"从缓存加载 {len(data)} 个代币（{file_mtime.strftime('%Y-%m-%d')}）")
            return data
        else:
            print("缓存已过期，重新拉取最新代币列表...")
    else:
        print("未找到缓存文件，开始从 CoinGecko 获取代币列表...")

    # 拉取最新数据
    url = "https://api.coingecko.com/api/v3/coins/list?include_platform=false"
    headers = {}
    # 可选的 API Key 支持
    api_key = "CG-W6bgvcoN7RRWrjumvQ34kfa7"
    if api_key:
        headers["x-cg-pro-api-key"] = api_key
        print("使用 CoinGecko API Key 调用接口")
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        raise RuntimeError(f"无法从 CoinGecko 获取代币列表: {e}")

    # 保存缓存
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"已下载并缓存 {len(data)} 个代币到 {CACHE_FILE}")
    return data


# 构建 symbol / name 索引
def build_token_index(tokens: List[dict]) -> Dict[str, str]:
    index = {}
    for t in tokens:
        index[t["symbol"].lower()] = t["id"]
        index[t["name"].lower()] = t["id"]
    return index

def extract_mentions(
    tweets_df,
    token_index: Dict[str, str],
    case_sensitive: bool = False
) -> List[TweetCoinOutput]:
    """
    从推文中提取代币提及信息

    Args:
        tweets_df: DataFrame,包含列 ["time", "author", "content"]
        token_index: dict[str, str],{symbol或name.lower(): id}
        case_sensitive: 是否区分大小写匹配(默认 False)

    Returns:
        List[TweetCoinOutput]
    """
    mentions = []

    # 根据是否忽略大小写设置正则 flag
    regex_flag = 0 if case_sensitive else re.IGNORECASE

    # 只处理含有 $ 的推文（性能优化）
    subset = tweets_df[tweets_df["content"].astype(str).str.contains(r"\$", na=False)]

    for _, row in subset.iterrows():
        text = str(row["content"])
        author = str(row["author"])
        timestamp = str(row["time"])

        # Step 1️ 匹配 $TOKEN 格式
        if case_sensitive:
            found_symbols = [m[1:] for m in re.findall(r"\$[A-Za-z0-9]{2,10}", text)]
        else:
            found_symbols = [m[1:].lower() for m in re.findall(r"\$[A-Za-z0-9]{2,10}", text)]

        # Step 2️ 匹配项目名称（带转义）
        for name in token_index.keys():
            safe_name = re.escape(name)
            pattern = rf"\b{safe_name}\b"
            if re.search(pattern, text, flags=regex_flag):
                # 保证一致性：忽略大小写时存小写 key
                found_symbols.append(name if case_sensitive else name.lower())

        # Step 3️ 去重
        found_symbols = list(set(found_symbols))

        # Step 4 生成输出对象
        for sym in found_symbols:
            key = sym if case_sensitive else sym.lower()
            if key in token_index:
                token_id = token_index[key]
                token = f"${sym.upper()}"
                mentions.append(TweetCoinOutput(timestamp, author, token, token_id, text))

    print(f"共检测出 {len(mentions)} 条代币提及（case_sensitive={case_sensitive}）")
    return mentions


# 保存为 JSONL
def save_mentions_jsonl(mentions: List[TweetCoinOutput], filepath: str = "data/mentions.jsonl"):
    with open(filepath, "w", encoding="utf-8") as f:
        for m in mentions:
            f.write(json.dumps(asdict(m), ensure_ascii=False) + "\n")
    print(f"已保存至 {filepath}")


# 主流程
def main():
    # Excel列配置
    columns = ExcelColumns()
    # 读取推文
    tweets = load_tweets_from_excel("backtest/backtest.xlsx", columns)
    # 获取代币列表并构建索引
    tokens = get_token_list()
    # 构建 symbol / name 索引
    index = build_token_index(tokens)
    # 提取代币提及
    mentions = extract_mentions(tweets, index)
    # 保存为 JSONL
    save_mentions_jsonl(mentions)


if __name__ == "__main__":
    main()
