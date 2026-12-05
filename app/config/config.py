import os

from dotenv import load_dotenv

load_dotenv()

if not os.getenv("OPENAI_API_KEY"):
    raise RuntimeError("No API key configured")


class Config:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    TOGETHER_API_KEY = os.getenv("TOGETHER_API_KEY")
    E2B_API_KEY = os.getenv("E2B_API_KEY")

    CHAT_PROVIDER = "anthropic"
    MODEL = "claude-sonnet-5-5"
    TEMPERATURE = 1.0

    SANDBOX_TIMEOUT = 3600
    SANDBOX_REFRESH_INTERVAL = 600

    COMMAND_TIMEOUT = 300

    SANDBOX_WORKSPACE_ROOT = "/home/user"
