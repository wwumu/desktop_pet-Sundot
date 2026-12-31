"""Optional, explicit-city current weather for Sundot V4.

Non-commercial Open-Meteo modelled current conditions, not observations at
the user's exact location. No API key, IP geolocation, browser or arbitrary URL.
Sources: https://open-meteo.com/en/docs
https://open-meteo.com/en/docs/geocoding-api
https://open-meteo.com/en/terms (personal/non-commercial; CC BY 4.0)
"""
from __future__ import annotations
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import tempfile
import time
from typing import Callable
import unicodedata
from urllib.parse import urlencode, urlsplit
import ssl
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener
from PySide6.QtCore import QObject, QTimer, QUrl, Signal

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
ALLOWED_ENDPOINTS = {("geocoding-api.open-meteo.com", "/v1/search"),
                     ("api.open-meteo.com", "/v1/forecast")}
CURRENT_FIELDS = "temperature_2m,weather_code,wind_speed_10m,precipitation"
FRESH_SECONDS = 3600
STALE_SECONDS = 21600
REFRESH_SECONDS = 3600
MANUAL_GAP = 300
SEARCH_GAP = 3
MAX_BYTES = 128 * 1024
MAX_SIDECAR = 20 * 1024
REQUEST_TIMEOUT_MS = 9000
WEATHER_FILE = "weather_v4.json"
ATTRIBUTION = '天气数据：<a href="https://open-meteo.com/">Open-Meteo</a>（<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>）；地名数据：<a href="https://www.geonames.org/">GeoNames</a>。仅个人非商业用途。'
KIND_LABELS = {
    "clear": "晴", "partly_cloudy": "多云", "overcast": "阴",
    "fog": "雾", "drizzle": "细雨", "rain": "雨", "snow": "雪",
    "thunder": "雷暴", "unknown": "未知",
}
INTENSITY_LABELS = {"none": "", "light": "小", "moderate": "中", "heavy": "强"}
# Documented WMO codes; unknown stays unknown.
_CODE_MAP: dict[int, tuple[str, str]] = {}
for _codes, _kind, _strength in (
    ((0,), "clear", "none"), ((1, 2), "partly_cloudy", "none"),
    ((3,), "overcast", "none"), ((45, 48), "fog", "none"),
    ((51, 56), "drizzle", "light"), ((53,), "drizzle", "moderate"),
    ((55, 57), "drizzle", "heavy"),
    ((61, 66, 80), "rain", "light"), ((63, 81), "rain", "moderate"),
    ((65, 67, 82), "rain", "heavy"),
    ((71, 77, 85), "snow", "light"), ((73,), "snow", "moderate"),
    ((75, 86), "snow", "heavy"),
    ((95, 96), "thunder", "moderate"), ((97, 99), "thunder", "heavy"),
):
    for _code in _codes:
        _CODE_MAP[_code] = (_kind, _strength)

def _number(value, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except (OverflowError, ValueError):
        return None
    return result if math.isfinite(result) and low <= result <= high else None

def _text(value, limit: int = 100) -> str:
    if not isinstance(value, str):
        return ""
    # Remove control/bidi formatting characters from server strings; labels
    # in UI always render as plain text.
    return " ".join("".join(ch for ch in value if not unicodedata.category(ch).startswith("C")).split())[:limit]

@dataclass(frozen=True)
class City:
    id: int
    name: str
    region: str
    country: str
    country_code: str
    latitude: float
    longitude: float

    @property
    def label(self) -> str:
        pieces = []
        for piece in (self.name, self.region, self.country or self.country_code):
            if piece and piece not in pieces:
                pieces.append(piece)
        return " · ".join(pieces)

    @classmethod
    def from_json(cls, data) -> City | None:
        if not isinstance(data, dict):
            return None
        cid = data.get("id")
        lat = _number(data.get("latitude"), -90, 90)
        lon = _number(data.get("longitude"), -180, 180)
        name = _text(data.get("name"))
        if isinstance(cid, bool) or not isinstance(cid, int) or not 0 < cid < 10**12 or not name or lat is None or lon is None:
            return None
        # No postcodes or precise device coordinates; city-centre data only.
        return cls(cid, name, _text(data.get("region") or data.get("admin1")),
                   _text(data.get("country")), _text(data.get("country_code"), 2).upper(),
                   round(lat, 2), round(lon, 2))

def parse_cities(data) -> tuple[City, ...]:
    if not isinstance(data, dict) or data.get("error") is True:
        raise ValueError("invalid response")
    values = data.get("results", [])
    if not isinstance(values, list):
        raise ValueError("invalid results")
    out, seen = [], set()
    for value in values[:20]:
        # Use only populated places when feature code is supplied.
        if isinstance(value, dict) and value.get("feature_code"):
            if not str(value["feature_code"]).startswith("PPL"):
                continue
        city = City.from_json(value)
        if city is not None and city.id not in seen:
            seen.add(city.id)
            out.append(city)
        if len(out) == 10:
            break
    return tuple(out)

def search_url(query: str) -> str:
    query = _text(query, 80)
    if len(query) < 2:
        raise ValueError("city query too short")
    return GEO_URL + "?" + urlencode({"name": query, "count": 10, "language": "zh", "format": "json"})

def weather_url(city: City) -> str:
    return WEATHER_URL + "?" + urlencode({
        "latitude": f"{city.latitude:.2f}", "longitude": f"{city.longitude:.2f}",
        "current": CURRENT_FIELDS, "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm",
        "timeformat": "unixtime", "timezone": "GMT",
    })

@dataclass(frozen=True)
class Conditions:
    code: int
    temperature_c: float
    wind_kmh: float
    precipitation_mm: float
    observed_at: float
    fetched_at: float

    @property
    def kind(self) -> str:
        return _CODE_MAP.get(self.code, ("unknown", "none"))[0]

    @property
    def intensity(self) -> str:
        return _CODE_MAP.get(self.code, ("unknown", "none"))[1]

    def freshness(self, now: float) -> str:
        # Freshness requires recent successful receipt AND provider timestamp.
        if self.kind == "unknown" or self.fetched_at > now + 300 or self.observed_at > now + 900:
            return "unknown"
        age = max(0.0, now - self.fetched_at, now - self.observed_at)
        return "fresh" if age <= FRESH_SECONDS else "stale" if age <= STALE_SECONDS else "unknown"

    @classmethod
    def _validated(cls, raw, fetched_at: float | None = None) -> Conditions:
        if not isinstance(raw, dict):
            raise ValueError("invalid current")
        code = raw.get("code")
        if isinstance(code, bool) or not isinstance(code, int) or not 0 <= code <= 999:
            raise ValueError("invalid weather code")
        values = (
            _number(raw.get("temperature_c"), -100, 70),
            _number(raw.get("wind_kmh"), 0, 600),
            _number(raw.get("precipitation_mm"), 0, 2000),
            _number(raw.get("observed_at"), 1, 10**11),
            _number(raw.get("fetched_at") if fetched_at is None else fetched_at, 1, 10**11),
        )
        if any(value is None for value in values):
            raise ValueError("invalid current values")
        if values[3] > values[4] + 900:
            raise ValueError("future weather timestamp")
        return cls(code, *values)

    @classmethod
    def from_response(cls, response, now: float) -> Conditions:
        if not isinstance(response, dict) or response.get("error") is True or not isinstance(response.get("current"), dict):
            raise ValueError("invalid response")
        current = response["current"]
        units = response.get("current_units")
        if units is not None:
            if not isinstance(units, dict):
                raise ValueError("invalid units")
            for key, expected in (("temperature_2m", ("°C", "C")), ("wind_speed_10m", ("km/h", "kmh")), ("precipitation", ("mm",))):
                if key in units and units[key] not in expected:
                    raise ValueError("unexpected unit")
            if "time" in units and units["time"] != "unixtime":
                raise ValueError("unexpected time format")
        return cls._validated({
            "code": current.get("weather_code"), "temperature_c": current.get("temperature_2m"),
            "wind_kmh": current.get("wind_speed_10m"), "precipitation_mm": current.get("precipitation"),
            "observed_at": current.get("time"),
        }, now)

def thermal_band(temp: float, previous: str = "unknown") -> str:
    # Hold at boundaries for a narrow 2-degree band.
    boundaries = {"cold": (-100, 8), "cool": (8, 18), "mild": (18, 28), "hot": (28, 70)}
    if previous in boundaries:
        low, high = boundaries[previous]
        if low - 1 <= temp < high + 1:
            return previous
    return "cold" if temp < 8 else "cool" if temp < 18 else "hot" if temp >= 28 else "mild"

def wind_band(wind: float, previous: str = "unknown") -> str:
    boundaries = {"calm": (0, 6), "breeze": (6, 30), "windy": (30, 600)}
    if previous in boundaries:
        low, high = boundaries[previous]
        if max(0, low - 2) <= wind < high + 2:
            return previous
    return "calm" if wind < 6 else "breeze" if wind < 30 else "windy"

@dataclass(frozen=True)
class WeatherView:
    kind: str = "unknown"
    temperature_c: float | None = None
    wind_kmh: float | None = None
    precipitation_mm: float | None = None
    freshness: str = "unknown"
    intensity: str = "none"
    thermal: str = "unknown"
    wind_band: str = "unknown"
    city_label: str = ""
    fetched_at: float | None = None
    observed_at: float | None = None
    transition: tuple[str, str] | None = None
    transition_id: str | None = None

    @property
    def primary(self) -> str:
        return self.kind

    @property
    def condition(self) -> str:
        return self.kind

    def as_dict(self) -> dict:
        out = asdict(self)
        out["primary"] = self.kind
        out["condition"] = self.kind
        return out

def allowed_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.username is None and parsed.password is None
                and parsed.port in (None, 443) and not parsed.fragment
                and (parsed.hostname, parsed.path) in ALLOWED_ENDPOINTS)
    except ValueError:
        return False

def _read_sidecar(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_SIDECAR + 1)
        if len(raw) > MAX_SIDECAR:
            return {}
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) and data.get("version") == 1 else {}
    except (OSError, ValueError, UnicodeError, RecursionError):
        return {}

def _write_sidecar(path: Path, data: dict) -> bool:
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".weather-", suffix=".tmp", delete=False) as handle:
            tmp = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):
        return False
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

class _NoRedirect(HTTPRedirectHandler):
    """A provider response must never redirect us to another destination."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_json(url: str, cancelled: threading.Event) -> tuple[dict | None, str | None]:
    """Standard verified HTTPS; bounded response and deadline.

    No custom CA, insecure mode, cookies, credentials, or redirect following.
    System proxy configuration is respected by the standard urllib opener.
    """
    if not allowed_url(url):
        return None, "invalid"
    deadline = time.monotonic() + REQUEST_TIMEOUT_MS / 1000
    try:
        context = ssl.create_default_context()
        opener = build_opener(HTTPSHandler(context=context), _NoRedirect())
        req = Request(url, headers={"Accept":"application/json", "Accept-Encoding":"identity",
                                   "User-Agent":"Sundot-Weather/4"}, method="GET")
        with opener.open(req, timeout=5) as response:
            if response.status != 200 or not allowed_url(response.geturl()):
                return None, "network"
            length = response.headers.get("Content-Length")
            if length is not None:
                try:
                    if int(length) > MAX_BYTES:
                        return None, "too_large"
                except (ValueError, OverflowError):
                    return None, "invalid"
            body = bytearray()
            while not cancelled.is_set():
                if time.monotonic() > deadline:
                    return None, "timeout"
                chunk = response.read(min(16384, MAX_BYTES + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    return None, "too_large"
            if cancelled.is_set():
                return None, "cancelled"
            payload = json.loads(body.decode("utf-8"))
            return (payload, None) if isinstance(payload, dict) else (None, "invalid")
    except HTTPError as e:
        return None, "rate_limit" if e.code == 429 else "network"
    except TimeoutError:
        return None, "timeout"
    except (URLError, OSError, ssl.SSLError):
        return None, "network"
    except (ValueError, UnicodeError, RecursionError):
        return None, "invalid"


class ThreadWeatherTransport(QObject):
    """Up to 3 background requests, GUI-thread callbacks and deadlines.

    Cancelling a request immediately suppresses its callback, and the worker
    checks cancellation during transfer. DNS/socket work may finish later,
    but a bounded number of daemon workers cannot block game shutdown.
    """
    result = Signal(int, object, object)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._next_id = 0
        self._workers: set[int] = set()
        self._pending: dict[int, tuple[Callable, QTimer, threading.Event]] = {}
        self.result.connect(self._receive)

    def _receive(self, seq: int, payload, error):
        self._workers.discard(seq)
        pending = self._pending.pop(seq, None)
        if pending is not None:
            done, timer, cancelled = pending
            timer.stop()
            timer.deleteLater()
            if not cancelled.is_set():
                done(payload, error)

    def get(self, url: str, done: Callable[[dict | None, str | None], None]) -> Callable[[], None]:
        if not allowed_url(url) or len(self._workers) >= 3:
            cancelled = threading.Event()
            error = "invalid" if not allowed_url(url) else "busy"
            QTimer.singleShot(0, lambda: None if cancelled.is_set() else done(None, error))
            return cancelled.set
        self._next_id += 1
        seq = self._next_id
        self._workers.add(seq)
        timer = QTimer(self)
        timer.setSingleShot(True)
        cancelled = threading.Event()
        self._pending[seq] = (done, timer, cancelled)

        def cancel(*, timeout=False):
            cancelled.set()
            pending = self._pending.pop(seq, None)
            if pending is not None:
                callback, expiry, _ = pending
                expiry.stop()
                expiry.deleteLater()
                if timeout:
                    callback(None, "timeout")

        def work():
            try:
                payload, error = _http_json(url, cancelled)
            except Exception:  # prevent worker failure from wedging GUI busy state
                payload, error = None, "network"
            try:
                self.result.emit(seq, payload, error)
            except RuntimeError:
                pass  # controller already destroyed

        timer.timeout.connect(lambda: cancel(timeout=True))
        timer.start(REQUEST_TIMEOUT_MS)
        try:
            threading.Thread(target=work, name="SundotWeather", daemon=True).start()
        except (RuntimeError, OSError):
            # No worker will emit a terminal result. Reserve nothing while
            # keeping failure notification asynchronous and cancellable.
            self._workers.discard(seq)
            self._pending.pop(seq, None)
            timer.stop()
            timer.deleteLater()
            QTimer.singleShot(0, self, lambda: None if cancelled.is_set() else done(None, "worker_start"))
        return cancel


ERROR_LABELS = {
    "network": "天气服务连接失败，已按间隔重试。",
    "timeout": "天气服务超时，已按间隔重试。",
    "rate_limit": "天气服务繁忙，稍后再试。",
    "invalid": "天气服务返回无法识别的数据。",
    "too_large": "天气服务响应过大，已取消。",
    "busy": "天气后台任务繁忙，稍后再试。",
    "worker_start": "无法启动天气后台任务，已按间隔重试。",
}
SEARCH_ERROR_LABELS = {
    "network": "城市查询连接失败，请检查网络后重试。",
    "timeout": "城市查询超时，请稍后重试。",
    "rate_limit": "城市查询过于频繁，请稍后重试。",
    "invalid": "城市查询返回无法识别的数据。",
    "too_large": "城市查询响应过大，已取消。",
    "busy": "天气后台任务繁忙，稍后再试。",
    "worker_start": "无法启动城市查询任务，请稍后重试。",
}

class WeatherController(QObject):
    """Single optional controller for the menu, director and garden.
    Default off. Explicit city search does not enable weather; selecting does.
    Suspension stops automatic polling; direct panel choices remain available.
    The polling clock is monotonic; freshness uses wall time and provider time.
    """
    changed = Signal(object)
    status_changed = Signal(str)
    search_results = Signal(object)
    search_status = Signal(str)
    busy_changed = Signal()

    def __init__(self, data_root: Path | str, parent: QObject | None = None, *,
                 transport=None, clock=time.time, monotonic=time.monotonic,
                 auto_timer: bool = True):
        super().__init__(parent)
        self.path = Path(data_root) / WEATHER_FILE
        self.clock = clock
        self.monotonic = monotonic
        self.transport = transport if transport is not None else ThreadWeatherTransport(self)
        saved = _read_sidecar(self.path)
        self.city = City.from_json(saved.get("city"))
        self.enabled = saved.get("enabled") is True and self.city is not None
        self._conditions: Conditions | None = None
        if self.enabled and saved.get("cache_city") == self.city.id:
            try:
                cond = Conditions._validated(saved.get("cache"))
                if cond.freshness(self.clock()) != "unknown":
                    self._conditions = cond
            except ValueError:
                pass
        self._thermal = self._wind = "unknown"
        if self._conditions:
            self._thermal = thermal_band(self._conditions.temperature_c)
            self._wind = wind_band(self._conditions.wind_kmh)
        # On process restart start a fresh transition baseline, no replay.
        self._stable_kind: str | None = None
        self._candidate_kind: str | None = None
        self._candidate_observed: float | None = None
        self._transition: tuple[str, str] | None = None
        self._transition_id: str | None = None
        self._transition_at = -math.inf
        self._last_transition = -math.inf
        persisted_transition = _number(saved.get("last_transition_at"), 1, 10**11)
        if persisted_transition and 0 <= self.clock() - persisted_transition < 3*3600:
            self._last_transition = self.monotonic() - (self.clock() - persisted_transition)
        self._last_transition_wall = persisted_transition or 0.0

        failures = saved.get("failures")
        self._failure_count = failures if isinstance(failures, int) and not isinstance(failures, bool) and 0 <= failures <= 8 else 0
        last_attempt = _number(saved.get("last_attempt"), 1, 10**11)
        self._last_attempt_wall = last_attempt or 0.0
        now_mono = self.monotonic()
        elapsed = self.clock() - last_attempt if last_attempt is not None else math.inf
        self._last_attempt = now_mono - elapsed if 0 <= elapsed < MANUAL_GAP else (now_mono if elapsed < 0 else -math.inf)
        self._next_due = self._last_attempt + MANUAL_GAP
        delay_wall = _number(saved.get("retry_after"), 1, 10**11)
        if self._failure_count and delay_wall is not None:
            self._next_due = max(self._next_due, now_mono + min(3600, max(0, delay_wall - self.clock())))
        if self._conditions is not None:
            age = self.clock() - self._conditions.fetched_at
            if 0 <= age < REFRESH_SECONDS:
                self._next_due = max(self._next_due, now_mono + REFRESH_SECONDS - age)
        self._cancel_weather: Callable[[], None] | None = None
        self._cancel_search: Callable[[], None] | None = None
        self._weather_generation = 0
        self._search_generation = 0
        self._last_search = -math.inf
        self._search_next = -math.inf
        self.candidates: tuple[City, ...] = ()
        self.suspended = False
        self.closed = False
        self.status = "天气同步未启用。" if not self.enabled else "已启用天气同步。"
        self._last_view = self.view()
        self._timer = QTimer(self)
        self._timer.setInterval(15000)
        self._timer.timeout.connect(self.tick)
        if auto_timer:
            self._timer.start()
            QTimer.singleShot(0, self.tick)

    @property
    def fetching(self) -> bool:
        return self._cancel_weather is not None

    @property
    def searching(self) -> bool:
        return self._cancel_search is not None

    def view(self) -> WeatherView:
        city_label = self.city.label if self.city else ""
        cond = self._conditions
        if not self.enabled or cond is None or cond.freshness(self.clock()) == "unknown":
            return WeatherView(city_label=city_label)
        quality = cond.freshness(self.clock())
        has_event = (quality == "fresh" and not self.suspended and self._transition is not None
                     and 0 <= self.monotonic() - self._transition_at <= 900)
        return WeatherView(cond.kind, cond.temperature_c, cond.wind_kmh, cond.precipitation_mm,
                           quality, cond.intensity, self._thermal, self._wind, city_label,
                           cond.fetched_at, cond.observed_at,
                           self._transition if has_event else None,
                           self._transition_id if has_event else None)

    def _publish(self):
        view = self.view()
        if view != self._last_view:
            self._last_view = view
            self.changed.emit(view)

    def _status(self, status: str):
        self.status = status
        self.status_changed.emit(status)

    def _save(self):
        data = {
            "version": 1, "enabled": self.enabled,
            "city": asdict(self.city) if self.city else None,
            "cache_city": self.city.id if self.city and self.enabled else None,
            "cache": asdict(self._conditions) if self._conditions and self.enabled else None,
            "last_attempt": self._last_attempt_wall,
            "last_transition_at": self._last_transition_wall,
            "failures": self._failure_count,
            "retry_after": self.clock() + min(3600, max(0, self._next_due - self.monotonic())) if self._failure_count else None,
        }
        if not _write_sidecar(self.path, data):
            self._status("无法写入天气设置，本次使用可能无法保留。")

    def _abort_weather(self):
        self._weather_generation += 1
        cancel, self._cancel_weather = self._cancel_weather, None
        if cancel:
            cancel()
            self.busy_changed.emit()

    def cancel_search(self):
        self._search_generation += 1
        cancel, self._cancel_search = self._cancel_search, None
        if cancel:
            cancel()
            self.busy_changed.emit()

    def search(self, query: str) -> bool:
        if self.closed:
            self.search_status.emit("天气模块已关闭。")
            return False
        try:
            url = search_url(query)
        except ValueError:
            self.search_status.emit("请输入至少两个字符的城市名称。")
            return False
        if self.monotonic() < max(self._last_search + SEARCH_GAP, self._search_next):
            self.search_status.emit("城市查询有间隔，请稍后再试。")
            return False
        self.cancel_search()
        self._last_search = self.monotonic()
        self.candidates = ()
        self.search_results.emit(self.candidates)
        generation = self._search_generation
        self.search_status.emit("正在查询候选城市……")
        self._cancel_search = lambda: None

        def complete(payload, error):
            if generation != self._search_generation or self.closed:
                return
            self._cancel_search = None
            self.busy_changed.emit()
            if error:
                self._search_next = self.monotonic() + (60 if error == "rate_limit" else 10)
                self.search_status.emit(SEARCH_ERROR_LABELS.get(error, "城市查询失败。"))
                return
            try:
                self.candidates = parse_cities(payload)
            except (ValueError, TypeError):
                self.search_status.emit(SEARCH_ERROR_LABELS["invalid"])
                return
            self.search_results.emit(self.candidates)
            self.search_status.emit("请选择城市并确认开启天气同步。" if self.candidates else "没有找到城市，请附加国家或地区名称再查询。")

        cancel = self.transport.get(url, complete)
        if self.searching and generation == self._search_generation:
            self._cancel_search = cancel
        else:
            cancel()
        self.busy_changed.emit()
        return True

    def select_city(self, city_id: int) -> bool:
        """Only select a real result from explicit city search."""
        if self.closed:
            self._status("天气模块已关闭。")
            return False
        city = next((item for item in self.candidates if item.id == city_id), None)
        if city is None:
            self._status("请先查询并选择候选城市。")
            return False
        self._activate(city)
        return True

    def resume_last_city(self) -> bool:
        if self.closed or self.city is None:
            return False
        self._activate(self.city)
        return True

    def _activate(self, city: City):
        if self.enabled and self.city == city:
            self._status("已启用所选城市。")
            self._publish()
            return
        changed_city = self.city != city
        was_failing = self._failure_count > 0
        old_due = self._next_due
        self._abort_weather()
        self._reset_current()
        self.city = city
        self.enabled = True
        # Changing city is explicit but cannot bypass provider backoff/gap.
        self._next_due = max(self.monotonic(), self._last_attempt + MANUAL_GAP,
                             old_due if was_failing else -math.inf)
        if changed_city:
            self._last_transition = -math.inf
            self._last_transition_wall = 0.0
        self._status("已开启天气，正在等待首次更新。")
        self._save()
        self._publish()
        if self.suspended and self.monotonic() >= self._next_due:
            self._start_weather(manual=True)
        else:
            self.tick()

    def _reset_current(self):
        self._conditions = None
        self._thermal = self._wind = "unknown"
        self._stable_kind = self._candidate_kind = None
        self._candidate_observed = None
        self._transition = self._transition_id = None
        self._transition_at = -math.inf

    def disable(self, *, clear_city: bool = False):
        self.enabled = False
        self._abort_weather()
        self.cancel_search()
        self.candidates = ()
        self.search_results.emit(self.candidates)
        self._reset_current()
        if clear_city:
            self.city = None
            self._last_transition = -math.inf
            self._last_transition_wall = 0.0
        self.search_status.emit("可重新查询并选择城市。")
        self._status("天气同步未启用。")
        self._save()
        self._publish()

    def set_suspended(self, suspended: bool):
        suspended = bool(suspended)
        if self.closed or suspended == self.suspended:
            return
        self.suspended = suspended
        if suspended:
            self._abort_weather()
            self.cancel_search()
            self.candidates = ()
            self.search_results.emit(self.candidates)
            self.search_status.emit("自动天气更新已暂停；仍可手动查询。")
            self._transition = self._transition_id = None
            self._stable_kind = self._candidate_kind = None
            self._candidate_observed = None
            self._status("桌宠隐藏或安静模式时暂停自动天气更新；仍可手动查询。")
        else:
            self._status("已恢复天气同步。" if self.enabled else "天气同步未启用。")
            self.tick()
        self._publish()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._timer.stop()
        self._abort_weather()
        self.cancel_search()

    def refresh_wait(self) -> float:
        return max(0.0, self._last_attempt + MANUAL_GAP - self.monotonic(),
                   self._next_due - self.monotonic() if self._failure_count else 0.0)

    def refresh(self) -> bool:
        """Explicit refresh, still rate-limited and blocked during backoff."""
        if not self.enabled or self.closed or self.fetching:
            return False
        wait = self.refresh_wait()
        if wait > 0:
            self._status(f"天气查询有间隔，请约 {max(1, math.ceil(wait / 60))} 分钟后再试。")
            return False
        self._start_weather(manual=True)
        return True

    def tick(self):
        if self.closed:
            return
        self._publish()
        if (self.enabled and self.city is not None and not self.suspended and
                not self.fetching and self.monotonic() >= self._next_due):
            self._start_weather()

    def _start_weather(self, *, manual=False):
        if self.city is None or not self.enabled or (self.suspended and not manual) or self.closed or self.fetching:
            return
        generation = self._weather_generation
        city = self.city
        self._last_attempt = self.monotonic()
        self._last_attempt_wall = self.clock()
        self._next_due = self._last_attempt + MANUAL_GAP
        self._status("正在更新天气……")
        # Store attempt timestamp: restarting must not hammer the provider.
        self._save()
        self._cancel_weather = lambda: None

        def complete(payload, error):
            if generation != self._weather_generation or self.closed or not self.enabled or self.city != city:
                return
            self._cancel_weather = None
            self.busy_changed.emit()
            if error:
                self._failed(error)
                return
            try:
                new = Conditions.from_response(payload, self.clock())
            except (ValueError, TypeError, OverflowError):
                self._failed("invalid")
                return
            self._accept(new)

        cancel = self.transport.get(weather_url(city), complete)
        if self.fetching and generation == self._weather_generation:
            self._cancel_weather = cancel
        else:
            cancel()
        self.busy_changed.emit()

    def _failed(self, error: str):
        self._failure_count = min(self._failure_count + 1, 8)
        retry = min(3600, MANUAL_GAP * 2 ** (self._failure_count - 1))
        if error == "rate_limit":
            retry = max(retry, 900)
        self._next_due = self.monotonic() + retry
        self._stable_kind = self._candidate_kind = None
        self._candidate_observed = None
        self._status(ERROR_LABELS.get(error, "天气更新失败。"))
        self._save()
        self._publish()

    def _accept(self, new: Conditions):
        if self._conditions and new.observed_at < self._conditions.observed_at:
            self._failed("invalid")
            return
        self._failure_count = 0
        self._next_due = self.monotonic() + REFRESH_SECONDS
        previous = self._conditions
        # Old report must have been fresh when received, with no long break.
        # At an hourly poll old reports may have naturally aged past one hour.
        continuous = (previous is not None and previous.freshness(previous.fetched_at) == "fresh"
                      and 0 <= self.clock() - previous.fetched_at <= 2*REFRESH_SECONDS)
        self._conditions = new
        self._thermal = thermal_band(new.temperature_c, self._thermal)
        self._wind = wind_band(new.wind_kmh, self._wind)
        self._transition = self._transition_id = None
        if new.freshness(self.clock()) == "fresh" and not self.suspended:
            kind = new.kind
            if not continuous or self._stable_kind is None:
                self._stable_kind = kind
                self._candidate_kind = None
                self._candidate_observed = None
            elif kind == self._stable_kind:
                self._candidate_kind = None
                self._candidate_observed = None
            elif self._candidate_kind == kind and self._candidate_observed is not None and new.observed_at > self._candidate_observed:
                old, self._stable_kind = self._stable_kind, kind
                self._candidate_kind = None
                self._candidate_observed = None
                if self.monotonic() - self._last_transition >= 3*3600:
                    self._transition = (old, kind)
                    self._transition_at = self._last_transition = self.monotonic()
                    self._last_transition_wall = self.clock()
                    self._transition_id = f"{self.city.id}:{int(new.observed_at)}:{old}:{kind}"
            else:
                self._candidate_kind = kind
                self._candidate_observed = new.observed_at
        else:
            self._stable_kind = self._candidate_kind = None
            self._candidate_observed = None
        self._status("天气已更新。" if new.freshness(self.clock()) == "fresh" else "服务返回的天气资料不是当前时况。")
        self._save()
        self._publish()
