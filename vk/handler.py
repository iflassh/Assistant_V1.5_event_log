"""Получает одно событие VK. Проверяет автора и личный диалог, затем обращается
к общей таблице команд. Содержимое ответа готовит выбранный модуль.
"""
from collections.abc import Callable
from zlib import crc32

from core.database import Database
from core.events import (COMMAND_RECEIVED, HISTORY_FAILED, PREPARE_FAILED,
                         REPLY_CONFIRMED, REPLY_UNCONFIRMED, EventType)
from core.router import CommandRouter


class DeliveryError(Exception):
    """VK не подтвердил отправку. Историю команды и данные модуля записывать рано."""


# Callable[[int, str, int], int] описывает send: принимает адресата, текст и ключ отправки;
# возвращает номер сообщения.
def handle_event(event: dict, router: CommandRouter, db: Database,
                 send: Callable[[int, str, int], int], allowed_user_id: int | None = None) -> None:
    """Принимает одно событие VK в виде словаря. Неподходящее событие пропускает; на команду
    отвечает в тот же диалог и только после успеха записывает результат. Ничего не
    возвращает вызывающему коду (-> None).
    """
    # Ранний return завершает обработку только этого события. Цикл в gateway.py продолжит
    # слушать следующие сообщения.
    if event.get("type") != "message_new":
        return
    payload = event.get("object")
    # get() безопасно вернёт None при отсутствии поля; isinstance проверяет форму данных
    # перед следующим обращением к словарю.
    message = payload.get("message") if isinstance(payload, dict) else None
    if not isinstance(message, dict):
        return
    # from_id — кто написал, peer_id — куда отвечать. В личном диалоге с человеком эти
    # номера совпадают; беседу этот бот пропустит.
    user_id = message.get("from_id")
    peer_id = message.get("peer_id")
    if message.get("out") or type(user_id) is not int or user_id <= 0 or peer_id != user_id:
        return  # только входящие личные сообщения от людей
    # Ограничение позволяет проверять бота только со своего профиля. При значении None это
    # условие не ограничивает собеседников.
    if allowed_user_id is not None and user_id != allowed_user_id:
        return
    text = message.get("text")
    if not isinstance(text, str):
        return
    prepare = router.match(text)
    if prepare is None:
        return  # Это не команда ни одного подключённого модуля.
    message_id = message.get("conversation_message_id") or message.get("id")
    if type(message_id) is not int or message_id <= 0 or db.already_answered(user_id, message_id):
        return

    def record(event_type: EventType, error: Exception | None = None) -> None:
        """Все записи одной попытки получают одну пару (автор, номер входящего сообщения)."""
        # match выше принял только известную команду. Произвольный текст сюда не попадёт.
        db.log_event(event_type, vk_id=user_id, message_id=message_id,
                     command=text.strip().casefold(), error=error)

    record(COMMAND_RECEIVED)
    # Одинаковый вызов для любого модуля: получаем текст и, возможно, действие
    # для записи истории. Вызов prepare пока не подтверждает доставку.
    try:
        reply = prepare(user_id)
    except Exception as error:
        record(PREPARE_FAILED, error)
        raise  # Записали этап сбоя. Исходная ошибка по-прежнему видна вызывающему коду.

    # При повторе того же события ключ отправки не меняется.
    # encode() превращает пару ID в байты, crc32 даёт повторяемое число. Маска оставляет 31
    # бит, or 1 исключает ноль. Это ключ попытки отправки, не токен и не ID фильма.
    random_id = (crc32(f"{peer_id}:{message_id}".encode()) & 0x7fffffff) or 1
    try:
        confirmation = send(peer_id, reply.text, random_id)
        # Отличаем положительный целый ID от 0, None и даже True.
        if type(confirmation) is not int or confirmation <= 0:
            raise DeliveryError("VK не вернул ID отправленного личного сообщения")
    except Exception as error:
        # При тайм-ауте мы не знаем, получил ли VK запрос: записываем отсутствие
        # подтверждения. Фильмы при этом не считаем показанными.
        record(REPLY_UNCONFIRMED, error)
        raise

    # После подтверждения сначала сохраняем рабочую историю, не задерживая её ради лога.
    try:
        db.confirm_reply(user_id, message_id, reply.after_send)
    except Exception as error:
        # VK уже подтвердил приём; не называем ошибку SQLite неудачной отправкой.
        record(REPLY_CONFIRMED)
        record(HISTORY_FAILED, error)
        raise
    record(REPLY_CONFIRMED)
