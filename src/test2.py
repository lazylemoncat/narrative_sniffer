import requests

url = "https://api.coingecko.com/api/v3/ping"
headers = {
    "x-cg-demo-api-key": "CG-W6bgvcoN7RRWrjumvQ34kfa7"  # 替换为你的真实 API Key
}

response = requests.get(url, headers=headers)

if response.status_code == 200:
    print("✅ 请求成功")
    print(response.json())  # 打印返回结果
else:
    print(f"❌ 请求失败，状态码: {response.status_code}")
    print(response.text)
