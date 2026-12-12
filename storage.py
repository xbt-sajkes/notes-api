"""Зберігання нотаток у файлі notes.json (як у лабораторній 5).

Кожна нотатка:
    {"id": 1, "text": "...", "tag": "навчання", "pinned": false,
     "created_at": "2026-12-12T10:00:00Z", "updated_at": "..."}
"""
import json
import os
import threading
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NoteStore:
    def __init__(self, path):
        self.path = path
        # Сервер багатопотоковий, тому запис у файл захищено замком,
        # щоб два одночасні POST не перезаписали зміни один одного.
        self.lock = threading.Lock()

    # ---------- робота з файлом ----------
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                notes = json.load(f)
        except FileNotFoundError:
            return []
        # Сумісність зі старим notes.json з лаби 5, де були лише id і text
        for n in notes:
            n.setdefault("tag", "")
            n.setdefault("pinned", False)
            n.setdefault("created_at", n.pop("created", None))  # у лабі 5 поле звалося created
            n.setdefault("updated_at", n["created_at"])
        return notes

    def _save(self, notes):
        # Пишемо у тимчасовий файл і атомарно підміняємо,
        # щоб при збої не лишився наполовину записаний notes.json
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(notes, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ---------- операції ----------
    def list(self, q=None, tag=None):
        with self.lock:
            notes = self._load()
        if q:
            notes = [n for n in notes if q.lower() in n["text"].lower()]
        if tag:
            notes = [n for n in notes if n["tag"] == tag]
        # закріплені нагорі, далі новіші
        notes.sort(key=lambda n: (not n["pinned"], -n["id"]))
        return notes

    def get(self, note_id):
        with self.lock:
            for n in self._load():
                if n["id"] == note_id:
                    return n
        return None

    def create(self, text, tag=""):
        with self.lock:
            notes = self._load()
            note = {
                "id": max((n["id"] for n in notes), default=0) + 1,
                "text": text,
                "tag": tag,
                "pinned": False,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
            notes.append(note)
            self._save(notes)
            return note

    def update(self, note_id, **fields):
        with self.lock:
            notes = self._load()
            for n in notes:
                if n["id"] == note_id:
                    n.update({k: v for k, v in fields.items() if v is not None})
                    n["updated_at"] = now_iso()
                    self._save(notes)
                    return n
        return None

    def delete(self, note_id):
        with self.lock:
            notes = self._load()
            kept = [n for n in notes if n["id"] != note_id]
            if len(kept) == len(notes):
                return False
            self._save(kept)
            return True

    def stats(self):
        with self.lock:
            notes = self._load()
        tags = {}
        for n in notes:
            name = n["tag"] or "(без тегу)"
            tags[name] = tags.get(name, 0) + 1
        return {
            "total": len(notes),
            "pinned": sum(1 for n in notes if n["pinned"]),
            "by_tag": tags,
        }

    def is_readable(self):
        try:
            with self.lock:
                self._load()
            return True
        except (OSError, ValueError):
            return False
