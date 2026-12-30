"""Password prompts that open outside the MCP client.

Terminal prompts are left out on purpose: the client is usually reading the
same terminal, so typed characters could end up in the chat.
"""

import html
import os
import secrets
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, unquote

TIMEOUT_SECONDS = 180
GPG_ERR_CANCELED = 99

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Pingala login</title>
<style>:root{{color-scheme:light dark}}body{{font:16px system-ui,sans-serif;max-width:22rem;margin:15vh auto;padding:0 1rem}}
label,input{{display:block;width:100%;box-sizing:border-box}}input{{font:inherit;padding:.5rem;margin:.5rem 0 1rem}}
button{{font:inherit;padding:.4rem 1rem}}</style>{body}</html>"""
FORM = """<h1>Pingala login</h1><form method="post"><label for="p">Password for {user}</label>
<input id="p" type="password" name="password" autocomplete="current-password" autofocus>
<button>Log in</button> <button name="cancel" value="1">Cancel</button></form>"""
DONE = "<p>You can close this tab.</p>"


class PromptCancelled(RuntimeError):
    def __init__(self) -> None:
        super().__init__("password prompt cancelled")


def _ask_pinentry(binary: str, user: str) -> str | None:
    """Ask through pinentry's Assuan protocol. None if it cannot open."""
    with subprocess.Popen(
        [binary],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        bufsize=1,
    ) as proc:

        def reply() -> list[str]:
            lines = []
            for line in proc.stdout:
                lines.append(line.rstrip("\n"))
                if line.startswith(("OK", "ERR")):
                    break
            return lines

        def send(command: str) -> list[str]:
            proc.stdin.write(command + "\n")
            return reply()

        reply()  # greeting
        send(f"SETDESC {quote(f'Pingala login ({user})', safe=' ()')}")
        send("SETPROMPT Password:")
        lines = send("GETPIN")
        send("BYE")

    for line in lines:
        if line.startswith("D "):
            return unquote(line[2:])
        if line.startswith("ERR ") and int(line.split()[1]) & 0xFFFF == GPG_ERR_CANCELED:
            raise PromptCancelled
    return None


def _ask_dialog(command: list[str]) -> str:
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise RuntimeError("no password was entered in time") from None
    if r.returncode != 0:
        raise PromptCancelled
    return r.stdout.rstrip("\n")


def _ask_browser(user: str) -> str:
    """Serve a password form once on the loopback address and open it in the
    default browser. The random path keeps other pages from posting to it."""
    path = "/" + secrets.token_urlsafe(24)
    answer: dict[str, list[str]] = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # an idle connection must not block the prompt

        def log_message(self, *args: object) -> None:
            pass

        def reply(self, body: str) -> None:
            page = PAGE.format(body=body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(page)

        def do_GET(self) -> None:
            if self.path == path:
                self.reply(FORM.format(user=html.escape(user)))
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            # Read the body even if it is refused: closing with unread data
            # resets the connection before the client sees the reply.
            body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            if self.path != path:
                self.send_error(404)
                return
            answer.update(parse_qs(body, keep_blank_values=True))
            self.reply(DONE)

    with HTTPServer(("127.0.0.1", 0), Handler) as httpd:
        # A child process, because a browser may write to stdout, which
        # carries the MCP messages here.
        subprocess.Popen(
            [sys.executable, "-m", "webbrowser", f"http://127.0.0.1:{httpd.server_port}{path}"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while not answer and (left := deadline - time.monotonic()) > 0:
            httpd.timeout = left
            httpd.handle_request()
    if not answer:
        raise RuntimeError("no password was entered in the browser page in time")
    if "cancel" in answer:
        raise PromptCancelled
    return answer["password"][0]


def ask_password(user: str) -> str:
    """Ask with the first installed dialog program, or a page in the browser
    if there is none. Raises RuntimeError if no password is given."""
    has_display = sys.platform in ("darwin", "win32") or bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )
    if not has_display:
        raise RuntimeError(
            "no display to ask for the password on; set PINGALA_PASSWORD in "
            "the MCP server's environment"
        )
    for binary in ("pinentry-mac", "pinentry-gnome3", "pinentry-qt", "pinentry-gtk-2", "pinentry"):
        if shutil.which(binary):
            try:
                password = _ask_pinentry(binary, user)
            except OSError:
                continue
            if password:
                return password
    title, text = "Pingala login", f"Password for {user}"
    for command in (
        ["zenity", "--password", f"--title={title}"],
        ["yad", "--entry", "--hide-text", f"--title={title}", f"--text={text}"],
        ["kdialog", "--title", title, "--password", text],
    ):
        if shutil.which(command[0]):
            return _ask_dialog(command)
    return _ask_browser(user)
