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

Для публикации используйте HTTPS: установщик по умолчанию включает `Secure` для JWT-cookie, а HTTP-конфигурация до настройки сертификата не отдаёт приложение.

1. Направьте DNS домена на сервер и откройте входящие порты 80 и 443. Подготовьте конфигурацию и базу от имени пользователя, под которым будет работать приложение:

```bash
python3 install.py --domain todo.example.com
```

2. Установите Nginx и Certbot, затем подключите и включите сгенерированный HTTP-шаблон (`deploy/nginx.conf`). Он отдаёт только путь ACME challenge:

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/todo-list
sudo ln -s /etc/nginx/sites-available/todo-list /etc/nginx/sites-enabled/todo-list
sudo nginx -t
sudo systemctl reload nginx
```

Создайте каталог challenge и получите сертификат через webroot:

```bash
sudo mkdir -p /var/www/certbot/.well-known/acme-challenge
sudo certbot certonly --webroot -w /var/www/certbot -d todo.example.com
```

3. После получения сертификата сгенерируйте HTTPS-конфигурацию. Выполняйте `sudo` из shell пользователя приложения (не входя в root-shell), чтобы сервис запускался от этого пользователя:

```bash
sudo python3 install.py --domain todo.example.com --https --install-systemd
```

Обновите конфигурацию Nginx, проверьте её и перезагрузите Nginx:

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/todo-list
sudo nginx -t
sudo systemctl reload nginx
```

HTTP перенаправляет на HTTPS, кроме пути ACME challenge, необходимого для автоматического продления сертификата. Не включайте `--insecure-cookies` для публичного сайта.

Для локальной разработки на loopback-адресе запустите `python3 server.py`; без production `.env` Secure-cookie автоматически отключён только для loopback-хоста. При первоначальном локальном создании `.env` используйте `python3 install.py --insecure-cookies`.

## Тесты

```bash
python -m unittest discover -s tests -v
node --test tests/store.test.js
```
