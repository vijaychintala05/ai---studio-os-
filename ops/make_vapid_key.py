"""Make the key that lets StudioOS send phone alerts. Run: python ops/make_vapid_key.py
Add the printed line to the server's settings file yourself. Keep it private, like a password; never commit it."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studioos.web_push import new_private_key  # noqa: E402

print('STUDIOOS_VAPID_PRIVATE_KEY=' + new_private_key())
