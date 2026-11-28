import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

PluginSettings {
    id: root
    pluginId: "haWeather"

    StyledText {
        width: parent.width
        wrapMode: Text.Wrap
        text: "Create a long-lived access token in Home Assistant under Profile → Security, then paste it below. DMS stores plugin settings, including the token, as plain text in ~/.config/dms/plugin_settings.json, so use a dedicated token you can revoke."
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.surfaceVariantText
    }

    StringSetting {
        settingKey: "hassUrl"
        label: "Home Assistant URL"
        description: "e.g. http://homeassistant.local:8123"
        placeholder: "https://homeassistant.example.com"
        defaultValue: ""
    }

    StringSetting {
        settingKey: "hassToken"
        label: "Long-lived access token"
        placeholder: "eyJhbGciOi…"
        defaultValue: ""
    }

    StringSetting {
        settingKey: "forecastEntity"
        label: "Weather entity"
        description: "The weather entity that supplies the forecast."
        placeholder: "weather.home"
        defaultValue: "weather.home"
    }

    StringSetting {
        settingKey: "sensorEntities"
        label: "Sensor entities"
        description: "Optional comma-separated sensors for current readings. Each one overrides only the temperature, humidity, pressure, wind speed or wind direction it reports."
        placeholder: "sensor.outdoor_temperature, sensor.outdoor_humidity"
        defaultValue: ""
    }

    ToggleSetting {
        settingKey: "verifyTls"
        label: "Verify TLS certificate"
        description: "Turn off only for a self-signed certificate."
        defaultValue: true
    }
}
