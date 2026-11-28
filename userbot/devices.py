from dataclasses import asdict, dataclass
from typing import Any

from config import TelethonDeviceConfig


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    device_model: str
    system_version: str
    app_version: str
    lang_code: str = "en"
    system_lang_code: str = "en-US"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], fallback: "DeviceInfo") -> "DeviceInfo":
        return cls(
            device_model=str(data.get("device_model") or fallback.device_model),
            system_version=str(data.get("system_version") or fallback.system_version),
            app_version=str(data.get("app_version") or fallback.app_version),
            lang_code=str(data.get("lang_code") or fallback.lang_code),
            system_lang_code=str(data.get("system_lang_code") or fallback.system_lang_code),
        )

    @classmethod
    def from_config(cls, config: TelethonDeviceConfig) -> "DeviceInfo":
        return cls(
            device_model=config.device_model,
            system_version=config.system_version,
            app_version=config.app_version,
            lang_code=config.lang_code,
            system_lang_code=config.system_lang_code,
        )


def first_value(data: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def device_from_seller_json(data: dict[str, Any], fallback: DeviceInfo) -> DeviceInfo:
    return DeviceInfo(
        device_model=first_value(data, "device", "device_model") or fallback.device_model,
        system_version=first_value(data, "sdk", "system_version") or fallback.system_version,
        app_version=first_value(data, "app_version") or fallback.app_version,
        lang_code=first_value(data, "lang_code", "lang_pack") or fallback.lang_code,
        system_lang_code=first_value(data, "system_lang_code", "system_lang_pack") or fallback.system_lang_code,
    )
