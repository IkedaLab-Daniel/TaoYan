from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_template_holds_no_key():
    lines = (ROOT / "example.env").read_text().splitlines()
    assert [line for line in lines if line.startswith("GROQ_API_KEY")] == ["GROQ_API_KEY="]


def test_real_env_file_is_ignored():
    assert ".env" in (ROOT / ".gitignore").read_text().splitlines()
