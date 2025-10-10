import asyncio
import json
import re
from pathlib import Path

from openpyxl import Workbook, load_workbook
from playwright.async_api import async_playwright

from utils.x_scrapy import context_add_cookies, get_tweet_data


def sanitize_sheet_name(name: str) -> str:
    raw = name.strip()
    if "@" in raw:
        candidate = raw.split("@")[-1].strip()
        if candidate:
            raw = candidate
    sanitized = re.sub(r'[:\/*?\[\]/]', '_', raw)
    sanitized = sanitized[:31]
    return sanitized or "Sheet"


# 输出结果到 Excel

def save_results_to_excel(results, output_path: str = "backtest/backtest.xlsx") -> None:
    output_file = Path(output_path)

    if output_file.exists():
        wb = load_workbook(output_file)
    else:
        wb = Workbook()
        default_sheet = wb.active
        if default_sheet and default_sheet.title == "Sheet":
            wb.remove(default_sheet)

    for r in results:
        for tweet in r["tweets"]:
            if "error" in tweet:
                continue

            author = tweet["author"]
            publish_time = tweet["publish_time"]
            publish_url = tweet["publish_url"]
            publish_content = tweet["publish_content"]

            sheet_name = sanitize_sheet_name(author)
            if sheet_name not in wb.sheetnames:
                ws = wb.create_sheet(title=sheet_name)
                ws.append(["时间", "作者", "链接", "内容"])
            else:
                ws = wb[sheet_name]

            ws.append([publish_time, author, publish_url, publish_content])

    wb.save(output_file)
    print(f"数据已保存到：{output_file.absolute()}")


async def main() -> None:
    base_dir = Path(__file__).resolve().parent.parent
    cookies_path = base_dir / "cookies.json"
    kol_list_path = base_dir / "kol_list.jsonl"

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context()
        await context_add_cookies(cookies_path, context)

        urls = []
        with open(kol_list_path, "r", encoding="utf-8") as f:
            for line in f:
                data = json.loads(line)
                username = data.get("username")
                if username:
                    urls.append(f"https://x.com/{username}")

        semaphore = asyncio.Semaphore(1)

        async def sem_task(i: int, url: str):
            async with semaphore:
                return await get_tweet_data(
                    context=context,
                    url=url,
                    tweet_limit=None,
                    time_limit=20250101,
                )

        tasks = [
            asyncio.create_task(sem_task(i, url), name=f"Task-{i}-{url}")
            for i, url in enumerate(urls)
        ]

        results = await asyncio.gather(*tasks)
        save_results_to_excel(results, output_path="backtest/backtest.xlsx")


if __name__ == "__main__":
    asyncio.run(main())
