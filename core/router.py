"""Выбор модуля по команде. Здесь нет VK, SQLite, фильмов и новостей.

При запуске модули записывают сюда свои команды. Во время работы по одному
тексту выбирается ровно один обработчик. Рассылка и сводки пока не реализованы.
"""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Reply:
    """Что отправить и, если нужно, что записать после подтверждения доставки.

    Хватит Reply("текст"), если модулю не нужна своя история. Фильмы также
    передают функцию без аргументов: она запомнит ID выбранных фильмов.
    """
    text: str
    after_send: Callable[[], None] | None = None


class CommandRouter:
    """Маршрутизатор: словарь «текст команды → функция модуля»."""

    def __init__(self) -> None:
        """Начинаем с пустого словаря; список команд собирает bootstrap.py."""
        # Callable[[int], Reply] — функция получает ID автора и возвращает Reply.
        self._commands: dict[str, Callable[[int], Reply]] = {}

    def register(self, words: tuple[str, ...], prepare: Callable[[int], Reply]) -> None:
        """Привязывает слова к функции один раз, при запуске. Совпадение — ошибка настройки."""
        keys = [word.strip().casefold() for word in words]
        if not keys or not all(keys):
            raise ValueError("Для команды нужно хотя бы одно непустое название")
        if len(set(keys)) != len(keys) or any(key in self._commands for key in keys):
            raise ValueError(f"Имя команды уже зарегистрировано или повторяется: {words}")
        for key in keys:
            self._commands[key] = prepare

    def match(self, text: str) -> Callable[[int], Reply] | None:
        """Ищет функцию, но пока не вызывает её. Для неизвестной команды возвращает None."""
        return self._commands.get(text.strip().casefold())
