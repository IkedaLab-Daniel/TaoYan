import subprocess
import sys

import pytest

from taoyan.llm.settings import LlmSettings, SettingsError, load_settings


def load(tmp_path, text, **environ):
    (tmp_path / ".env").write_text(text)
    return load_settings(tmp_path, environ)


@pytest.mark.parametrize("line", ['GROQ_API_KEY="gsk_x"', "GROQ_API_KEY= gsk_x ", "GROQ_API_KEY='gsk_x'",
                                  "export GROQ_API_KEY=gsk_x", 'GROQ_API_KEY=" gsk_x "', "GROQ_API_KEY=gsk_x\r"])
def test_key_is_tidied(tmp_path, line):
    assert load(tmp_path, line + "\n").api_key == "gsk_x"


@pytest.mark.parametrize("text", ["", "GROQ_API_KEY=\n", 'GROQ_API_KEY=""\n', "GROQ_API_KEY=   \n"])
def test_blank_key_is_none(tmp_path, text):
    assert load(tmp_path, text) is None


def test_no_env_file(tmp_path):
    assert load_settings(tmp_path, {}) is None
    assert load_settings(tmp_path, {"GROQ_API_KEY": "gsk_env"}).api_key == "gsk_env"


def test_defaults(tmp_path):
    assert load(tmp_path, "GROQ_API_KEY=k") == LlmSettings("k", "openai/gpt-oss-120b", 8, 10, 8000)


def test_the_template_with_a_key_gives_the_defaults(tmp_path):
    from pathlib import Path
    template = (Path(__file__).parents[2] / "example.env").read_text()
    assert load(tmp_path, template.replace("GROQ_API_KEY=", "GROQ_API_KEY=k", 1)) == load(tmp_path, "GROQ_API_KEY=k")


def test_environment_wins_over_file(tmp_path):
    s = load(tmp_path, "GROQ_API_KEY=file\nTAOYAN_LLM_MODEL=a/b\n", GROQ_API_KEY="env", TAOYAN_LLM_CALLS_PER_RUN="4")
    assert (s.api_key, s.model, s.calls_per_run) == ("env", "a/b", 4)
    assert load(tmp_path, "GROQ_API_KEY=file\n", GROQ_API_KEY="").api_key == "file"


@pytest.mark.parametrize("name", ["TAOYAN_LLM_CALLS_PER_RUN", "TAOYAN_LLM_REQUESTS_PER_MINUTE",
                                  "TAOYAN_LLM_TOKENS_PER_MINUTE"])
@pytest.mark.parametrize("value", ["lots", "0", "-1", "1.5", "99999999999"])
def test_bad_number_names_the_setting(tmp_path, name, value):
    with pytest.raises(SettingsError, match=name) as e:
        load(tmp_path, f"GROQ_API_KEY=gsk_x\n{name}={value}\n")
    assert value not in str(e.value) or value in "0-1"


@pytest.mark.parametrize("key", ["gsk x", "gsk_\u00e9", "gsk_\x07"])
def test_impossible_key_is_named_not_shown(tmp_path, key):
    with pytest.raises(SettingsError, match="GROQ_API_KEY") as e:
        load_settings(tmp_path, {"GROQ_API_KEY": key})
    assert key not in str(e.value)


def test_key_never_in_text(tmp_path):
    s = load(tmp_path, "GROQ_API_KEY=gsk_secret")
    assert "gsk_secret" not in repr(s) and "gsk_secret" not in str(s)


def test_tracing_is_off():
    code = ("import taoyan.llm\nfrom langsmith.utils import tracing_is_enabled\n"
            "raise SystemExit(1 if tracing_is_enabled() else 0)")
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING"):
        assert subprocess.run([sys.executable, "-c", code], env={name: "true"}, timeout=30).returncode == 0, name
