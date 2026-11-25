import pytest

from app.transformers import result_types


@pytest.fixture(autouse=True)
def custom_conversion_mapping(monkeypatch):
    """Tests use their own fictional custom conversion, independent of config/result_types.json."""
    monkeypatch.setattr(result_types, "custom_conversions", lambda: {"orderconfirmed": "purchase"})
