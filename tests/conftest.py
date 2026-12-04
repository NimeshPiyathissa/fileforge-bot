import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # handler tests share test_handlers' dispatcher

os.environ["BOT_NO_DOTENV"] = "1"
os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_FOR_UNIT_TESTS_ONLY_xxxxxxxx")
os.environ.setdefault("DEFAULT_UPLOAD", "Gdrive API")
os.environ.setdefault("ENCRYPTION_KEY", "")
os.environ["PREMIUM_SESSION"] = ""

MENTION = '<a href="tg://user?id=1">THESH</a>'
