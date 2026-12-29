import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException

import config


def owner(authorization: str = Header("")):
    try:
        data = dict(parse_qsl(authorization.removeprefix("tma "), strict_parsing=True))
        received = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        valid = hmac.compare_digest(expected.encode(), received.encode())
        fresh = time.time() - int(data["auth_date"]) < 86400
        user = json.loads(data["user"])
        user_id = user["id"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Відкрийте застосунок через Telegram")
    if not valid or not fresh:
        raise HTTPException(401, "Сесія недійсна, відкрийте застосунок знову")
    if user_id != config.OWNER_ID:
        raise HTTPException(403, "Доступ лише для власника")
    return user
