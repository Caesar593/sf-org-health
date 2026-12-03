import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlparse

DEFAULT_API_VERSION = "62.0"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    instance_url: str
    access_token: str = field(repr=False)
    api_version: str = DEFAULT_API_VERSION


def load_config(env: Mapping[str, str]) -> Config:
    instance_url = env.get("SF_INSTANCE_URL", "").strip().rstrip("/")
    token = env.get("SF_ACCESS_TOKEN", "").strip()
    api_version = env.get("SF_API_VERSION", "").strip() or DEFAULT_API_VERSION

    if not instance_url:
        raise ConfigError("SF_INSTANCE_URL is not set")
    parsed = urlparse(instance_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path:
        raise ConfigError(
            "SF_INSTANCE_URL must be an https URL with no path, "
            "e.g. https://yourdomain.my.salesforce.com"
        )
    if not token:
        raise ConfigError("SF_ACCESS_TOKEN is not set")
    if not re.fullmatch(r"\d+\.0", api_version):
        raise ConfigError(f"SF_API_VERSION must look like 62.0, got {api_version!r}")
    return Config(instance_url, token, api_version)
