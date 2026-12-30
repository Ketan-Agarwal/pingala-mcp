import shlex
import sys

import pytest

from pingala import prompt


def fake_pinentry(tmp_path, answer):
    path = tmp_path / "pinentry"
    path.write_text(
        "#!/bin/sh\necho OK ready\nwhile read cmd rest; do\n"
        f'case $cmd in GETPIN) echo "{answer}";; *) echo OK;; esac\n'
        "[ $cmd = BYE ] && exit\ndone\n"
    )
    path.chmod(0o755)
    return str(path)


def test_pinentry_password_is_decoded(tmp_path):
    assert prompt._ask_pinentry(fake_pinentry(tmp_path, "D pa%25ss\nOK"), "student") == "pa%ss"


def test_pinentry_cancel_and_failure_differ(tmp_path):
    with pytest.raises(prompt.PromptCancelled):
        prompt._ask_pinentry(fake_pinentry(tmp_path, "ERR 83886179 cancelled"), "student")
    assert prompt._ask_pinentry(fake_pinentry(tmp_path, "ERR 83918950 no tty"), "student") is None


@pytest.fixture
def browser(tmp_path, monkeypatch):
    """Only a browser is available; it loads the page and posts `body`."""

    def use(body):
        script = tmp_path / "browser.py"
        script.write_text(
            "import sys, urllib.error\nfrom urllib.request import urlopen\n"
            "url = sys.argv[1]\n"
            "try:\n    urlopen(url + 'x', b'password=wrong-path')\n"
            "except urllib.error.HTTPError:\n    pass\n"
            "assert b'Password for &lt;student&gt;' in urlopen(url).read()\n"
            f"urlopen(url, {body!r}).read()\n"
        )
        monkeypatch.setenv("BROWSER", f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} %s")

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(prompt.shutil, "which", lambda name: None)
    monkeypatch.setattr(prompt, "TIMEOUT_SECONDS", 15)
    return use


def test_browser_is_used_without_dialog_programs(browser):
    browser(b"password=pa%25s+s%26")
    assert prompt.ask_password("<student>") == "pa%s s&"


def test_browser_cancel(browser):
    browser(b"password=&cancel=1")
    with pytest.raises(prompt.PromptCancelled):
        prompt.ask_password("<student>")


def test_browser_timeout(browser, monkeypatch):
    monkeypatch.setenv("BROWSER", "true %s")
    monkeypatch.setattr(prompt, "TIMEOUT_SECONDS", 0.3)
    with pytest.raises(RuntimeError, match="in time"):
        prompt.ask_password("student")


def test_no_display(monkeypatch):
    monkeypatch.setattr(prompt.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(RuntimeError, match="PINGALA_PASSWORD"):
        prompt.ask_password("student")


def test_dialog_timeout(monkeypatch):
    monkeypatch.setattr(prompt, "TIMEOUT_SECONDS", 0.2)
    with pytest.raises(RuntimeError, match="in time"):
        prompt._ask_dialog(["sleep", "5"])
