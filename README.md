# Запуск на Windows

1. Встановіть Python 3.12 з python.org.
2. У @BotFather: `/newbot`, скопіюйте токен. У налаштуваннях бота увімкніть Business Mode (Secretary Mode).
3. У PowerShell, у теці проєкту:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Заповніть `BOT_TOKEN` та `OWNER_ID`.

4. Тунель (в окремому вікні) — один із варіантів:

```powershell
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8000
```

або `ngrok http 8000` (спершу `ngrok config add-authtoken <токен>`).

5. Отриману HTTPS-адресу впишіть у `WEBAPP_URL`, потім запустіть:

```powershell
.\.venv\Scripts\python bot.py
```

6. Напишіть боту `/start`, далі в Telegram: Налаштування → Автоматизація чатів (або Telegram Business → Чат-боти) → додайте бота.

Адреса швидкого тунелю cloudflared змінюється після перезапуску: оновіть `.env` і перезапустіть бота.

# Деплой на Render

1. Завантажте код у приватний GitHub-репозиторій (без `.env`).
2. New → Web Service. Build: `pip install -r requirements.txt`. Start: `python bot.py`.
3. Environment: `PYTHON_VERSION=3.12.8`, `BOT_TOKEN`, `OWNER_ID`, `WEBAPP_URL` (адреса сервісу). `PORT` Render задає сам.
4. Додайте Persistent Disk з mount path `/var/data`, `DB_PATH=/var/data/archive.db`, `MEDIA_DIR=/var/data/media`. Без диска база зникне після перезапуску. Диск потребує платного тарифу, а безкоштовний сервіс ще й засинає.

Запускайте лише один екземпляр бота (інакше буде конфлікт polling).

# Обмеження та приватність

- Архівуються лише повідомлення, отримані після підключення.
- Одноразові (1 перегляд / TTL) та захищені медіа не перехоплюються.
- Reply на звичайне фото, відео, голосове чи кружок надсилає копію з архіву.
- В архіві є особисті дані співрозмовників: повідомте їх про архівування, обмежте доступ і не поширюйте записи.
- Ігнорування чату не видаляє вже збережене.

# Оновлення до версії 2 (замінює суперечливі пункти вище)

1. Зупиніть бота. Додайте в `.env` `ADMIN_IDS`, `RETENTION_HOURS`, `TIMEZONE`; `OWNER_ID` залиште: міграція переносить за ним старі налаштування.
2. `pip install -r requirements.txt`, потім `python migrate.py`.
3. **Увага:** `python bot.py` видалить записи, старші за `RETENTION_HOURS` (24). `0` вимикає очистку.
4. Копія `archive.db.bak` містить листування: видаліть її після перевірки.

Бот тепер відкритий для всіх: кожен бачить лише свій архів. Адмін бачить статистику та список користувачів, але не повідомлення (власник сервера має доступ до бази).
