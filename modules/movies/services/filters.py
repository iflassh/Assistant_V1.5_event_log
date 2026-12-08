"""Проверки качества фильмов. Эти функции не вызывают API, не открывают SQLite и не меняют
исходный список. Их используют и клиент при просмотре страниц, и Engine при чтении каталога.
"""

from typing import List
from modules.movies.models import Movie
from modules.movies.config import MovieSettings


def is_good_quality(movie: Movie, settings: MovieSettings) -> bool:
    """Проверяет только пороги: оценка должна быть положительной и не ниже минимума, голосов
    должно хватать. True означает «прошёл эту проверку», а не «оказался лучшим среди других
    фильмов».
    """
    # 1. Фильтр по рейтингу
    # Порог включительный: при min_rating=6.5 оценка 6.5 подходит, 6.4 — уже нет. Нулевую
    # оценку отвергаем даже при нулевом пороге.
    if movie.rating <= 0 or movie.rating < settings.min_rating:
        return False

    # 2. Фильтр по количеству голосов
    # При пороге 100 фильм со 100 голосами подходит. Фильм с оценкой 9.9 всего от трёх
    # человек эту проверку не пройдёт.
    if movie.votes < settings.min_votes:
        return False

    # Если дошли до сюда — фильм прошел все проверки
    return True


def has_genres(movie: Movie) -> bool:
    """Проверяет только наличие хотя бы одного жанра. Принадлежность к любимым жанрам
    конкретного человека — отдельная задача жанровой стратегии.
    """
    # В Python bool([]) — False, а bool(['драма']) — True.
    return bool(movie.genres)


def filter_movies(movies: List[Movie], settings: MovieSettings) -> List[Movie]:
    """Из списка Movie возвращает новый список тех, кто прошёл обе проверки. Сохраняет исходный
    порядок; сортирует фильмы позже стратегия.
    """
    good_movies = []

    # and требует выполнения обеих проверок. Если первая вернула False, вторую Python уже
    # не вызывает.
    for movie in movies:
        # append добавляет исходный объект в новый список. Удалять элементы из списка, по
        # которому мы сейчас идём, не требуется.
        if is_good_quality(movie, settings) and has_genres(movie):
            good_movies.append(movie)

    return good_movies


# Самопроверка из корня: python -m modules.movies.services.filters
if __name__ == "__main__":
    print("--- Тестируем фильтры ---")

    # Создаем фейковые настройки
    fake_settings = MovieSettings(
        min_rating=6.5,
        min_votes=100,
        movies_per_day=3,
        api_key="test",
        base_url="test"
    )

    # Создаем 3 тестовых фильма
    movie_1 = Movie(kinopoisk_id=1, title="Хороший фильм", rating=8.0, votes=5000, genres=["драма"])
    movie_2 = Movie(kinopoisk_id=2, title="Плохой рейтинг", rating=4.0, votes=5000, genres=["комедия"])  # Отсеется
    movie_3 = Movie(kinopoisk_id=3, title="Мало голосов", rating=9.0, votes=5, genres=["ужасы"])  # Отсеется

    raw_movies = [movie_1, movie_2, movie_3]

    # Применяем фильтр
    result = filter_movies(raw_movies, fake_settings)

    print(f"Было фильмов: {len(raw_movies)}")
    print(f"Стало фильмов: {len(result)}")
    if result:
        print(f"Остался только: {result[0].title}")
