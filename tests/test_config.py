import pytest

from sf_org_health.config import ConfigError, load_config

GOOD = {
    "SF_INSTANCE_URL": "https://lakeside-supply.my.salesforce.com/",
    "SF_ACCESS_TOKEN": "00D000000000001!placeholder",
}


def test_loads_required_values_and_defaults_api_version():
    config = load_config(GOOD)
    assert config.instance_url == "https://lakeside-supply.my.salesforce.com"
    assert config.api_version == "62.0"


def test_token_is_not_in_repr():
    assert "placeholder" not in repr(load_config(GOOD))


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"SF_INSTANCE_URL": ""}, "SF_INSTANCE_URL is not set"),
        ({"SF_INSTANCE_URL": "http://lakeside-supply.my.salesforce.com"}, "https URL"),
        ({"SF_INSTANCE_URL": "https://lakeside-supply.my.salesforce.com/home"}, "https URL"),
        ({"SF_ACCESS_TOKEN": "  "}, "SF_ACCESS_TOKEN is not set"),
        ({"SF_API_VERSION": "v62"}, "SF_API_VERSION"),
    ],
)
def test_rejects_bad_config(override, message):
    with pytest.raises(ConfigError, match=message):
        load_config({**GOOD, **override})
