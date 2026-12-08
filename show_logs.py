"""Читает последние 20 событий бота. Пример: python show_logs.py --category отправка

Можно запускать, пока бот работает. Читает файл из DB_PATH как гость: ничего не создаёт
и не изменяет. Ключи VK и ПоискКино не нужны.
"""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from config import get_db_path


def main() -> int:
    """Разбирает необязательные фильтры, выводит строки от свежих к старым."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", help="показать одну категорию, например отправка")
    parser.add_argument("--user", type=int, help="показать события одного пользователя VK")
    args = parser.parse_args()
    path = get_db_path()
    if path == ":memory:":
        print("База работает в памяти: из другого процесса журнал не виден. Для живого бота задай файл в DB_PATH.")
        return 1
    try:
        # mode=ro — только чтение. В отличие от обычного connect() опечатка в пути не
        # создаст пустой файл, который можно ошибочно принять за рабочую базу.
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='event_log'").fetchone()
            if not exists:
                print("В этой базе пока нет event_log. Запусти обновлённый main.py с тем же DB_PATH.")
                return 1
            filters, params = [], []
            if args.category is not None:
                filters.append("category = ?")
                params.append(args.category)
            if args.user is not None:
                filters.append("vk_id = ?")
                params.append(args.user)
            # Склеиваем только заранее заданные условия. Пользовательские значения в SQL
            # подставляет SQLite через ?, в том числе когда включены оба фильтра сразу.
            where = " WHERE " + " AND ".join(filters) if filters else ""
            rows = conn.execute(
                "SELECT created_at, vk_id, message_id, command, category, event, error_type FROM event_log"
                + where + " ORDER BY id DESC LIMIT 20", params
            ).fetchall()
    except sqlite3.Error as error:
        print(f"Не удалось прочитать базу {path}: {error}. Проверь DB_PATH и запуск бота.")
        return 1
    if not rows:
        print("Нет подходящих записей. В живом режиме напиши боту «фильм» или убери фильтры.")
    for row in rows:
        error = f" | {row['error_type']}" if row['error_type'] else ""
        print(f"{row['created_at']} UTC | {row['category']} | vk_id={row['vk_id']} "
              f"msg={row['message_id']} | {row['command'] or '—'} | {row['event']}{error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
