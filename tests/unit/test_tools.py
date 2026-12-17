"""Unit tests for the agent's simple, offline tools."""

from app.agent import get_current_time, get_weather


def test_weather_for_san_francisco() -> None:
    assert get_weather("weather in San Francisco") == "It's 60 degrees and foggy."
    assert get_weather("SF today") == "It's 60 degrees and foggy."


def test_weather_elsewhere() -> None:
    assert get_weather("Mumbai") == "It's 90 degrees and sunny."


def test_current_time_in_san_francisco_uses_pacific_time() -> None:
    result = get_current_time("san francisco")
    assert result.startswith("The current time for query san francisco is ")
    assert result.endswith(("PST-0800", "PDT-0700"))


def test_current_time_for_unknown_city() -> None:
    result = get_current_time("Atlantis")
    assert result == "Sorry, I don't have timezone information for query: Atlantis."
