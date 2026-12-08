"""Два обращения «фильм» без интернета. Запусти python main.py --demo до подключения .env.
Источник карточек и отправка учебные; обработчик, фильтры, стратегия и таблицы работают как
в обычной программе.
"""

from contextlib import closing

from core.database import Database
from core.router import CommandRouter
from modules.movies.client import movies_from_cards
from modules.movies.commands import register as register_movies
from modules.movies.config import MovieSettings
from modules.movies.repository import MovieRepository
from vk.handler import handle_event


def run_demo() -> None:
    """Создаёт шесть учебных карточек и два события с одним автором. После подтверждения первой
    отправки вторая команда должна выдать другую тройку.
    """
    print("Демо: учебный каталог, один пользователь, две команды. Интернет не нужен.")
    titles = ["Орбита", "Прилив", "Станция", "Линия", "Завтра", "Маяк"]
    ratings = [7.6, 8.8, 8.1, 7.9, 8.4, 8.7]
    # zip соединяет каждое название с его рейтингом. enumerate даёт ID от 1; выражение в
    # квадратных скобках строит новый список карточек.
    cards = [{"id": i, "name": title, "type": "movie", "rating": {"kp": rating},
              "votes": {"kp": 500}, "genres": [{"name": "драма"}]}
             for i, (title, rating) in enumerate(zip(titles, ratings), start=1)]

    def show(peer_id: int, text: str, random_id: int) -> int:
        """Заменяет отправку в VK печатью в консоль; возвращает положительный ID. Подпись такая
        же, как у реальной send(), поэтому обработчик подходит обоим режимам.
        """
        print(f"Бот → {peer_id}:\n{text}")
        return 1  # имитация подтверждения успешной отправки

    # ':memory:' создаёт отдельную базу в оперативной памяти. После закрытия она исчезнет,
    # поэтому демо можно повторять с тем же результатом.
    with closing(Database(":memory:")) as db:
        repo = MovieRepository(db.connection)
        # Используем тот же перевод карточек в Movie, что у клиента API. Загружаем его
        # результат заранее, чтобы проверить путь через локальный каталог.
        repo.save_movies(movies_from_cards(cards))
        settings = MovieSettings()  # нет ключа → читаем предзаполненный кэш
        router = CommandRouter()
        register_movies(router, db, settings=settings)
        # Номер человека один и тот же, номера сообщений — 1 и 2. Поэтому срабатывает
        # исключение показанных фильмов, а не защита от дубля события.
        for number in (1, 2):
            print(f"\nПользователь 101: фильм (команда {number})")
            message = {"peer_id": 101, "from_id": 101, "conversation_message_id": number, "text": "фильм"}
            # show без скобок означает «вот способ отправки». Если бы вызвать её здесь, у
            # обработчика не осталось бы функции для вызова.
            handle_event({"type": "message_new", "object": {"message": message}}, router, db, show)

        # Читаем журнал до закрытия временной базы: две команды — две пары записей.
        print("\nЖурнал демо (время UTC, отправка учебная):")
        for row in db.connection.execute(
            "SELECT created_at, vk_id, message_id, category, event FROM event_log ORDER BY id"
        ):
            print(f"{row['created_at']} | {row['vk_id']} | msg={row['message_id']} "
                  f"| {row['category']} | {row['event']}")
