import json
from pathlib import Path


def test_h1_multilingual_fixtures_are_synthetic_only() -> None:
    fixtures = json.loads(
        (Path(__file__).with_name("h1_multilingual_fixtures.json")).read_text(
            encoding="utf-8"
        )
    )
    assert {fixture["locale"] for fixture in fixtures} == {
        "en-IN",
        "hi-IN",
        "hi-IN-Latn",
        "te-IN",
        "te-IN-Latn",
    }
    assert all(
        "no language-quality claim" in fixture["expected"] for fixture in fixtures
    )
