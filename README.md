# Home Assistant weather provider for DMS

A DMS plugin that serves a Home Assistant `weather.*` entity to the bar,
dashboard, island and lock screen. It speaks DMS's plugin weather-provider
protocol: DMS runs `fetch.py` with the selected coordinates on stdin and reads
an Open-Meteo-shaped forecast from stdout.

## Requirements

- DMS 2.1.0 or newer (weather plugin providers)
- A Home Assistant long-lived access token
- A weather entity that supports daily and/or hourly forecasts

## Configure

Open **Settings → Plugins → Home Assistant Weather** and set:

| Setting | Meaning |
| --- | --- |
| Home Assistant URL | Base URL of your instance, e.g. `https://ha.example.com` |
| Long-lived access token | Created in Home Assistant under **Profile → Security** |
| Weather entity | The `weather.*` entity used for the forecast; defaults to `weather.home` |
| Sensor entities | Optional comma-separated sensors for current readings |
| Request timeout | Per-request timeout, 8 seconds by default |
| Verify TLS certificate | Turn off only for a self-signed certificate |

`sensorEntities` is optional. Use it to take current readings from direct
sensors instead of the weather entity, e.g.
`sensor.station_temperature, sensor.station_humidity`. Each sensor overrides
only the reading it reports, based on its
`device_class`/`unit_of_measurement` (temperature, humidity, pressure,
wind speed or wind direction). Everything else still comes from the weather
entity.

DMS stores plugin settings, including the token, as plain text in
`~/.config/dms/plugin_settings.json`. Use a dedicated token so you can revoke
it independently.

Environment variables override the settings for one-off runs: `HA_URL`,
`HA_TOKEN` and `HA_WEATHER_ENTITY` (forecast entity).

## Test it

Pass the coordinates DMS would use; DMS passes it, though the script doesn't need it.

```sh
printf '{"latitude":41.77,"longitude":-82.68}\n' | ./fetch.py | python3 -m json.tool
```

A failure prints a reason to stderr and exits non-zero.

## Install

Copy or symlink the directory into your user plugin directory. The folder name
does not have to match the plugin id, but `haWeather` keeps it obvious.

```sh
mkdir -p ~/.config/dms/plugins
ln -s ~/git/dms/haWeather ~/.config/dms/plugins/haWeather
chmod +x ~/git/dms/haWeather/fetch.py
```

If it doesn't show up right away, rescan with dms ipc:

```sh
dms ipc call plugin-scan scan
dms ipc call plugins enable haWeather
dms ipc call plugins list
```

After editing an already-loaded plugin's manifest, re-read it with:

```sh
dms ipc call plugin-scan rescan haWeather
```

## Make it the panel provider

Open **Settings → Weather → Weather providers**. Enable **Home Assistant** and
drag it to the top; the first enabled provider supplies the panel. Leave
Open-Meteo enabled underneath as a fallback. The provider only appears in that
list while the plugin is loaded.

## How it maps Home Assistant to DMS

- Current temperature, humidity, pressure, wind speed/bearing and condition
  come from the weather entity.
- When sensor entities are set, their matching current readings override the
  weather entity's values; missing readings still come from the weather entity.
- Daily and hourly entries come from the
  `weather.get_forecasts` service response for the weather entity.
- Home Assistant conditions are mapped to WMO weather codes.
- Units are converted to °C, km/h, hPa and metres.
- Sunrise/sunset and moon times are left out, so DMS computes them from the
  coordinates.
- `is_day` is derived from the sun's elevation at the selected coordinates.

Only `temperature_2m`, `weather_code` and `precipitation_probability` are
available per hour because that is all Home Assistant's hourly forecast
provides; DMS fills or hides the rest.
