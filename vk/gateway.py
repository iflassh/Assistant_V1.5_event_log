"""Шлюз VK — единственное место живой связи с сообществом. Long Poll означает, что бот сам ждёт
события от VK. Шлюз переводит их в вызовы handle_event() и предоставляет обработчику способ
отправить ответ.
"""

import logging
import time

import requests
from vk_api import VkApi
from vk_api.bot_longpoll import VkBotLongPoll
from vk_api.exceptions import VkApiError

from config import AppSettings
from core.database import Database
from core.router import CommandRouter
from vk.handler import DeliveryError, handle_event

# getLogger(__name__) подписывает записи именем модуля; общий формат и уровень выбраны в
# main.py.
logger = logging.getLogger(__name__)


class _Session(requests.Session):
    """Сеанс HTTP на базе requests.Session. Дочерний класс переиспользует готовое сетевое
    поведение и меняет только время ожидания по умолчанию.
    """
    def request(self, method, url, **kwargs):
        """**kwargs собирает дополнительные именованные аргументы в словарь. Если вызывающий
        код не задал timeout, задаём интервалы подключения и чтения в секундах.
        """
        kwargs.setdefault("timeout", (5, 15))
        # super() вызывает исходный метод requests.Session, чтобы не переписывать отправку
        # HTTP-запроса.
        return super().request(method, url, **kwargs)


def run_bot(settings: AppSettings, router: CommandRouter, db: Database) -> None:
    #I router - выбор модуля
    #I CommandRouter - вариант ввода команды для выбора модуля. Если ввести "фильм" - выберется модуль Movie.
    """Открывает соединение с VK и передаёт события по очереди. Список модулей
    и их команды находятся за router; этот файл не меняется при их добавлении.
    """
    # with закрывает сеанс VK API при выходе. У объекта Long Poll своя HTTP-сессия — она
    # закрывается в finally ниже.
    with _Session() as session:
        #I обьект api - как/что бот отвечает в вк
        #I обьект poll - бот слушает в ожидании ответа от вк

        api = VkApi(token=settings.vk_token, api_version="5.199", session=session)
        # Передаём ID сообщества, а не автора сообщения. Библиотека получает у VK адрес,
        # ключ и позицию для чтения событий.

        poll = VkBotLongPoll(api, settings.vk_group_id)

        def send(peer_id: int, text: str, random_id: int) -> int:
            """Эту функцию получает обработчик. Она знает, как послать текст в VK, и возвращает
            результат messages.send; handle_event проверит, что это положительный ID.
            """
            # peer_id выбирает диалог (какому юзеру отправить сбщ),
            # message — текст, random_id помогает VK узнать повтор
            # одной отправки. Этот ключ придумывает handler.py.
            return api.method("messages.send", {"peer_id": peer_id, "message": text, "random_id": random_id})
            #I .method - метод обьекта от 
        logger.info("Бот готов. Жду команды в личных сообщениях сообщества.")
        try:
            # Цикл не опрашивает VK непрерывно без ожидания: poll.check() ожидает ответ и
            # возвращает очередную группу событий.
            while True:
                try:
                    events = poll.check()
                except (requests.RequestException, ValueError):
                    # Не печатаем адрес Long Poll: он может содержать временный ключ.
                    logger.warning("Нет ответа от VK Long Poll. Повтор через 3 секунды.")
                    time.sleep(3)
                    # continue возвращает к ожиданию следующей группы. Это повтор чтения
                    # событий, а не автоматическая повторная отправка ответа.
                    continue
                for event in events:
                    try:
                        # event.raw — исходный словарь события. Передаём send без скобок:
                        # обработчик сам вызовет функцию, когда подготовит текст.
                        handle_event(event.raw, router, db, send, settings.allowed_user_id)
                    except (VkApiError, requests.RequestException, DeliveryError) as error:
                        #I requests.RequestException - ошибка выполнения сетевого запроса
                        #I DeliveryError - исключение при отсутствии коректной отправки
                        # (наследуется от стандартного класса Exeption)

                        # В эту ветку попадаем при ошибке конкретной отправки. Обрабатываем
                        # остальные события; подтверждение этой команды заранее не записывали.
                        logger.warning("VK не подтвердил отправку (%s). История не изменена.",
                                       getattr(error, "code", type(error).__name__))
        # finally выполняется и при обычном выходе, и при исключении, в том числе при
        # Ctrl+C.
        finally:
            poll.session.close()
