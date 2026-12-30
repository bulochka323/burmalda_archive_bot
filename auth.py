import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qsl

from fastapi import Depends, Header, HTTPException

import config
import db


async def current_user(authorization: str = Header("")):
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
    u = await db.touch(SimpleNamespace(id=user_id, username=user.get("username"), first_name=user.get("first_name")))
    if u["is_banned"]:
        raise HTTPException(403, "Доступ заблокирован")
    return user


async def admin_user(user: dict = Depends(current_user)):
    if user["id"] not in config.ADMIN_IDS:
        raise HTTPException(403, "Только для администраторов")
    return user
