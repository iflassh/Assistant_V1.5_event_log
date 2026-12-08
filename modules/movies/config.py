"""Настройки конкретно модуля фильмов. Здесь живут пороги качества и адрес ПоискКино. Настройки
сообщества VK и путь к общей базе находятся в config.py в корне.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class MovieSettings:
    """Одно неизменяемое после создания описание настроек. При ручном создании MovieSettings()
    берутся значения по умолчанию; .env читается отдельной функцией.
    """

    # --- Фильтрация ---
    min_rating: float = 6.5
    min_votes: int = 100

    # --- Поведение ---
    # Поле оставлено от раннего плана «в день». Суточного счётчика нет: текущие три фильма
    # на сообщение задаёт limit=3 в modules/movies/commands.py.
    movies_per_day: int = 3

    # --- API ---
    # repr=False не показывает api_key в обычном представлении объекта. Сам ключ всё равно
    # находится в памяти клиента.
    api_key: str = field(default="", repr=False)
    base_url: str = "https://api.poiskkino.dev/v1.5"


def load_movie_settings() -> MovieSettings:
    """Берёт значения из переменных окружения с локальным .env и возвращает MovieSettings. Если
    порог записан не числом, преобразование поднимет ValueError.
    """
    # Для modules/movies/config.py parents[0] — movies, [1] — modules, [2] — корень. Файл
    # ищется независимо от каталога запуска PyCharm.
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    return MovieSettings(
        # os.getenv возвращает текст: float превращает '6.5' в число, int превращает '100'
        # в количество голосов.
        min_rating=float(os.getenv("MIN_RATING", "6.5")),
        min_votes=int(os.getenv("MIN_VOTES", "100")),
        movies_per_day=int(os.getenv("MOVIES_PER_DAY", "3")),
        api_key=os.getenv("POISK_KINO_API_KEY", "").strip(),
        base_url=os.getenv("POISK_KINO_BASE_URL", "https://api.poiskkino.dev/v1.5").strip(),
    )


if __name__ == "__main__":
    print("--- Тестируем настройки модуля фильмов ---")
    settings = load_movie_settings()
    print("✓ Настройки модуля фильмов загружены!")
    print(f"  Мин. рейтинг: {settings.min_rating}")
    print(f"  Мин. голоса: {settings.min_votes}")
    # Название строки историческое: из её значения не следует ограничение числа ответов VK
    # за день.
    print(f"  Фильмов в день: {settings.movies_per_day}")
    print(f"  API URL: {settings.base_url}")
