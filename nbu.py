"""Зовнішнє джерело даних: офіційні курси валют Національного банку України.

API НБУ відкрите, ключ не потрібен:
    https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json
Відповідь — масив об'єктів:
    {"r030": 840, "txt": "Долар США", "rate": 41.5, "cc": "USD", "exchangedate": "12.12.2026"}

Що робимо, якщо НБУ недоступний:
  1. Відповідь кешується в пам'яті на CACHE_TTL секунд, тож НБУ не смикається
     на кожен запит.
  2. Якщо НБУ не відповів (таймаут, помилка мережі, кривий JSON), а в кеші є
     старі дані — віддаємо їх з позначкою "stale": true.
  3. Якщо кешу немає взагалі — кидаємо SourceUnavailable, і API відповідає 503.
"""
import json
import threading
import time
import urllib.request
from datetime import datetime, timezone

NBU_URL = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json"
CACHE_TTL = 600        # 10 хвилин; НБУ оновлює курс раз на день
TIMEOUT = 5            # секунд чекаємо відповіді НБУ

_lock = threading.Lock()
_cache = {"rates": None, "fetched_at": 0.0, "last_error": None}


class SourceUnavailable(Exception):
    pass


def _fetch():
    """Завантажує курси з НБУ і повертає словник {"USD": {...}, ...}."""
    req = urllib.request.Request(NBU_URL, headers={"User-Agent": "notes-api/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("НБУ повернув неочікувану відповідь")
    rates = {}
    for item in data:
        rates[item["cc"]] = {
            "code": item["cc"],
            "name": item["txt"],
            "rate": item["rate"],      # скільки гривень за 1 одиницю валюти
            "date": item["exchangedate"],
        }
    return rates


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def get_rates():
    """Повертає (rates, meta). meta описує, звідки дані: свіжі чи з кешу."""
    with _lock:
        now = time.time()
        if _cache["rates"] and now - _cache["fetched_at"] < CACHE_TTL:
            return _cache["rates"], {"source": "cache", "stale": False,
                                     "fetched_at": _iso(_cache["fetched_at"])}
        try:
            rates = _fetch()
        except Exception as e:  # мережа, таймаут, поганий JSON — усе це "недоступний"
            _cache["last_error"] = f"{type(e).__name__}: {e}"
            if _cache["rates"]:
                return _cache["rates"], {"source": "cache", "stale": True,
                                         "fetched_at": _iso(_cache["fetched_at"]),
                                         "error": _cache["last_error"]}
            raise SourceUnavailable(_cache["last_error"])
        _cache.update(rates=rates, fetched_at=now, last_error=None)
        return rates, {"source": "nbu", "stale": False, "fetched_at": _iso(now)}


def status():
    """Стан кешу для /health (сам НБУ тут не викликаємо)."""
    return {
        "cached": _cache["rates"] is not None,
        "fetched_at": _iso(_cache["fetched_at"]),
        "last_error": _cache["last_error"],
    }
