import pandas as pd
import requests
import spacy
from bs4 import BeautifulSoup

COINGECKO_API = "https://api.coingecko.com/api/v3"
BITQUERY_API = "https://graphql.bitquery.io/"
# BITQUERY_KEY = "ory_at_A89WQ0imuRBQQofSYQsIW1s0sbt_axhTgG818Z1Jbz4.apsqVsvpc1AflGLfc5H93coKTwoHnKw4M5LGCZ5_E8M"

def get_all_tokens():
    """
    从 CoinGecko 获取所有已收录代币（包含主流币 + 长尾币）
    返回格式：[{
        id,  # coingecko id
        symbol,  # 代币符号
        name,  # 代币名称
        platforms: {...}  # 各链合约地址，如 {"ethereum": "0x...", "binance-smart-chain": "0x..."}
    }]
    """
    url = f"{COINGECKO_API}/coins/list?include_platform=true"
    r = requests.get(url)
    data = r.json()

    if isinstance(data, list):
        return data
    elif isinstance(data, dict) and "coins" in data:
        return data["coins"]
    else:
        print("Unexpected response format:", data)
        return []



# ---------------------------
# Step 2: 获取代币详情（含官网/简介/社交）
# ---------------------------
def get_token_detail(coin_id):
    url = f"{COINGECKO_API}/coins/{coin_id}"
    params = {"localization": "false"}
    try:
        r = requests.get(url, params=params)
        detail = r.json()

        # 返回为空列表
        if isinstance(detail, list):
            print(f"[跳过] {coin_id}: 返回为空列表")
            return None

        # 返回错误字段
        if "error" in detail:
            print(f"[跳过] {coin_id}: {detail['error']}")
            return None

        # 正常情况
        # return detail
        if not detail:
            return None
        name = detail["name"]
        symbol = detail["symbol"].upper()
        website = detail.get("links", {}).get("homepage", [""])[0]
        desc = detail.get("description", {}).get("en", "")[:200]
        contract = next(iter(detail.get("platforms", {}).values()), None)
        team_info = extract_team_info(website) if website else "unknown"
        return {
            "name": name, # 代币名称
            "symbol": symbol, # 代币符号
            "website": website, # 官网
            "description": desc, # 简介
            "contract": contract, # 合约地址
            "team_keywords": team_info, # 团队关键词
        } if name and symbol else None

    except Exception as e:
        print(f"[错误] 无法获取 {coin_id}: {e}")
        return None


# ---------------------------
# Step 3: 从官网提取公司/团队/创始人关键词
# ---------------------------

nlp = spacy.load("en_core_web_sm")

def extract_team_info(website):
    try:
        html = requests.get(website, timeout=8).text
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(separator=" ").replace("\n", " ")
        text_lower = text.lower()

        # Step 1: 匹配团队关键词
        keywords = ["team", "founder", "ceo", "co-founder", "labs", "foundation"]
        matched_keywords = [k for k in keywords if k in text_lower]

        # Step 2: 提取人名
        doc = nlp(text)
        persons = list({ent.text.strip() for ent in doc.ents if ent.label_ == "PERSON"})

        # Step 3: 过滤噪音（太短或不是名字）
        persons = [p for p in persons if 3 < len(p) < 40 and "@" not in p]

        # Step 4: 拼接结果
        if persons:
            return f"Names: {', '.join(persons[:10])}; Keywords: {', '.join(matched_keywords)}"
        else:
            return f"Keywords only: {', '.join(matched_keywords)}"
    except Exception as e:
        return f"unknown ({e})"


# ---------------------------
# Step 4: 查发行者地址（Bitquery）
# ---------------------------
# def get_deployer_address(contract, network="ethereum"):
#     query = f"""
#     {{
#       ethereum(network: {network}) {{
#         smartContractEvents(
#           smartContractAddress: {{is: "{contract}"}},
#           smartContractEvent: {{is: "Transfer"}}
#           limit: 1
#         ) {{
#           transaction {{
#             from
#           }}
#         }}
#       }}
#     }}
#     """
#     headers = {"X-API-KEY": BITQUERY_KEY}
#     r = requests.post(BITQUERY_API, json={"query": query}, headers=headers)
#     try:
#         data = r.json()["data"]["ethereum"]["smartContractEvents"][0]["transaction"]["from"]
#         return data
#     except:
#         return "unknown"

# ---------------------------
# Step 5: 主流程
# ---------------------------
def main():
    coins = get_all_tokens()
    results = []
    print(f"共发现 {len(coins)} 个代币")

    for coin in coins:
        cid = coin["id"]
        detail = get_token_detail(cid)
        if not detail or "symbol" not in detail:
            continue  # 跳过无效代币

        # print(detail.get("team_keywords"))

        result = {
            "name": detail.get("name"),
            "symbol": detail.get("symbol"),
            "website": detail.get("website"),
            "description": detail.get("description"),
            "contract": detail.get("contract"),
            "team_keywords": detail.get("team_keywords"),
        }
        results.append(result)

    df = pd.DataFrame(results)
    df.to_excel("recent_tokens.xlsx", index=False)
    print("✅ 已保存到 recent_tokens.xlsx")

if __name__ == "__main__":
    main()
