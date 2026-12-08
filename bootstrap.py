"""Список включённых модулей. Это место меняется при подключении новой команды.

main.py запускает инфраструктуру, а build_router() один раз подключает модули.
Чтобы добавить городские новости, здесь появятся импорт и один вызов регистрации.
"""
from core.database import Database
from core.router import CommandRouter
from modules.movies.commands import register as register_movies


def build_router(db: Database) -> CommandRouter:
    """Собирает маршруты рабочего бота. У модулей свои настройки, клиенты и таблицы."""
    router = CommandRouter()
    register_movies(router, db)
    return router
