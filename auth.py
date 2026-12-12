"""Автентифікація за ключем API.

Ключі зберігаються у файлі keys.json (він НЕ потрапляє в git).
У файлі лежить не сам ключ, а його SHA-256 хеш:
    {"serhii": "5e884898da28...", "frontend": "a665a459..."}
Навіть якщо хтось прочитає keys.json, він не дізнається самих ключів.

Керування ключами з консолі сервера:
    python3 auth.py new <ім'я>      створити ключ (показується один раз)
    python3 auth.py list            перелік імен ключів
    python3 auth.py revoke <ім'я>   видалити ключ
"""
import hashlib
import hmac
import json
import os
import secrets
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KEYS_FILE = os.environ.get("KEYS_FILE", os.path.join(BASE_DIR, "keys.json"))


def hash_key(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def load_keys():
    """Повертає словник {ім'я: хеш}. Файл читається при кожній перевірці,
    тому новий ключ працює одразу, без перезапуску сервісу."""
    try:
        with open(KEYS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_keys(keys):
    tmp = KEYS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keys, f, indent=2, ensure_ascii=False)
    os.chmod(tmp, 0o600)          # читати може лише власник
    os.replace(tmp, KEYS_FILE)


def check(key):
    """Повертає ім'я ключа, якщо ключ правильний, інакше None."""
    if not key:
        return None
    h = hash_key(key)
    for name, stored in load_keys().items():
        # compare_digest порівнює за сталий час (захист від timing-атак)
        if hmac.compare_digest(h, stored):
            return name
    return None


def create_key(name):
    keys = load_keys()
    key = secrets.token_urlsafe(32)   # криптографічно випадковий рядок
    keys[name] = hash_key(key)
    save_keys(keys)
    return key


def main(argv):
    if len(argv) >= 3 and argv[1] == "new":
        key = create_key(argv[2])
        print(f"Ключ для '{argv[2]}' (збережіть, повторно не показується):\n{key}")
    elif len(argv) == 2 and argv[1] == "list":
        for name in load_keys():
            print(name)
    elif len(argv) >= 3 and argv[1] == "revoke":
        keys = load_keys()
        if keys.pop(argv[2], None) is None:
            print("Такого ключа немає")
            return 1
        save_keys(keys)
        print(f"Ключ '{argv[2]}' видалено")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
