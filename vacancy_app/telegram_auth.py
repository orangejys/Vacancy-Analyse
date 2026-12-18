"""Проверка Telegram initData и квоты AI-объяснений."""

import hashlib
import hmac
import json
import time
from collections import defaultdict, deque
from threading import Lock
from urllib.parse import parse_qsl


def verify_init_data(raw: str, bot_token: str, now=None) -> int:
    """Проверка HMAC для Telegram; никогда не доверяй initDataUnsafe как аутентификации."""
    if not raw or len(raw) > 16000 or not bot_token:
        raise ValueError("Открой приложение через Telegram-бота")
    pairs = parse_qsl(raw, keep_blank_values=True)
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError("Повторяющиеся поля Telegram")
    provided = data.pop("hash", "")
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, provided):
        raise ValueError("Не удалось подтвердить Telegram-подпись")
    timestamp = time.time() if now is None else now
    age = timestamp - int(data.get("auth_date", 0))
    if not -30 <= age <= 3600:
        raise ValueError("Открой Mini App заново: сессия истекла")
    user_id = json.loads(data.get("user", "{}"))["id"]
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        raise ValueError("Нет Telegram user ID")
    return user_id


class LLMLimiter:
    """Защита демо-режима: 3 запроса в минуту на пользователя, всего 100 вызовов в сутки на процесс."""
    def __init__(self):
        """Подготовить счётчики запросов и блокировку."""
        self.users = defaultdict(deque)
        self.day = None
        self.total = 0
        self.lock = Lock()

    def take(self, user_id):
        """Учесть запрос пользователя или сообщить о превышении квоты."""
        now = time.time()
        with self.lock:
            day = int(now // 86400)
            if self.day != day:
                self.day, self.total = day, 0
                self.users.clear()
            window = self.users[user_id]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= 3 or self.total >= 100:
                raise ValueError("Лимит AI-объяснений исчерпан. Поиск по базе продолжает работать")
            window.append(now)
            self.total += 1
