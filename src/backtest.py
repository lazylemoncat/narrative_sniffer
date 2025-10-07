import asyncio
import json
from pathlib import Path

from utils.x_scrapy import context_add_cookies, get_tweet_data

from openpyxl import Workbook, load_workbook
from pathlib import Path
from playwright.async_api import async_playwright

import re

def sanitize_sheet_name(name: str) -> str:
    # 只截取@字符后面的内容
    if "@" in name:
        name = name.split("@", 1)[0]
    # 去除 Excel 不允许的字符
    sanitized = re.sub(r'[:\\/*?\[\]/]', '_', name)
    # Excel sheet 名最长 31 字符
    return sanitized[:31]

# 输出结果到 Excel
def save_results_to_excel(results, output_path="backtest/backtest.xlsx"):
    output_file = Path(output_path)

    # 如果文件存在则加载，否则新建
    if output_file.exists():
        wb = load_workbook(output_file)
    else:
        wb = Workbook()
        # 删除默认的空白表
        default_sheet = wb.active
        if default_sheet and default_sheet.title == "Sheet":
            wb.remove(default_sheet)

    for r in results:
        for tweet in r["tweets"]:
            if "error" in tweet:
                continue  # 跳过错误数据

            author = tweet["author"]
            publish_time = tweet["publish_time"]
            publish_url = tweet["publish_url"]
            publish_content = tweet["publish_content"]

            # 如果作者的工作表不存在则创建
            if author not in wb.sheetnames:
                ws = wb.create_sheet(title=sanitize_sheet_name(author))
                ws.append(["时间", "作者", "链接", "内容"])  # 表头
            else:
                ws = wb[sanitize_sheet_name(author)]

            # 写入一行数据
            ws.append([publish_time, author, publish_url, publish_content])

    wb.save(output_file)
    print(f"数据已保存到：{output_file.absolute()}")


async def main():
    BASE_DIR = Path(__file__).resolve().parent.parent
    cookies_path = BASE_DIR / "cookies.json"
    kol_list_path = BASE_DIR / "kol_list.jsonl"
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        await context_add_cookies(cookies_path, context)

        # 读取kol_list.jsonl中的username，并拼接x的网址
        urls = []
        with open(kol_list_path, "r", encoding="utf-8") as f:
            for line in f:
                data = json.loads(line)
                username = data.get("username")
                if username:
                    urls.append(f"https://x.com/{username}")

        # 限制同时并发的任务数为3
        semaphore = asyncio.Semaphore(1)

        async def sem_task(i, url):
            async with semaphore:
                return await get_tweet_data(
                    context=context,
                    url=url,
                    tweet_limit=100,
                    time_limit=20250101,
                )

        tasks = [
            asyncio.create_task(sem_task(i, url), name=f"Task-{i}-{url}")
            for i, url in enumerate(urls)
        ]

        results = await asyncio.gather(*tasks)

        # 将结果保存为 Excel 文件
        save_results_to_excel(results, output_path="backtest/backtest.xlsx")

if __name__ == "__main__":
    asyncio.run(main())