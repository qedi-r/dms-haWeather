#!/usr/bin/env python3
"""Home Assistant weather provider for DankMaterialShell.

DMS runs this with {"latitude": .., "longitude": ..} on stdin and reads an
Open-Meteo-shaped forecast from stdout. Configuration comes from the plugin's
settings in $XDG_CONFIG_HOME/dms/plugin_settings.json (key "haWeather").
"""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_TIMEOUT = 8.0
DEFAULT_ENTITY = "weather.home"
PLUGIN_ID = "haWeather"

CONDITION_CODES = {
    "clear-night": 0,
    "sunny": 0,
    "partlycloudy": 2,
    "cloudy": 3,
    "fog": 45,
    "hail": 96,
    "lightning": 95,
    "lightning-rainy": 95,
    "pouring": 65,
    "rainy": 63,
    "snowy": 73,
    "snowy-rainy": 66,
    "windy": 3,
    "windy-variant": 3,
    "exceptional": 0,
}

TEMP_TO_C = {
    "c": lambda value: value,
    "f": lambda value: (value - 32.0) * 5.0 / 9.0,
    "k": lambda value: value - 273.15,
}

WIND_TO_KMH = {
    "km/h": lambda value: value,
    "kph": lambda value: value,
    "mph": lambda value: value * 1.609344,
    "m/s": lambda value: value * 3.6,
    "kn": lambda value: value * 1.852,
    "ft/s": lambda value: value * 1.09728,
}

PRESSURE_TO_HPA = {
    "hpa": lambda value: value,
    "mbar": lambda value: value,
    "pa": lambda value: value / 100.0,
    "kpa": lambda value: value * 10.0,
    "inhg": lambda value: value * 33.8638866667,
    "psi": lambda value: value * 68.9475729318,
}

VISIBILITY_TO_M = {
    "m": lambda value: value,
    "km": lambda value: value * 1000.0,
    "mi": lambda value: value * 1609.344,
    "ft": lambda value: value * 0.3048,
    "yd": lambda value: value * 0.9144,
}


class ProviderError(Exception):
    pass


def settings_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "dms" / "plugin_settings.json"


def load_plugin_settings() -> dict:
    path = settings_path()
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        raise ProviderError(f"cannot read {path}: {error}")
    if not isinstance(data, dict):
        raise ProviderError(f"{path} must hold a JSON object")
    settings = data.get(PLUGIN_ID)
    return settings if isinstance(settings, dict) else {}


def sensor_entities(settings: dict) -> list[str]:
    raw = settings.get("sensorEntities")
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    if isinstance(raw, list):
        return [str(part).strip() for part in raw if str(part).strip()]
    return []


def resolve_settings(settings: dict) -> dict:
    base = (
        str(os.environ.get("HA_URL") or settings.get("hassUrl") or "").strip().rstrip("/")
    )
    if not base:
        raise ProviderError(
            "no Home Assistant URL configured; set it in Settings → Plugins → Home Assistant Weather"
        )
    token = str(os.environ.get("HA_TOKEN") or settings.get("hassToken") or "").strip()
    if not token:
        raise ProviderError(
            "no Home Assistant access token configured; set it in Settings → Plugins → Home Assistant Weather"
        )
    forecast_entity = (
        str(os.environ.get("HA_WEATHER_ENTITY") or settings.get("forecastEntity") or "")
    ).strip() or DEFAULT_ENTITY
    return {
        "base": base,
        "token": token,
        "forecast_entity": forecast_entity,
        "sensor_entities": sensor_entities(settings),
        "timeout": DEFAULT_TIMEOUT,
        "verify_tls": settings.get("verifyTls", True) is not False,
    }


def unit_key(unit: object, fallback: str) -> str:
    text = str(unit or fallback).strip().lower()
    return text.replace("°", "").replace("degrees ", "")


def convert(value: object, unit: object, table: dict, fallback: str) -> float | None:
    numeric = number(value)
    if numeric is None:
        return None
    key = unit_key(unit, fallback)
    converter = table.get(key, table.get(fallback))
    return None if converter is None else float(converter(numeric))


def number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def sensor_current(state: object) -> dict:
    if not isinstance(state, dict):
        return {}
    attributes = state.get("attributes", {})
    if not isinstance(attributes, dict):
        return {}

    readings = {}
    temp_unit = attributes.get("temperature_unit", attributes.get("unit_of_measurement", "°C"))
    pressure_unit = attributes.get("pressure_unit", attributes.get("unit_of_measurement", "hPa"))
    wind_unit = attributes.get("wind_speed_unit", attributes.get("unit_of_measurement", "km/h"))

    attribute_readings = {
        "temperature_2m": convert(
            attributes.get("temperature"), temp_unit, TEMP_TO_C, "c"
        ),
        "apparent_temperature": convert(
            attributes.get("apparent_temperature"), temp_unit, TEMP_TO_C, "c"
        ),
        "relative_humidity_2m": number(attributes.get("humidity")),
        "surface_pressure": convert(
            attributes.get("pressure"), pressure_unit, PRESSURE_TO_HPA, "hpa"
        ),
        "wind_speed_10m": convert(
            attributes.get("wind_speed"), wind_unit, WIND_TO_KMH, "km/h"
        ),
        "wind_direction_10m": number(
            attributes.get("wind_bearing", attributes.get("wind_direction"))
        ),
    }
    readings.update(
        {key: value for key, value in attribute_readings.items() if value is not None}
    )

    value = number(state.get("state"))
    if value is None:
        return readings

    device_class = str(attributes.get("device_class", "")).lower()
    unit = attributes.get("unit_of_measurement")
    if device_class == "temperature":
        readings["temperature_2m"] = convert(value, unit, TEMP_TO_C, "c")
    elif device_class == "humidity":
        readings["relative_humidity_2m"] = value
    elif device_class in ("pressure", "atmospheric_pressure"):
        readings["surface_pressure"] = convert(value, unit, PRESSURE_TO_HPA, "hpa")
    elif device_class == "wind_speed":
        readings["wind_speed_10m"] = convert(value, unit, WIND_TO_KMH, "km/h")
    elif device_class == "wind_direction":
        readings["wind_direction_10m"] = value
    else:
        key = unit_key(unit, "")
        name = " ".join(
            [str(state.get("entity_id", "")), str(attributes.get("friendly_name", ""))]
        ).lower()
        if key in TEMP_TO_C:
            readings["temperature_2m"] = convert(value, unit, TEMP_TO_C, "c")
        elif key in PRESSURE_TO_HPA:
            readings["surface_pressure"] = convert(value, unit, PRESSURE_TO_HPA, "hpa")
        elif key in WIND_TO_KMH:
            readings["wind_speed_10m"] = convert(value, unit, WIND_TO_KMH, "km/h")
        elif key == "%" and "humidity" in name:
            readings["relative_humidity_2m"] = value
        elif key == "°" and ("direction" in name or "bearing" in name):
            readings["wind_direction_10m"] = value

    return {key: value for key, value in readings.items() if value is not None}


def wmo_code(condition: object) -> int:
    return CONDITION_CODES.get(str(condition or "").lower(), 0)


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def local_time(value: object, zone) -> datetime | None:
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    return parsed.astimezone(zone) if zone else parsed


def stamp(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M") if moment else ""


def solar_elevation(when: datetime, latitude: float, longitude: float) -> float:
    utc = when.astimezone(timezone.utc)
    day = utc.timetuple().tm_yday
    hour = utc.hour + utc.minute / 60.0 + utc.second / 3600.0
    gamma = 2.0 * math.pi / 365.0 * (day - 1 + (hour - 12.0) / 24.0)
    declination = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    equation = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    solar_minutes = (hour * 60.0 + equation + 4.0 * longitude) % 1440.0
    hour_angle = math.radians(solar_minutes / 4.0 - 180.0)
    cos_zenith = math.sin(math.radians(latitude)) * math.sin(declination) + math.cos(
        math.radians(latitude)
    ) * math.cos(declination) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, cos_zenith))))


def request_json(settings: dict, path: str, body: dict | None = None) -> object:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        settings["base"] + path,
        data=data,
        headers={
            "Authorization": f"Bearer {settings['token']}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "dms-ha-weather (+https://github.com/duxlabs-dev/dux-shell)",
        },
        method="POST" if data is not None else "GET",
    )
    context = None
    if not settings["verify_tls"]:
        import ssl

        context = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(
            request, timeout=settings["timeout"], context=context
        ) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read(300).decode("utf-8", "replace").strip()
        except OSError:
            pass
        suffix = f": {detail}" if detail else ""
        raise ProviderError(
            f"Home Assistant {path} returned HTTP {error.code}{suffix}"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ProviderError(f"cannot reach Home Assistant: {getattr(error, 'reason', error)}")


def forecast_for(service: object, entity: str) -> list:
    if not isinstance(service, dict):
        return []
    response = service.get("service_response", {})
    entry = response.get(entity, {}) if isinstance(response, dict) else {}
    forecast = entry.get("forecast", []) if isinstance(entry, dict) else []
    return forecast if isinstance(forecast, list) else []


def zone_for(ha_config: object):
    zone_name = ha_config.get("time_zone") if isinstance(ha_config, dict) else None
    if zone_name:
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(str(zone_name))
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo


def build_forecast(query: dict, settings: dict) -> dict:
    entity = settings["forecast_entity"]
    sensors = settings["sensor_entities"]
    state_path = "/api/states/" + urllib.parse.quote(entity, safe="")
    daily_body = {"entity_id": entity, "type": "daily"}
    hourly_body = {"entity_id": entity, "type": "hourly"}
    with ThreadPoolExecutor(max_workers=4 + len(sensors)) as pool:
        state_future = pool.submit(request_json, settings, state_path)
        config_future = pool.submit(request_json, settings, "/api/config")
        daily_future = pool.submit(
            request_json,
            settings,
            "/api/services/weather/get_forecasts?return_response",
            daily_body,
        )
        hourly_future = pool.submit(
            request_json,
            settings,
            "/api/services/weather/get_forecasts?return_response",
            hourly_body,
        )
        sensor_futures = [
            pool.submit(
                request_json,
                settings,
                "/api/states/" + urllib.parse.quote(sensor, safe=""),
            )
            for sensor in sensors
        ]
        state = state_future.result()
        ha_config = config_future.result()
        daily = forecast_for(daily_future.result(), entity)
        hourly = forecast_for(hourly_future.result(), entity)
        sensor_states = []
        for future in sensor_futures:
            try:
                sensor_states.append(future.result())
            except ProviderError:
                pass

    if not isinstance(state, dict):
        raise ProviderError(f"{entity} is not a Home Assistant weather entity")
    attributes = state.get("attributes", {})
    if not isinstance(attributes, dict):
        attributes = {}

    zone = zone_for(ha_config)
    zone_name = ha_config.get("time_zone") if isinstance(ha_config, dict) else None

    latitude = query.get("latitude")
    longitude = query.get("longitude")
    if not isinstance(latitude, (int, float)):
        latitude = ha_config.get("latitude") if isinstance(ha_config, dict) else 0.0
    if not isinstance(longitude, (int, float)):
        longitude = ha_config.get("longitude") if isinstance(ha_config, dict) else 0.0
    latitude = float(latitude or 0.0)
    longitude = float(longitude or 0.0)

    temp_unit = attributes.get("temperature_unit", "°C")
    wind_unit = attributes.get("wind_speed_unit", "km/h")
    pressure_unit = attributes.get("pressure_unit", "hPa")

    now = datetime.now(zone)
    current_temp = convert(attributes.get("temperature"), temp_unit, TEMP_TO_C, "c")
    sensor_readings = {}
    for sensor_state in sensor_states:
        sensor_readings.update(sensor_current(sensor_state))
    if sensor_readings.get("temperature_2m") is not None:
        current_temp = sensor_readings["temperature_2m"]
    current_code = wmo_code(state.get("state"))
    is_day = 1.0 if solar_elevation(now, latitude, longitude) > -0.833 else 0.0
    if str(state.get("state", "")).lower() == "clear-night":
        is_day = 0.0

    hourly_time = []
    hourly_temp = []
    hourly_code = []
    hourly_precip = []
    for item in hourly:
        if not isinstance(item, dict):
            continue
        moment = local_time(item.get("datetime"), zone)
        if moment is None:
            continue
        hourly_time.append(stamp(moment))
        hourly_temp.append(convert(item.get("temperature"), temp_unit, TEMP_TO_C, "c"))
        hourly_code.append(wmo_code(item.get("condition")))
        hourly_precip.append(number(item.get("precipitation_probability")))

    daily_time = []
    daily_max = []
    daily_min = []
    daily_code = []
    daily_precip = []
    for item in daily:
        if not isinstance(item, dict):
            continue
        moment = local_time(item.get("datetime"), zone)
        if moment is None:
            continue
        daily_time.append(moment.strftime("%Y-%m-%d"))
        high = convert(item.get("temperature"), temp_unit, TEMP_TO_C, "c")
        low = convert(item.get("templow"), temp_unit, TEMP_TO_C, "c")
        daily_max.append(high if high is not None else current_temp)
        daily_min.append(low if low is not None else current_temp)
        daily_code.append(wmo_code(item.get("condition")))
        daily_precip.append(number(item.get("precipitation_probability")))

    if not hourly_time and not daily_time:
        raise ProviderError(f"{entity} returned no forecast")

    current = {
        "time": hourly_time[0] if hourly_time else stamp(now),
        "weather_code": current_code,
        "is_day": is_day,
    }
    optional_current = {
        "temperature_2m": current_temp,
        "apparent_temperature": convert(
            attributes.get("apparent_temperature"), temp_unit, TEMP_TO_C, "c"
        ),
        "relative_humidity_2m": number(attributes.get("humidity")),
        "surface_pressure": convert(
            attributes.get("pressure"), pressure_unit, PRESSURE_TO_HPA, "hpa"
        ),
        "wind_speed_10m": convert(
            attributes.get("wind_speed"), wind_unit, WIND_TO_KMH, "km/h"
        ),
        "wind_direction_10m": number(attributes.get("wind_bearing")),
    }
    current.update({key: value for key, value in optional_current.items() if value is not None})
    current.update(sensor_readings)

    offset = now.utcoffset()
    return {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": zone_name or "",
        "utc_offset_seconds": int(offset.total_seconds()) if offset else 0,
        "current": current,
        "hourly": {
            "time": hourly_time,
            "temperature_2m": hourly_temp,
            "weather_code": hourly_code,
            "precipitation_probability": hourly_precip,
        },
        "daily": {
            "time": daily_time,
            "temperature_2m_max": daily_max,
            "temperature_2m_min": daily_min,
            "weather_code": daily_code,
            "precipitation_probability_max": daily_precip,
        },
    }


def main() -> int:
    try:
        raw = sys.stdin.read()
        query = json.loads(raw) if raw.strip() else {}
        if not isinstance(query, dict):
            query = {}
        forecast = build_forecast(query, resolve_settings(load_plugin_settings()))
    except ProviderError as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception as error:
        print(f"unexpected error: {error}", file=sys.stderr)
        return 1
    json.dump(forecast, sys.stdout, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
