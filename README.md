# Список задач (To-Do List)

Веб-приложение для управления задачами с персональными аккаунтами, JWT-сессиями и хранением данных в SQLite на сервере Python.

## Возможности

- Регистрация и вход пользователей с индивидуальным списком задач для каждого аккаунта
- Сессии на базе подписанных `HS256` JWT-токенов (в `HttpOnly; SameSite=Lax` cookie и с поддержкой заголовка `Authorization: Bearer`)
- Добавление, отметка выполнения, удаление отдельных задач и очистка выполненных
- Фильтрация списка (`Все`, `Активные`, `Выполненные`)
- Автономная работа на стандартной библиотеке Python 3.10+ (без внешних зависимостей) и поддержка WSGI (`server:application` для Gunicorn/Waitress)
- Поддержка локального режима через `localStorage` при прямом открытии [`index.html`](index.html)

## Установка и запуск на сервере

1. Подготовьте конфигурацию (`.env` со сгенерированным `TODO_JWT_SECRET`), базу данных SQLite и шаблоны `systemd` / `Nginx`:

```bash
python install.py
```

Для установки на Linux-сервере с автозапуском через `systemd` и доменом для Nginx:

```bash
sudo python3 install.py --domain todo.example.com --secure-cookies --install-systemd
```

2. Запустите сервер:

```bash
python server.py
```

Или через WSGI-сервер (например, Gunicorn):

```bash
gunicorn --workers 2 --bind 127.0.0.1:8000 server:application
```

## Тесты

```bash
python -m unittest discover -s tests -v
node --test tests/store.test.js
```
