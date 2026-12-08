"""Переход между форматом ПоискКино и нашим Python-кодом. Сеть знает про JSON, docs и
rating.kp; остальная программа получает список Movie. Начни с movie_from_card(), затем
прочитай fetch_movies() и _get_page().
"""

import logging
from dataclasses import dataclass
from typing import List, Optional

import requests

from modules.movies.models import Movie
from modules.movies.config import MovieSettings
from modules.movies.services.filters import filter_movies

# Имя в logger указывает конкретный модуль; main.py настраивает общий уровень для modules.
logger = logging.getLogger(__name__)


class MovieApiError(Exception):
    """Единый тип ошибки источника фильмов. Engine ловит именно его и проверяет локальный
    каталог; детали исходной ошибки сохраняются в цепочке исключений там, где использовано
    raise ... from.
    """


@dataclass
class ApiHealthResult:
    """Отчёт диагностического запроса: успех или неудача, текст, код HTTP и время до заголовков
    ответа, если они известны. При таймауте код и время могут остаться None.
    """
    is_ok: bool
    message: str
    # Optional[int] означает «целое число либо None». None — данных нет; это не то же
    # самое, что HTTP-статус 0.
    status_code: Optional[int] = None
    response_time_ms: Optional[float] = None


def _text(value) -> str:
    """Возвращает строку без крайних пробелов. Если поле отсутствует или вместо текста пришло
    другое значение, возвращает пустую строку — так можно попробовать запасное название.
    """
    return value.strip() if isinstance(value, str) else ""


def movie_from_card(card: dict) -> Optional[Movie]:
    """Переводит словарь одного фильма в Movie. Для создания нужны положительный целый id и
    непустое name либо alternativeName. При отсутствии обязательных данных возвращает None:
    другие карточки страницы остаются пригодными.
    """
    # card.get отличается от card['id']: отсутствие ключа возвращает None вместо KeyError.
    # У неполной карточки мы можем спокойно проверить остальные поля.
    movie_id = card.get("id")
    # Пример: если 'name' отсутствует, а 'alternativeName' равно 'Дюна', то в movie.title
    # попадёт 'Дюна'. Внутренняя модель не обязана повторять имена из API.
    title = _text(card.get("name")) or _text(card.get("alternativeName"))
    # type(...) is int также исключает True/False: в Python bool — подтип int, но
    # логическое значение не является ID фильма.
    if type(movie_id) is not int or movie_id <= 0 or not title:
        return None

    # Поля вложены: например, {'rating': {'kp': 8.6}}. Страхуемся от null, который после
    # разбора JSON стал Python-значением None.
    ratings = card.get("rating")
    votes = card.get("votes")
    score = ratings.get("kp") if isinstance(ratings, dict) else None
    count = votes.get("kp") if isinstance(votes, dict) else None
    genres = []
    raw_genres = card.get("genres")
    # Карточка хранит жанры как список словарей; модель Movie — как список строк. Пустые
    # имена пропускаем.
    if isinstance(raw_genres, list):
        for item in raw_genres:
            if isinstance(item, dict) and _text(item.get("name")):
                genres.append(item["name"].strip())
    poster = card.get("poster")
    # Именованные аргументы связывают поля модели со значениями из API. Внешний ключ 'id'
    # станет внутренним полем kinopoisk_id.
    return Movie(
        kinopoisk_id=movie_id, title=title,
        type=_text(card.get("type")) or "unknown",
        # Если оценка не число или вне диапазона, используем 0.0. Это «нет пригодной
        # оценки», а не оценка зрителей. Фильтр качества такую запись отсечёт.
        rating=score if type(score) in (float, int) and 0 < score <= 10 else 0.0,
        votes=count if type(count) is int and count >= 0 else 0,
        genres=genres,
        description=_text(card.get("description")),
        poster_url=_text(poster.get("url")) if isinstance(poster, dict) else "",
    )


def movies_from_cards(cards: list[dict]) -> list[Movie]:
    """Преобразует список сырых записей в список Movie. Элементы, которые не являются словарями
    или не содержат ID и названия, в результат не попадут.
    """
    movies = []
    for card in cards:
        # continue пропускает только текущий элемент; return завершил бы обработку всей
        # страницы.
        if not isinstance(card, dict):
            continue
        movie = movie_from_card(card)
        if movie is not None:
            # append() меняет список на месте и возвращает None. Здесь нельзя писать movies
            # = movies.append(movie).
            movies.append(movie)
    return movies


class MovieApiClient:
    """Знает адрес, авторизацию и формат ПоискКино. check_api_status.py использует
    health_check() для диагностики; Engine использует fetch_movies() для получения
    кандидатов.
    """

    def __init__(self, settings: MovieSettings):
        """Сохраняет настройки для повторных запросов. Создание клиента само по себе не
        обращается в интернет.
        """
        self._settings = settings
        self._base_url = settings.base_url.rstrip("/")  # Убираем слэш в конце
        self._api_key = settings.api_key
        # Один timeout применяется к установлению соединения и к ожиданию данных при
        # чтении. Это не общий секундомер загрузки всех страниц.
        self._timeout = 10

    def _build_headers(self) -> dict:
        """Готовит HTTP-заголовки: просим JSON и, если имеется ключ, передаём его в X-API-Key.
        Полный словарь заголовков не выводим в журнал.
        """
        headers = {
            "Accept": "application/json",
        # Accept описывает желаемый ответ. Заголовок с ключом отдельный: обычный curl без
        # него может вернуть 401 при работающем боте.
        }
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        return headers

    def health_check(self) -> ApiHealthResult:
        """Проверяет один простой запрос к /movie с limit=1. Возвращает ApiHealthResult, а не
        фильмы. Проверка структуры допускает пустой список docs: это нормальный формат
        ответа.
        """
        url = f"{self._base_url}/movie"

        try:
            # Делаем тестовый запрос с минимальными параметрами
            response = requests.get(
                url,
                headers=self._build_headers(),
                params={"limit": 1},  # Просим один фильм для проверки
                timeout=self._timeout,
            )

            # elapsed измеряет интервал до получения заголовков ответа. Умножаем секунды на
            # 1000, чтобы показать миллисекунды.
            response_time = response.elapsed.total_seconds() * 1000

            # --- Проверяем HTTP-статус ---
            # Сначала различаем ответы самого сервера: нет авторизации (401), недостаточно
            # прав (403), путь не найден (404), лимит (429), ошибка сервера (5xx).
            if response.status_code == 401:
                return ApiHealthResult(
                    is_ok=False,
                    message="API-ключ недействителен или отсутствует (401 Unauthorized)",
                    status_code=401,
                    response_time_ms=response_time,
                )

            if response.status_code == 403:
                return ApiHealthResult(
                    is_ok=False,
                    message="Доступ запрещён. Проверьте права API-ключа (403 Forbidden)",
                    status_code=403,
                    response_time_ms=response_time,
                )

            if response.status_code == 404:
                return ApiHealthResult(
                    is_ok=False,
                    message=f"Неверный URL: {url} (404 Not Found). Проверьте base_url.",
                    status_code=404,
                    response_time_ms=response_time,
                )

            if response.status_code == 429:
                return ApiHealthResult(
                    is_ok=False,
                    message="Превышен лимит запросов к API (429 Too Many Requests)",
                    status_code=429,
                    response_time_ms=response_time,
                )

            if response.status_code >= 500:
                return ApiHealthResult(
                    is_ok=False,
                    message=f"Ошибка на стороне сервера API ({response.status_code})",
                    status_code=response.status_code,
                    response_time_ms=response_time,
                )

            # --- Проверяем, что ответ — валидный JSON ---
            try:
                # response.json() разбирает текст в объекты Python. Даже получив
                # HTTP-ответ, нельзя предполагать, что в нём JSON нужной формы.
                data = response.json()
            except ValueError:
                return ApiHealthResult(
                    is_ok=False,
                    message=f"API вернул не JSON. HTTP {response.status_code}.",
                    status_code=response.status_code,
                    response_time_ms=response_time,
                )

            # Здесь важны три независимые вещи: статус приемлем, верхний уровень — словарь,
            # а docs — список. Пустой список не равен ошибке формата.
            if not response.ok or not isinstance(data, dict) or not isinstance(data.get("docs"), list):
                return ApiHealthResult(
                    is_ok=False,
                    message="API вернул ошибку или в ответе нет списка docs",
                    status_code=response.status_code,
                    response_time_ms=response_time,
                )

            # Если дошли сюда — всё хорошо
            return ApiHealthResult(
                is_ok=True,
                message=f"API доступен. Время ответа: {response_time:.0f}ms",
                status_code=response.status_code,
                response_time_ms=response_time,
            )

        # При сетевом таймауте нет подтверждённого HTTP-статуса в этом отчёте. Это другой
        # случай, чем ответ сервера 401.
        except requests.exceptions.Timeout:
            return ApiHealthResult(
                is_ok=False,
                message=f"API не отвечает в течение {self._timeout} секунд (таймаут)",
            )

        except requests.exceptions.ConnectionError:
            return ApiHealthResult(
                is_ok=False,
                message="Не удалось подключиться к API. Проверьте интернет и base_url.",
            )

        except requests.exceptions.RequestException as e:
            return ApiHealthResult(
                is_ok=False,
                message=f"Неизвестная ошибка при запросе к API: {e}",
            )

    # Звёздочка в подписи отделяет параметры только по имени: fetch_movies(limit=50,
    # needed=3). Так трудно перепутать размер запаса и цель.
    def fetch_movies(self, limit: int = 50, *, exclude_ids: set[int] | None = None,
                     needed: int | None = None) -> List[Movie]:
        """Получает до limit новых подходящих кандидатов. needed — сколько хватит текущей
        команде: если после разбора страницы их достаточно, следующую не берём. exclude_ids
        — ранее отправленные этому человеку фильмы. В базу пишет Engine через Repository, а
        не этот метод.
        """
        if limit <= 0:
            return []
        # В режиме подбора без ключа сразу сообщаем об ошибке, не отправляя запрос. Ошибку
        # перехватит Engine и попробует каталог.
        if not self._api_key:
            raise MovieApiError("не задан POISK_KINO_API_KEY")
        # Один запрос обычно даёт запас кандидатов и для следующего обращения.
        # params — параметры запроса, библиотека сама кодирует их для URL. Серверу передаём
        # тип movie, пределы качества, порядок по убыванию и список нужных полей.
        params = {
            # На странице просим от 50 до 100 карточек; это не число фильмов в ответе VK.
            # Сам результат метода не превысит limit.
            "limit": min(100, max(50, limit)), "type": "movie",
            "rating.kp": f"{self._settings.min_rating:g}-10",
            "votes.kp": f"{self._settings.min_votes}-2147483647",
            "notNullFields": ["rating.kp", "votes.kp", "genres.name"],
            "sortField": ["rating.kp", "votes.kp"], "sortType": ["-1", "-1"],
            "selectFields": ["id", "name", "alternativeName", "rating", "votes",
                             "genres", "type", "description", "poster"],
        }
        # set создаёт новое множество. В начале это история пользователя; во время запроса
        # туда добавляются ID текущих кандидатов для устранения дублей. История в SQLite
        # пока не меняется.
        seen = set(exclude_ids or ())
        movies = []
        cursors = set()
        # Курсор — строка продолжения, которую присылает сервер. Ограничиваем поиск десятью
        # страницами и запоминаем использованные курсоры, чтобы не зациклиться.
        for _ in range(10):  # ограничиваем число запросов на одну команду
            try:
                page = self._get_page(params)
            except MovieApiError:
                # Если первая страница не получена, исключение идёт в Engine. Если уже
                # собрали кандидатов, используем их, даже когда следующая страница не
                # открылась.
                if not movies:
                    raise
                logger.warning("Следующая страница недоступна, использую уже полученные фильмы.")
                break
            batch = movies_from_cards(page["docs"])
            # Проверяем качество здесь для честного подсчёта needed: дубли, сериалы или
            # фильм с тремя голосами не должны занимать место в тройке.
            for movie in filter_movies(batch, self._settings):
                if movie.type in ("movie", "unknown") and movie.kinopoisk_id not in seen:
                    seen.add(movie.kinopoisk_id)
                    movies.append(movie)
                    if len(movies) == limit:
                        return movies
            # Эта проверка стоит после цикла по странице: для команды из трёх в каталог
            # может попасть больше трёх кандидатов.
            if needed is not None and len(movies) >= needed:
                break
            cursor = page.get("next")
            # Нет признака продолжения, пригодного курсора или курсор уже встречался —
            # останавливаемся и возвращаем всё собранное.
            if not page.get("hasNext") or not isinstance(cursor, str) or not cursor or cursor in cursors:
                break
            cursors.add(cursor)
            params["next"] = cursor
        return movies

    def _get_page(self, params: dict) -> dict:
        """Запрашивает одну страницу, проверяет HTTP, читает JSON и ожидает словарь со списком
        docs. Возвращает всю страницу, чтобы вызывающий код мог узнать про следующую.
        """
        try:
            response = requests.get(f"{self._base_url}/movie", params=params,
                                    headers=self._build_headers(), timeout=self._timeout)
            # Ответ 4xx/5xx становится исключением до разбора тела. Иначе, например, JSON
            # со служебным сообщением о 401 можно принять за каталог.
            response.raise_for_status()
            page = response.json()
        except requests.HTTPError as error:
            raise MovieApiError(f"ПоискКино: HTTP {error.response.status_code}") from error
        except (requests.RequestException, ValueError) as error:
            # from error сохраняет причину: из общей ошибки можно добраться до исходного
            # ReadTimeout или ошибки JSON через __cause__ в отладчике.
            raise MovieApiError("ПоискКино недоступен или вернул некорректный JSON") from error
        if not isinstance(page, dict) or not isinstance(page.get("docs"), list):
            raise MovieApiError("в ответе ПоискКино нет списка docs")
        return page
