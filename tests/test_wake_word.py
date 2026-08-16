from __future__ import annotations

from app.voice.wake_word import extract_command, is_greeting_only


def test_extract_command_returns_none_when_wake_word_absent():
    assert extract_command("dime la hora", "jarvis") is None


def test_extract_command_returns_empty_when_wake_word_said_alone():
    assert extract_command("jarvis", "jarvis") == ""


def test_extract_command_strips_punctuation_after_wake_word():
    assert extract_command("Jarvis, ¿qué hora es?", "jarvis") == "qué hora es"


def test_extract_command_is_case_insensitive():
    assert extract_command("JARVIS dime la hora", "jarvis") == "dime la hora"


def test_extract_command_returns_the_rest_of_the_sentence():
    assert extract_command("jarvis abre el navegador", "jarvis") == "abre el navegador"


def test_is_greeting_only_true_for_empty_string():
    assert is_greeting_only("") is True


def test_is_greeting_only_true_for_known_fillers():
    assert is_greeting_only("hola") is True
    assert is_greeting_only("Hola.") is True
    assert is_greeting_only("hey") is True


def test_is_greeting_only_false_for_a_real_command():
    assert is_greeting_only("dime la hora") is False
