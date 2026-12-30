# Pingala MCP server

An [MCP](https://modelcontextprotocol.io) server for [Pingala](https://pingala.iitk.ac.in), the IIT Kanpur campus portal. It lets an AI assistant such as Claude Code or OpenCode read your timetable, grades, attendance and other portal pages, and fill in portal forms for you.

This is an unofficial student project. IIT Kanpur does not run or endorse it.

## Requirements

- Python 3.11 or newer. It was written and tested on Linux; macOS and Windows are untested.
- [uv](https://docs.astral.sh/uv/), which installs the Python dependencies on first run.
- The IITK network or VPN.

## Setup

```bash
git clone https://github.com/Ketan-Agarwal/pingala-mcp.git
```

Claude Code:

```bash
claude mcp add pingala -e PINGALA_USER=your_username -- uv run /path/to/pingala-mcp/server.py
```

OpenCode, in `opencode.json`:

```json
{
  "mcp": {
    "pingala": {
      "type": "local",
      "command": ["uv", "run", "/path/to/pingala-mcp/server.py"],
      "environment": { "PINGALA_USER": "your_username" }
    }
  }
}
```

Then ask the assistant to log in to Pingala. A password prompt opens on your machine, using `pinentry`, `zenity`, `yad` or `kdialog` if one is installed. Otherwise a password page opens in your browser, served from your own computer at `127.0.0.1`.

On Linux the server needs `DISPLAY` or `WAYLAND_DISPLAY` in its environment to open either one. On a machine with no display, such as over SSH, set `PINGALA_PASSWORD`.

## Privacy and safety

- You type the password into the prompt, outside the chat. The server keeps it in memory so it can log in again when the session expires, and never writes it to disk. Set `PINGALA_NO_CACHE_PASS=1` to stop it being kept.
- Whatever a tool returns, including grades and personal details, is sent to the AI provider you use.
- `submit_form` changes real records, and some actions such as dropping a course cannot be undone. Keep your client's approval prompt on for it and read the values before you accept.
- Change your Pingala password in a browser, because values given to `submit_form` pass through the chat.
- `timetable` saves the full timetable, which includes instructors' email addresses, in `~/.cache/pingala/`.
- The tools refuse addresses on any host other than the configured Pingala one.

## Tools

| Tool | What it does |
|---|---|
| `login`, `logout`, `status`, `keepalive` | Manage the session |
| `timetable`, `course_detail` | Course timetable for a semester, and a course's content page |
| `grades` | Grade sheet with SPI and CPI |
| `attendance` | Attendance records between two dates |
| `form_status` | Status of pre-registration, add/drop and other forms |
| `library_dues` | Unpaid fines and past payments |
| `complaints`, `complaint_detail` | Service complaints |
| `leave_applications` | Leave applications and the form for a new one |
| `profile`, `nominee_details` | Your student record |
| `dashboard`, `menu`, `discover` | Landing page, menu, and search by page name |
| `navigate`, `get_page`, `raw_page` | Open any other portal page |
| `submit_form` | Fill in and submit a form |

## Configuration

Settings can go in `~/.config/pingala/config.json` or in environment variables, which take priority. All are optional.

| Key | Environment variable | Default |
|---|---|---|
| `username` | `PINGALA_USER` | none |
| `base_url` | `PINGALA_BASE_URL` | `https://pingala.iitk.ac.in` |
| `timeout_seconds` | `PINGALA_TIMEOUT` | `15` |
| `cache_password` | `PINGALA_NO_CACHE_PASS=1` turns it off | `true` |
| `verify_tls` | | `true` |

`PINGALA_CONFIG` sets a different config file. `PINGALA_PASSWORD` supplies the password on machines where no prompt can open; anything that can read the server's environment can then read it.

## CAPTCHA after failed logins

Pingala asks for a CAPTCHA after several wrong passwords, and the server cannot answer it. Log in once in a browser, then try again.

## Code layout

| File | Contents |
|---|---|
| `server.py` | Entry point |
| `pingala/config.py` | Settings |
| `pingala/client.py` | HTTP session, login and CSRF tokens |
| `pingala/parsing.py` | Portal HTML to plain data |
| `pingala/prompt.py` | Password prompts |
| `pingala/app.py` | MCP server object and the decorator for tools that need a login |
| `pingala/tools/` | The tools: `session.py`, `pages.py` and `student.py` |

## Tests

The tests use a local imitation of the portal and need no account.

```bash
uv run --with pytest --with mcp --with requests --with beautifulsoup4 python -m pytest
```

## License

[MIT](LICENSE)
