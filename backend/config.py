"""SlimTrack Backend Configuration"""

import os

# LLM API Configuration
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://token.sensenova.cn/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "sensenova-6.7-flash-lite")

# Server
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

# Agent
MAX_TOKENS_DEFAULT = 300       # short reply
MAX_TOKENS_DETAILED = 1500    # detailed reply
TEMPERATURE = 0.7
