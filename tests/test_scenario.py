"""Offline tests for the scenario loader and the Presale config."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src.scenario import ScenarioError, load_scenario

ROOT = Path(__file__).resolve().parent.parent


def test_presale_loads_and_prompt_is_fully_rendered() -> None:
    scenario = load_scenario("presale")
    assert scenario.name == "presale"
    assert "$" not in scenario.system_prompt  # no unfilled placeholders
    assert "Aisha" in scenario.system_prompt and "VoxaFlow" in scenario.system_prompt


def test_prompt_contains_the_scope_rules() -> None:
    prompt = load_scenario("presale").system_prompt.lower()
    for rule in ("prices", "discounts", "competitors", "timelines", "contract"):
        assert rule in prompt, f"prompt is missing the {rule!r} rule"


def test_prompt_sets_the_language_rules() -> None:
    prompt = load_scenario("presale").system_prompt
    assert "Devanagari" in prompt
    assert "never write Hindi words in Latin letters" in prompt
    assert "वोक्साफ्लो" in prompt  # Hindi spelling of the company name is supplied


def test_prompt_keeps_company_name_in_latin_for_english_replies() -> None:
    prompt = load_scenario("presale").system_prompt
    assert "In an English reply write the company name as VoxaFlow in Latin letters" in prompt
    # the Hindi rule must stay next to it
    assert "Write the company name as वोक्साफ्लो" in prompt


def test_prompt_keeps_replies_short() -> None:
    assert "under 35 words" in load_scenario("presale").system_prompt


def test_prompt_never_asks_for_an_email_by_voice() -> None:
    assert "Do not ask for an email" in load_scenario("presale").system_prompt


def test_prompt_requires_apology_persona_and_no_invented_claims() -> None:
    prompt = load_scenario("presale").system_prompt
    assert "start with a short apology" in prompt
    assert "Never say that you are the product" in prompt
    assert "Do not add claims that are not in the facts" in prompt


def test_greetings_exist_in_both_languages() -> None:
    scenario = load_scenario("presale")
    assert scenario.greeting("en").startswith("Hello")
    assert scenario.greeting("hi").startswith("नमस्ते")
    assert scenario.greeting("fr") == scenario.greeting("en")  # falls back to English


def test_voice_is_a_valid_female_config() -> None:
    config = load_scenario("presale").config
    assert config["bot"]["gender"] == "female"
    assert config["voice"]["language_codes"] == {"en": "en-IN", "hi": "hi-IN"}


def test_unknown_scenario_raises_clear_error() -> None:
    with pytest.raises(ScenarioError):
        load_scenario("does-not-exist")


def test_prompt_with_unknown_field_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "prompts").mkdir()
    (tmp_path / "scenarios" / "x.yaml").write_text(
        "company: {name: A, product: p, description: d}\n"
        "bot: {name: B}\ngreeting: {en: hi}\nvoice: {}\nstt: {}\nturn: {}\n",
        encoding="utf-8",
    )
    (tmp_path / "prompts" / "x_system_prompt.txt").write_text("hello $nope", encoding="utf-8")
    with pytest.raises(ScenarioError):
        load_scenario("x", config_dir=tmp_path)


def test_eval_sentences_are_well_formed() -> None:
    with (ROOT / "tests" / "eval" / "sentences.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    ids = [row["id"] for row in rows]
    assert len(ids) == len(set(ids)) == 20
    assert {row["lang"] for row in rows} == {"en", "hi", "hinglish"}
    assert all(row["text"].strip() for row in rows)
