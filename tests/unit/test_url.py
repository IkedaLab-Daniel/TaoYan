import pytest

from taoyan.scope.url import without_secrets


@pytest.mark.parametrize("url, kept", [
    ("https://a.example.com/x?token=1#y", "https://a.example.com/x"),
    ("https://me:pw@a.example.com/x", "https://a.example.com/x"),
    ("https://me:p@w@a.example.com", "https://a.example.com"),
    ("//me:pw@a.example.com/x", "//a.example.com/x"),
    ("https:\\\\me:pw@a.example.com", "https:\\\\a.example.com"),
    ("https://a.example.com/@me/x", "https://a.example.com/@me/x"),
    ("/@me", "/@me"), ("", ""),
])
def test_without_secrets(url, kept):
    assert without_secrets(url) == kept
