"""Repository (репозиторий) скрывает SQL за понятными Python-методами. Engine просит
get_shown_ids(vk_id), не зная схемы таблиц; модуль записывает показы через write_shown_ids() только
после отправки. Каталог общий, история и предпочтения привязаны к человеку.
"""

import json
import sqlite3
from typing import List, Optional, Set

from modules.movies.models import Movie


class MovieRepository:
    """Слой хранения модуля фильмов. Объекты Movie превращаются в строки SQLite и обратно
    здесь; оценки сортирует стратегия, сообщения отправляет VK-шлюз.
    """

    def __init__(self, conn: sqlite3.Connection):
        """Получает существующее соединение Database и создаёт недостающие таблицы. Соединение
        закрывает владелец, а не репозиторий.
        """
        # Переиспользуем подключение ядра — одно на всё приложение.
        self._conn = conn
        self._init_schema()

    def _init_schema(self) -> None:
        """Готовит четыре таблицы: каталог, жанры пользователя, показанные фильмы
        и список «позже». Обработанные команды всех модулей хранит ядро.
        """
        # Как читать SQL ниже: INTEGER/TEXT/REAL — типы колонок; NOT NULL запрещает
        # отсутствующее значение; DEFAULT — значение по умолчанию. REFERENCES указывает
        # связь с другой таблицей. Это соединение явно не включает проверку внешних ключей
        # командой PRAGMA foreign_keys=ON. Ссылку на фильм в истории поэтому создаём после
        # того, как сам фильм сохранён в каталоге.
        self._conn.executescript(
            # PRIMARY KEY (vk_id, genre) запрещает повтор одной пары, но разрешает одному
            # человеку несколько жанров. В истории действует тот же принцип для пары
            # «человек + фильм».
            """
            CREATE TABLE IF NOT EXISTS movie_user_genres (
                vk_id INTEGER NOT NULL REFERENCES users(vk_id),
                genre TEXT NOT NULL,
                PRIMARY KEY (vk_id, genre)
            );

            CREATE TABLE IF NOT EXISTS movies (
                kinopoisk_id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                type TEXT DEFAULT 'unknown',
                rating REAL DEFAULT 0.0,
                votes INTEGER DEFAULT 0,
                genres TEXT DEFAULT '[]',
                description TEXT DEFAULT '',
                poster_url TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS user_shown_movies (
                vk_id INTEGER NOT NULL REFERENCES users(vk_id),
                kinopoisk_id INTEGER NOT NULL REFERENCES movies(kinopoisk_id),
                shown_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (vk_id, kinopoisk_id)
            );

            CREATE TABLE IF NOT EXISTS user_waiting_list (
                vk_id INTEGER NOT NULL REFERENCES users(vk_id),
                kinopoisk_id INTEGER NOT NULL REFERENCES movies(kinopoisk_id),
                added_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (vk_id, kinopoisk_id)
            );
            """
        )

    def get_catalog(self) -> List[Movie]:
        """Возвращает весь локальный каталог в виде списка Movie, сначала по рейтингу, затем по
        голосам. Лимита 50 здесь нет: важный кандидат может находиться дальше первых 50
        строк.
        """
        # ORDER BY ... DESC означает «по убыванию». SQL готовит каталог целиком; личный
        # лимит и исключение уже показанных остаются у Engine.
        rows = self._conn.execute(
            "SELECT * FROM movies ORDER BY rating DESC, votes DESC"
        ).fetchall()

        # fetchall() даёт строки, а этой короткой записью мы вызываем _row_to_movie для
        # каждой строки. При пустой таблице результат — [].
        return [self._row_to_movie(r) for r in rows]

    # ------------------------------------------------------------------
    # Предпочтения пользователя (жанры)
    # ------------------------------------------------------------------

    def get_user_genres(self, vk_id: int) -> List[str]:
        """Читает все жанры конкретного пользователя в алфавитном порядке. Если предпочтений
        нет, возвращает пустой список, который допустим для обеих стратегий.
        """
        rows = self._conn.execute(
            "SELECT genre FROM movie_user_genres WHERE vk_id = ? ORDER BY genre",
            (vk_id,),
        ).fetchall()
        # r['genre'] берёт значение одной колонки. Список будет содержать строки, а не
        # объекты sqlite3.Row.
        return [r["genre"] for r in rows]

    def set_user_genres(self, vk_id: int, genres: List[str]) -> None:
        """Заменяет весь набор жанров одного пользователя за одну транзакцию. Перед вызовом
        нужен пользователь в users. Команда «фильм» эти настройки читает, но не изменяет.
        """
        # Сначала удаляем старый список этого человека, потом вставляем новый. Если в одной
        # вставке ошибка, прежние жанры не должны исчезнуть наполовину.
        with self._conn:  # транзакция: delete+insert атомарны
            self._conn.execute(
                "DELETE FROM movie_user_genres WHERE vk_id = ?", (vk_id,)
            )
            # executemany выполняет один шаблон SQL для последовательности наборов
            # значений. Пустой список после DELETE означает «очистить предпочтения».
            self._conn.executemany(
                "INSERT INTO movie_user_genres (vk_id, genre) VALUES (?, ?)",
                [(vk_id, g) for g in genres],
            )

    # ------------------------------------------------------------------
    # Кэш фильмов
    # ------------------------------------------------------------------

    def _upsert_movie(self, movie: Movie) -> None:
        """Записывает одну полную карточку по kinopoisk_id, в том числе обновлённые поля
        фильма. Транзакцией управляет вызывающий метод, чтобы целая пачка сохранилась
        вместе.
        """
        # INSERT OR REPLACE в SQLite при совпадении первичного ключа заменяет прежнюю
        # строку новой. Здесь каждый раз передаём все поля карточки.
        self._conn.execute(
            """
            INSERT OR REPLACE INTO movies
                (kinopoisk_id, title, type, rating, votes,
                 genres, description, poster_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                movie.kinopoisk_id,
                movie.title,
                movie.type,
                movie.rating,
                movie.votes,
                # ensure_ascii=False — чтобы «фантастика» хранилась читаемо
                json.dumps(movie.genres, ensure_ascii=False),
                movie.description,
                movie.poster_url,
            ),
        )

    def save_movie(self, movie: Movie) -> None:
        """Сохраняет одну карточку в собственной транзакции. Обёртка нужна, например,
        демонстрации с одним фильмом.
        """
        # Тот же _upsert_movie применяют и save_movies, и список «посмотрю позже»: способ
        # сериализации фильма определён в одном месте.
        with self._conn:
            self._upsert_movie(movie)

    def save_movies(self, movies: List[Movie]) -> None:
        """Сохраняет полученную пачку за одну транзакцию. Добавление фильма в общий каталог не
        означает, что кто-либо получил его в VK.
        """
        with self._conn:
            for movie in movies:
                self._upsert_movie(movie)

    def _row_to_movie(self, row) -> Movie:
        """Собирает Movie из строки SQLite, обращаясь к колонкам по имени. Обратная операция к
        _upsert_movie: особенно заметна на списке жанров.
        """
        return Movie(
            kinopoisk_id=row["kinopoisk_id"],
            title=row["title"],
            type=row["type"],
            rating=row["rating"],
            votes=row["votes"],
            # SQLite хранит genres как текст JSON. json.loads возвращает Python-список; при
            # записи json.dumps делал обратное.
            genres=json.loads(row["genres"]),
            description=row["description"],
            poster_url=row["poster_url"],
        )

    def get_movie(self, kinopoisk_id: int) -> Optional[Movie]:
        """Ищет один фильм по ID. При совпадении возвращает объект Movie; если записи нет —
        None, а не пустой фильм.
        """
        row = self._conn.execute(
            "SELECT * FROM movies WHERE kinopoisk_id = ?", (kinopoisk_id,)
        ).fetchone()
        # Выражение A if условие else B выбирает значение. Нельзя передать None в
        # _row_to_movie: там ожидаются именованные колонки.
        return self._row_to_movie(row) if row is not None else None

    # ------------------------------------------------------------------
    # История показов
    # ------------------------------------------------------------------

    def get_shown_ids(self, vk_id: int) -> Set[int]:
        """Возвращает множество ID фильмов, уже отправленных этому человеку. «Показан» здесь
        значит «VK подтвердил отправку», а не «человек посмотрел фильм».
        """
        rows = self._conn.execute(
            "SELECT kinopoisk_id FROM user_shown_movies WHERE vk_id = ?",
            (vk_id,),
        ).fetchall()
        # Фигурные скобки в этом выражении создают set, а не словарь. Для каждого кандидата
        # Engine быстро проверяет «есть ли его ID среди отправленных?».
        return {r["kinopoisk_id"] for r in rows}

    def mark_movies_shown(self, vk_id: int, kinopoisk_ids: List[int]) -> None:
        """Отдельная запись, например для самопроверки без отправки в VK."""
        with self._conn:
            self.write_shown_ids(vk_id, kinopoisk_ids)

    def write_shown_ids(self, vk_id: int, kinopoisk_ids: List[int]) -> None:
        """Записывает пары человек/фильм внутри транзакции вызывающего.

        Здесь намеренно нет with или commit. В рабочем боте транзакцией владеет
        Database.confirm_reply: при сбое откатятся и показы, и отметка команды.
        """
        self._conn.executemany(
            "INSERT OR IGNORE INTO user_shown_movies (vk_id, kinopoisk_id) VALUES (?, ?)",
            [(vk_id, movie_id) for movie_id in kinopoisk_ids],
        )

    # ------------------------------------------------------------------
    # Список ожидания
    # ------------------------------------------------------------------

    def add_to_waiting_list(self, vk_id: int, movie: Movie) -> None:
        """Кладёт фильм в каталог и сохраняет ссылку на него в личном списке «посмотрю позже».
        Метод существует, но у текущего VK-бота нет команды для списка.
        """
        # В одной транзакции создаём/обновляем карточку, затем сохраняем пару ID, чтобы
        # заголовок и рейтинг не дублировались в личном списке.
        with self._conn:
            self._upsert_movie(movie)
            self._conn.execute(
                "INSERT OR IGNORE INTO user_waiting_list (vk_id, kinopoisk_id) VALUES (?, ?)",
                (vk_id, movie.kinopoisk_id),
            )

    def get_waiting_list(self, vk_id: int) -> List[Movie]:
        """Возвращает отложенные фильмы по времени добавления. Для получения названий и оценок
        объединяет личные ссылки с общим каталогом.
        """
        # w и m в запросе — короткие имена таблиц. JOIN находит карточку по совпадению
        # kinopoisk_id, WHERE оставляет список выбранного человека.
        rows = self._conn.execute(
            """
            SELECT m.*
            FROM user_waiting_list w
            JOIN movies m ON m.kinopoisk_id = w.kinopoisk_id
            WHERE w.vk_id = ?
            ORDER BY w.added_at
            """,
            (vk_id,),
        ).fetchall()
        return [self._row_to_movie(r) for r in rows]

    def remove_from_waiting_list(self, vk_id: int, kinopoisk_id: int) -> None:
        """Убирает из личного списка только связь пользователя с этим фильмом. Сам фильм в
        каталоге и записи истории показов не удаляются.
        """
        with self._conn:
            # В DELETE нужны оба ID, иначе можно затронуть чужой список или все записи
            # одного пользователя.
            self._conn.execute(
                "DELETE FROM user_waiting_list WHERE vk_id = ? AND kinopoisk_id = ?",
                (vk_id, kinopoisk_id),
            )


# --- Самопроверка репозитория ---
if __name__ == "__main__":
    import os
    from core.database import Database

    # Ручная самопроверка пересоздаёт test_movie_repo.sqlite в текущей папке и затем
    # удаляет его. Это специальный тестовый файл, не рабочая база бота.
    TEST_DB = "test_movie_repo.sqlite"
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)

    # Порядок важен: сначала ядро (users), потом репозиторий
    db = Database(TEST_DB)
    repo = MovieRepository(db.connection)

    db.ensure_user(1)
    repo.set_user_genres(1, ["фантастика", "драма"])
    print("Жанры:", repo.get_user_genres(1))

    movie = Movie(kinopoisk_id=100, title="Интерстеллар",
                  rating=8.6, votes=500000, genres=["фантастика", "драма"])
    repo.add_to_waiting_list(1, movie)
    print("Ожидание:", [m.title for m in repo.get_waiting_list(1)])

    repo.mark_movies_shown(1, [100])
    print("Показано:", repo.get_shown_ids(1))

    db.close()
    os.remove(TEST_DB)
    print("✓ Проверки MovieRepository прошли")
