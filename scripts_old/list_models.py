"""
获取当前 API Key 可用的模型列表

运行方式：
    uv run list_models.py
"""

import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

if not os.getenv("OPENAI_API_KEY"):
    sys.exit("错误：未找到 OPENAI_API_KEY，请在 .env 中配置")

client = OpenAI()

models = sorted(client.models.list().data, key=lambda m: m.id)

for m in models:
    print(m.id)
