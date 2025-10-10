import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re

from bs4 import BeautifulSoup
from bs4.element import Tag
from playwright.async_api import async_playwright, expect
from playwright._impl._errors import TimeoutError as PlaywrightTimeoutError


async def context_add_cookies(cookies_path, context):
    """
    添加 cookies 到浏览器上下文
    Args:
        cookies_path: cookies.json 文件路径
        context: 浏览器上下文
    Returns: None
    """
    with open(cookies_path, "r", encoding="utf-8") as f:
        cookies = json.load(f)

        # 如果没有指定或指定错误的 sameSite 则删除 sameSite 元素
        for cookie in cookies:
            cookie['sameSite'] = {
                'strict': 'Strict', 
                'Lax': 'lax', 
                'none': 'None'
            }.get(cookie['sameSite'])
            if cookie['sameSite'] not in ['strict', 'lax', 'none']:
                del cookie['sameSite']

        await context.add_cookies(cookies)

@dataclass
class TweetData:
    publish_time: str       # 格式化后的时间字符串
    publish_url: str        # 推文链接
    publish_content: str    # 推文正文
    author: str             # 作者

def extract_main_author(article_soup):
    """
    提取当前推文作者名称（不抓引用或转发的原推作者）
    兼容普通推文、转推（含“已转帖”文字）和部分嵌套结构。
    优先解析 href="/username" 链接。
    """
    # 尝试查找作者链接 <a href="/username">
    a_tags = article_soup.find_all("a", href=True)

    for a in a_tags:
        href = a["href"]
        # 匹配以 / 开头、无斜杠的用户路径
        match = re.fullmatch(r"/([A-Za-z0-9_]+)", href.strip())
        if match:
            username = match.group(1)
            # 排除一些不是用户主页的链接（例如 /home, /explore 等）
            if username.lower() not in {
                "home", "explore", "notifications", "messages",
                "settings", "compose", "i"
            }:
                return username

    # 如果没找到，尝试旧结构（data-testid="User-Name"）
    user_name_div = article_soup.find("div", attrs={"data-testid": "User-Name"})
    if user_name_div:
        spans = user_name_div.find_all("span")
        for span in spans:
            text = span.get_text(strip=True)
            if text.startswith("@"):
                return text.lstrip("@")
        if spans:
            return spans[-1].get_text(strip=True)

    # 如果仍然没找到，尝试从 “已转帖” 文本中提取
    text = article_soup.get_text(" ", strip=True)
    match = re.search(r"([A-Za-z0-9_]+)\s*已转帖", text)
    if match:
        return match.group(1)

    return None

def search_data(soup):
    time_element = soup.find("time")
    if not isinstance(time_element, Tag):
        return None
    publish_time = time_element.get("datetime")
    if not isinstance(publish_time, str):
        return None

    x_url = "https://x.com"
    time_parent = time_element.find_parent("a")
    if not isinstance(time_parent, Tag):
        return None
    publish_href = str(time_parent.get("href"))
    publish_url = x_url + publish_href if publish_href else None
    if not isinstance(publish_url, str):
        return None

    tweetText = soup.find("div", attrs={"data-testid": "tweetText"})
    publish_content = tweetText.get_text() if tweetText else ""

    # === 改进提取作者部分 ===
    user_name_div = soup.find("div", attrs={"data-testid": "User-Name"})
    if not user_name_div:
        return None
    spans = user_name_div.find_all("span")
    author = extract_main_author(soup)
    if not author:
        raise ValueError("无法解析作者。")
    # author = None
    # for span in spans:
    #     text = span.get_text(strip=True)
    #     if text.startswith("@"):
    #         author = text
    #         break
    # if not author:
    #     author = spans[0].get_text(strip=True) if spans else "未知作者"

    return TweetData(
        publish_time=publish_time,
        publish_url=publish_url,
        publish_content=publish_content,
        author=author
    ).__dict__



async def get_tweet_data(context, url, tweet_limit=12, time_limit=None):
    """
    抓取单个用户页面的推文，返回结果列表

    Args:
        context: 浏览器上下文
        url: 用户主页 URL
        tweet_limit: 最多抓取的推文数量，传入 None 表示不限制数量，一直抓取直到没有或时间条件触发停止
        time_limit: 时间下限(格式:YYYYMMDD),只抓取此日期之后的推文
    Returns:
        dict: 包含任务名、用户主页 URL 和推文列表
    """
    current_task = asyncio.current_task()
    if current_task is None:
        raise RuntimeError("当前没有运行中的异步任务。")
    async_name = current_task.get_name()

    results = []

    # 转换 time_limit 为 datetime
    limit_time = None
    if time_limit:
        try:
            limit_time = datetime.strptime(str(time_limit), "%Y%m%d")
        except ValueError:
            raise ValueError("time_limit 参数格式错误，应为 YYYYMMDD，例如 20250813")

    page = await context.new_page()
    await page.goto(url)
    empty_retry = 0  # 用于计数连续无 article 的次数
    consecutive_old = 0  # 连续不满足时间限制的推文计数

    # 控制循环：如果 tweet_limit 为 None -> 无限抓取（受 time_limit / empty_retry 控制）
    # 否则当 len(results) >= tweet_limit 时停止
    while True:
        # 停止条件一：达到指定数量（如果指定了 tweet_limit）
        if tweet_limit is not None and len(results) >= tweet_limit:
            break

        try:
            # 等待至少有一条 article 出现
            await expect(page.locator('article').nth(0)).to_be_visible(timeout=120000)  # 等待推文加载120秒
        except PlaywrightTimeoutError:
            empty_retry += 1
            if empty_retry >= 3:
                print(f"⚠️ {async_name}: 连续 {empty_retry} 次未加载到推文，可能到底了。结束爬取。")
                break
            else:
                print(f"⏳ {async_name}: 未找到推文，等待加载第 {empty_retry} 次重试...")
                await asyncio.sleep(3)
                continue
        except Exception as e:
            print(f"❌ {async_name}: 页面加载失败({len(results)})，错误：{e}")
            return {"task": async_name, "url": url, "tweets": results}

        # 找到第 1 条 article 并处理
        article = page.locator("article").nth(0)
        try:
            html = await article.inner_html(timeout=10000)
        except PlaywrightTimeoutError:
            print(f"⚠️ {async_name}: inner_html 超时，跳过该条。")
            await asyncio.sleep(2)
            # 不移除 article，给页面多次加载重试机会
            continue

        try:
            soup = BeautifulSoup(html, "lxml")

            # 跳过广告（保留你的原始广告判断逻辑）
            if 'style="text-overflow: unset;">Ad</span>' in str(soup):
                raise ValueError("这条推文是广告。")

            data = search_data(soup)
            if data is None:
                raise ValueError("无法找到相关信息。")

            # 解析推文时间（兼容失败时抛出）
            publish_time = datetime.strptime(data["publish_time"], "%Y-%m-%dT%H:%M:%S.%fZ")

            # 时间限制判断（新的逻辑：只有当连续两条都早于限制时间才停止）
            if limit_time and publish_time < limit_time:
                consecutive_old += 1
                print(f"🕒 {async_name}: 推文时间 {publish_time} 早于限制 {limit_time} (连续旧推文 {consecutive_old})")
            else:
                # 若这条推文满足时间条件（或没有 time_limit），则重置 consecutive_old
                consecutive_old = 0

            # 如果检测到连续两条都不满足时间条件，则停止抓取（避免置顶推文影响）
            if limit_time and consecutive_old >= 2:
                print(f"🛑 {async_name}: 检测到 {consecutive_old} 条连续早于限制时间的推文，停止爬取。")
                break

            # 如果这条推文早于限制时间则不加入结果（按需求也可以选择加入带 error 的记录）
            if limit_time and publish_time < limit_time:
                # 不将该条加入 results，但仍将其移除并继续（或在 tweet_limit=None 时可能触发停止）
                await article.evaluate("(element) => element.remove()")
                await asyncio.sleep(1)
                # 如果 tweet_limit 为 None，则继续循环直到触发 consecutive_old 或 empty_retry
                continue

            # 到这里，推文满足条件，加入结果
            data["publish_time"] = publish_time.strftime("%Y年%m月%d日 %H:%M:%S")
            results.append(data)

            # 达到数量限制时退出（双重保险）
            if tweet_limit is not None and len(results) >= tweet_limit:
                break

        except ValueError as e:
            # 将错误信息加入 results（如原有逻辑），然后移除该 DOM 元素并继续
            results.append({"error": str(e)})
        except Exception as e:
            # 未预期的异常返回
            print(f"❌ {async_name}: 处理推文时出错：{e}")
            return {"task": async_name, "url": url, "tweets": [{"error": str(e)}]}

        # 删除已处理推文（无论成功还是跳过）以便页面继续加载新的内容
        try:
            await article.evaluate("(element) => element.remove()")
        except Exception:
            # 删除失败不致命，继续
            pass

        await asyncio.sleep(1)

    return {"task": async_name, "url": url, "tweets": results}

async def main():
    BASE_DIR = Path(__file__).resolve().parent.parent.parent
    cookies_path = BASE_DIR / "cookies.json"
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        await context_add_cookies(cookies_path, context)

        results = await asyncio.gather(
            get_tweet_data(context, 'https://x.com/0xFastLife')
        )

        # 打印结果
        for r in results:
            print("=" * 50)
            print("任务：", r["task"])
            print("用户主页：", r["url"])
            for tweet in r["tweets"]:
                if "error" in tweet:
                    print("错误：", tweet["error"])
                else:
                    # print("时间", tweet["publish_time"])
                    print("作者", tweet["author"])
                    # print("链接", tweet["publish_url"])
                    # print("内容", tweet["publish_content"])
                    print("-" * 30)


if __name__ == '__main__':
    asyncio.run(main())