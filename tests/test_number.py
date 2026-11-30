"""Retention days number entity must satisfy Home Assistant's number interface."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from custom_components.less_records.number import RetentionDays
from homeassistant.components.number import NumberEntityDescription, NumberMode


def test_number_entity_description_supports_ha_platform_registration():
    entry = SimpleNamespace(
        entry_id="test-entry",
        data={"policies": {"a": 30}, "label_simulations": {"a": True}},
        options={},
    )
    hass = MagicMock()
    with patch(
        "custom_components.less_records.entity.lr.async_get",
        return_value=SimpleNamespace(labels={}),
    ):
        sensor = RetentionDays(SimpleNamespace(entry=entry, hass=hass), "a")

    assert isinstance(sensor.entity_description, NumberEntityDescription)
    assert sensor.native_unit_of_measurement is None
    assert sensor.native_min_value == 1
    assert sensor.native_max_value >= 30
    assert sensor.native_step == 1
    assert sensor.mode == NumberMode.BOX
    assert sensor.native_value == 30
    assert sensor.unique_id.endswith("_retention_days")
