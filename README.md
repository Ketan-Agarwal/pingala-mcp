# Pingala MCP server

An [MCP](https://modelcontextprotocol.io) server for [Pingala](https://pingala.iitk.ac.in), the IIT Kanpur campus portal. It lets an AI assistant such as Claude Code or OpenCode read your timetable, grades, attendance and other portal pages, and fill in portal forms for you.

This is an unofficial student project. IIT Kanpur does not run or endorse it.

## Requirements

- Python 3.11 or newer. The automated tests run on Linux, macOS and Windows, but it has only been used with the real portal on Linux.
- [uv](https://docs.astral.sh/uv/), which downloads the server and its Python dependencies on first run.
- [Git](https://git-scm.com/downloads), which uv uses to download the server.
- The IITK network or VPN.

## Setup

Claude Code:

```bash
claude mcp add pingala -e PINGALA_USER=your_username -- uvx --from git+https://github.com/Ketan-Agarwal/pingala-mcp pingala-mcp
```

OpenCode, in `opencode.json`:

```json
{
  "mcp": {
    "pingala": {
      "type": "local",
      "command": ["uvx", "--from", "git+https://github.com/Ketan-Agarwal/pingala-mcp", "pingala-mcp"],
      "environment": { "PINGALA_USER": "your_username" }
    }
  }
}
```

To run a copy you have cloned, use `uv run /path/to/pingala-mcp/server.py` as the command.

Then ask the assistant to log in to Pingala. A password prompt opens on your machine, using `pinentry`, `zenity`, `yad` or `kdialog` if one is installed. Otherwise a password page opens in your browser, served from your own computer at `127.0.0.1`.

On Linux the server needs `DISPLAY` or `WAYLAND_DISPLAY` in its environment to open either one. On a machine with no display, such as over SSH, set `PINGALA_PASSWORD`.

## Privacy and safety

- You type the password into the prompt, outside the chat. The server keeps it in memory so it can log in again when the session expires, and never writes it to disk. Set `PINGALA_NO_CACHE_PASS=1` to stop it being kept.
- Whatever a tool returns, including grades and personal details, is sent to the AI provider you use.
- `submit_form` changes real records, and some actions such as dropping a course cannot be undone. By default it only previews the changes, and it submits when called with `dry_run=false`. Keep your client's approval prompt on for it and read the values before you accept.
- Tools that only read your data are marked read-only, which some clients use to decide when to ask you. `navigate`, `get_page`, `raw_page` and `discover` are not marked, because they open portal links and a link might perform an action.
- Change your Pingala password in a browser, because values given to `submit_form` pass through the chat.
- `timetable` saves the full timetable, which includes instructors' email addresses, in `~/.cache/pingala/`.
- The tools refuse addresses on any host other than the configured Pingala one.

## Tools

| Tool | What it does |
|---|---|
| `login`, `logout`, `status`, `keepalive` | Manage the session |
| `timetable`, `course_detail` | Course timetable for a semester, and a course's content page |
| `find_courses` | Search the timetable by words, department, free time, or courses it must not clash with |
| `check_clashes` | Overlaps between the courses you name |
| `grades` | Grade sheet with SPI and CPI |
| `attendance` | Attendance records between two dates |
| `form_status` | Status of pre-registration, add/drop and other forms |
| `library_dues` | Unpaid fines and past payments |
| `complaints`, `complaint_detail` | Service complaints |
| `leave_applications` | Leave applications and the form for a new one |
| `profile`, `nominee_details` | Your student record |
| `dashboard`, `menu`, `discover` | Landing page, menu, and search by page name |
| `navigate`, `get_page`, `raw_page` | Open any other portal page |
| `submit_form` | Preview a filled-in form, then submit it |

### Limits of the clash check

- Some labs and tutorials list the times of every batch, so a reported clash may not affect your batch.
- Some courses have a lab or tutorial with no time in the timetable. These are returned as `untimed` and could still clash.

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
| `pingala/__main__.py` | Entry point; `server.py` runs it from a cloned copy |
| `pingala/config.py` | Settings |
| `pingala/client.py` | HTTP session, login and CSRF tokens |
| `pingala/parsing.py` | Portal HTML to plain data |
| `pingala/timetable.py` | Course search and clash checks |
| `pingala/prompt.py` | Password prompts |
| `pingala/app.py` | MCP server object and the decorator for tools that need a login |
| `pingala/tools/` | The tools: `session.py`, `pages.py` and `student.py` |

## Tests

The tests use a local imitation of the portal and need no account.

```bash
uv run pytest
```

## License

[MIT](LICENSE)
