# Narrative Sniffer（叙事嗅探器）

## 部署步骤
1. 安装依赖：  
   ```bash
   uv sync
   ```
1.  安装 Playwright 所需浏览器：

    ```bash
    uv run playwright install
    ```

2.  确保 `cookies.json` 文件中包含有效的 **X（Twitter）登录会话 cookies**。

3.  在 `kol_list.txt` 文件中填入要监听的账户，每行一个用户名（不需要加 `@`）。

------

## 使用方法

运行监听程序：

```bash
uv run python main.py --interval 3600
```

说明：

-   **`data/tweets.xlsx`**：存储每个账户的推文文本，每个账号对应一个工作表。
-   **`state/processed_tweets.json`** 与 **`state/tokens.json`**：在多次运行之间保存监听状态。
-   **`alarm.txt`**：当某个代币满足以下两个条件时，会记录警报信息：
    1.  “新”代币（过去 7 天未出现过）；
    2.  “热”代币（同一轮监听中被 ≥3 个 KOL 提及）。

------

可以根据需要调整 `--interval` 参数（单位：秒）来控制轮询频率。
