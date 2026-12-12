# Notes & Rates API

Курсова робота з дисципліни «Мережні інформаційні технології».
Виконав: Меньок Сергій, група КІСК-12.

Власний API-сервіс для нотаток з офіційними курсами валют НБУ. Розвиток API з лабораторної роботи 5.

- **Сайт:** https://serhii-menok.politechlinux.webuniverseua.com
- **API:** https://api.serhii-menok.politechlinux.webuniverseua.com
- **Сервер:** Microsoft Azure, Ubuntu 24.04, Nginx + systemd
- **Мова:** Python 3, лише стандартна бібліотека (`http.server`), сторонні пакети не потрібні

## Структура

| Файл | Що робить |
|---|---|
| `app.py` | HTTP-сервер, маршрутизація, усі ендпоінти, CORS, версія |
| `auth.py` | Перевірка ключа API, створення та видалення ключів |
| `storage.py` | Зберігання нотаток у `notes.json` |
| `nbu.py` | Зовнішнє джерело: курси НБУ, кеш, поведінка при недоступності |
| `frontend/index.html` | Сайт, що працює з API |
| `deploy/` | Конфіг Nginx, служба systemd, скрипт оновлення |
| `tests/test_api.py` | Автотести |

## Автентифікація

Усі основні ендпоінти потребують заголовка `X-API-Key`. Без ключа або з неправильним ключем відповідь `401`.
Службові ендпоінти (`/`, `/version`, `/health`) працюють без ключа.

Ключі лежать на сервері у `keys.json` (не в git) у вигляді SHA-256 хешів. Керування:

```bash
python3 auth.py new frontend     # створити ключ, показується один раз
python3 auth.py list
python3 auth.py revoke frontend
```

## Карта ендпоінтів

Динамічна версія: `GET /` повертає цей самий перелік у JSON.

### Службові (без ключа)

| Метод | Шлях | Опис |
|---|---|---|
| GET | `/` | Карта ендпоінтів |
| GET | `/version` | `{"version": "1.0.0", "git_commit": "a1b2c3d"}` |
| GET | `/health` | Стан сервісу, сховища і кешу НБУ |

### Основні (потрібен `X-API-Key`)

| # | Метод | Шлях | Приймає | Повертає |
|---|---|---|---|---|
| 1 | GET | `/me` | — | ім'я, група, ім'я ключа |
| 2 | GET | `/notes` | `?q=текст`, `?tag=тег` | `{count, notes: [...]}` |
| 3 | POST | `/notes` | `{"text": "...", "tag": "..."}` | створена нотатка, `201` |
| 4 | GET | `/notes/stats` | — | `{total, pinned, by_tag}` |
| 5 | POST | `/notes/from-rate` | `{"code": "USD"}` | нотатка з поточним курсом, `201` |
| 6 | GET | `/notes/{id}` | — | нотатка або `404` |
| 7 | PUT | `/notes/{id}` | `{"text": "...", "tag": "..."}` (хоча б одне) | змінена нотатка |
| 8 | DELETE | `/notes/{id}` | — | `{"deleted": id}` |
| 9 | POST | `/notes/{id}/pin` | — | нотатка з `pinned: true` |
| 10 | DELETE | `/notes/{id}/pin` | — | нотатка з `pinned: false` |
| 11 | GET | `/rates` | `?q=долар` | усі курси НБУ + `meta` |
| 12 | GET | `/rates/{code}` | — | курс однієї валюти |
| 13 | GET | `/convert` | `?from=USD&to=EUR&amount=100` | `{from, to, amount, result}` |

Коди помилок: `400` некоректні дані, `401` немає ключа, `404` не знайдено, `405` метод не підтримується, `503` НБУ недоступний і кешу немає. Тіло помилки: `{"error": "опис"}`.

### Приклади

```bash
API=https://api.serhii-menok.politechlinux.webuniverseua.com
KEY=ваш_ключ

curl $API/version
curl -i $API/notes                                   # 401
curl -H "X-API-Key: $KEY" $API/notes
curl -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"text":"Здати курсову","tag":"навчання"}' $API/notes
curl -X PUT -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"text":"Захистити курсову"}' $API/notes/1
curl -X DELETE -H "X-API-Key: $KEY" $API/notes/1
curl -H "X-API-Key: $KEY" "$API/convert?from=USD&to=UAH&amount=100"
```

## Зовнішнє джерело даних

Офіційні курси НБУ: `https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json` (без ключа).
Відповідь кешується на 10 хвилин. Якщо НБУ недоступний, API віддає дані з кешу з `"stale": true`, а якщо кешу ще немає — `503`. Нотатки працюють незалежно від НБУ.

## Запуск локально

```bash
python3 auth.py new local
ALLOWED_ORIGINS=http://localhost:5500 python3 app.py   # http://127.0.0.1:8000
python3 -m unittest discover tests                     # тести
```

## Розгортання на сервері

Код розгортається через `git clone`, щоб на сервері була папка `.git` і `/version` міг визначити хеш коміту.

```bash
# 1. Код
cd ~ && git clone https://github.com/<ваш-логін>/notes-api.git
cd notes-api
cp ../<стара-папка-з-лаби-5>/notes.json .    # якщо хочете зберегти старі нотатки
python3 auth.py new frontend                  # ключ для сайту

# 2. Служба (замінює notes-api з лаби 5)
sudo cp deploy/notes-api.service /etc/systemd/system/notes-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now notes-api
sudo systemctl restart notes-api
curl http://127.0.0.1:8000/version

# 3. Nginx (якщо конфіг api з лаби 5 уже є — звірте з deploy/nginx-api.conf)
sudo cp deploy/nginx-api.conf /etc/nginx/sites-available/api
sudo ln -sf /etc/nginx/sites-available/api /etc/nginx/sites-enabled/api
sudo nginx -t && sudo systemctl reload nginx

# 4. Сайт
sudo cp frontend/index.html /var/www/html/index.html
```

Подальші оновлення: `git push` з ноутбука, потім на сервері `./deploy/deploy.sh`.
