"""Связь команды «фильм» с существующим подбором. Это единственный слой,
которому нужно знать и про общий Reply, и про фильмы. В нём нет методов VK.
"""
from core.database import Database
from core.router import CommandRouter, Reply
from modules.movies.client import MovieApiClient, MovieApiError
from modules.movies.config import MovieSettings, load_movie_settings
from modules.movies.models import Movie
from modules.movies.repository import MovieRepository
from modules.movies.services.engine import MovieRecommendationEngine
from modules.movies.services.preferences import TopRatedStrategy


def format_movies(movies: list[Movie]) -> str:
    """Возвращает готовый текст одной подборки. Не изменяет базу и не отправляет сообщение."""
    if not movies:
        return "Пока нет новых фильмов, которые проходят фильтры подборки."
    heading = "Три фильма для тебя:" if len(movies) == 3 else f"Новых фильмов нашлось: {len(movies)}."
    # enumerate(..., start=1) нумерует названия, :.1f показывает оценку с одним знаком.
    lines = [f"{i}. {m.title} — КП {m.rating:.1f}" for i, m in enumerate(movies, start=1)]
    return "\n".join([heading, *lines])


class MovieCommands:
    """Одна команда, два варианта написания. Подбором по-прежнему управляет Engine."""

    def __init__(self, engine: MovieRecommendationEngine, repo: MovieRepository) -> None:
        """Запоминает компоненты, собранные в register(); сети здесь ещё нет."""
        self._engine = engine
        self._repo = repo

    def prepare(self, user_id: int) -> Reply:
        """Готовит до трёх новых фильмов. Подготовить подборку ещё не значит показать её."""
        try:
            movies = self._engine.recommend_for_user(user_id, limit=3)
        except MovieApiError:
            # Успешная отправка этого объяснения тоже считается ответом на команду.
            return Reply("Сейчас не удаётся получить фильмы, а сохранённый каталог пуст. Попробуй позже.")

        text = format_movies(movies)
        if not movies:
            return Reply(text)
        ids = [movie.kinopoisk_id for movie in movies]

        def remember_movies() -> None:
            """Замыкает user_id и ids именно этого запроса. Вызов произойдёт после ответа VK."""
            self._repo.write_shown_ids(user_id, ids)

        # Передаём функцию БЕЗ скобок. Скобки вызвали бы её сейчас, до отправки.
        return Reply(text, after_send=remember_movies)


def register(router: CommandRouter, db: Database, *, settings: MovieSettings | None = None) -> None:
    """Подключает фильмы. В демо можно передать учебные настройки без сетевого ключа."""
    if settings is None:
        settings = load_movie_settings()
        if not settings.api_key:
            raise ValueError("Не задан POISK_KINO_API_KEY. Проверь локальный .env.")
    if not (0 <= settings.min_rating <= 10 and 0 <= settings.min_votes <= 2147483647):
        raise ValueError("MIN_RATING: число от 0 до 10; MIN_VOTES: неотрицательное целое.")
    repo = MovieRepository(db.connection)
    engine = MovieRecommendationEngine(settings, MovieApiClient(settings), repo, db, TopRatedStrategy())
    router.register(("фильм", "фильмы"), MovieCommands(engine, repo).prepare)
