import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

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

def search_data(soup):
    """
    从推文的 HTML 片段中提取相关信息
    Args:
        soup: BeautifulSoup 对象
        Returns: TweetData 或 None
    """
    # 找出相关信息
    time_element = soup.find("time")
    if not isinstance(time_element, Tag):
        return None
    publish_time = time_element.get("datetime")
    if not isinstance(publish_time, str):
        return None
    x_url = "https://x.com"
    time_parent = time_element.find_parent()
    if not isinstance(time_parent, Tag):
        return None
    publish_href = time_parent.get("href")
    if not isinstance(publish_href, str):
        return None
    publish_url = x_url + publish_href
    # 推文正文
    tweetText = soup.find("div", attrs={"data-testid": "tweetText"})
    publish_content = tweetText.get_text() if tweetText else ""
    # 作者
    author = soup.find(
        "div", attrs={"data-testid": "User-Name"}
    ).find_all('span')[0].get_text()
    author += soup.find(
        "div", attrs={"data-testid": "User-Name"}
    ).find_all('span')[-2].get_text()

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
        tweet_limit: 最多抓取的推文数量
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

    while len(results) < tweet_limit:
        try:
            await expect(page.locator('article').nth(0)).to_be_visible(timeout=120000) # 等待推文加载120秒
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
            return {"task": async_name, "url": url, "tweets": [{"error": str(e)}]}
        article_count = await page.locator('article').count()

        for y in range(article_count):
            try:
                article = page.locator("article").first
                html = await article.inner_html(timeout=10000)
            except PlaywrightTimeoutError:
                print(f"⚠️ {async_name}: inner_html 超时，跳过该条。")
                await asyncio.sleep(2)
                continue
            try:
                article = page.locator("article").first
                soup = BeautifulSoup(await article.inner_html(), "lxml")

                # 跳过广告
                if 'style="text-overflow: unset;">Ad</span>' in str(soup):
                    raise ValueError("这条推文是广告。")

                data = search_data(soup)
                if data is None:
                    raise ValueError("无法找到相关信息。")

                # 解析推文时间
                publish_time = datetime.strptime(data["publish_time"], "%Y-%m-%dT%H:%M:%S.%fZ")

                # 时间限制判断
                if limit_time and publish_time < limit_time:
                    print(f"🕒 {async_name} -> 推文时间 {publish_time} 早于限制日期 {limit_time}，停止爬取。")
                    return {"task": async_name, "url": url, "tweets": results}

                data["publish_time"] = publish_time.strftime("%Y年%m月%d日 %H:%M:%S")

                results.append(data)
                if len(results) >= tweet_limit:
                    break

            except ValueError as e:
                results.append({"error": str(e)})

            # 删除已处理推文
            await article.locator("xpath=../../..").first.evaluate("(element) => element.remove()")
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
            get_tweet_data(context, 'https://x.com/mafumuffin'),
            get_tweet_data(context, 'https://x.com/unko_koedame'),
            get_tweet_data(context, 'https://x.com/maple926')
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
                    print("时间", tweet["publish_time"])
                    print("作者", tweet["author"])
                    print("链接", tweet["publish_url"])
                    print("内容", tweet["publish_content"])
                    print("-" * 30)


if __name__ == '__main__':
    asyncio.run(main())