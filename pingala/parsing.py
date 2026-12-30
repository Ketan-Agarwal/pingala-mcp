"""Turn portal HTML into plain data."""

import html as html_lib
import re
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag


def logged_in(html: str) -> bool:
    return "j_spring_security_check" not in html


def page_title(soup: BeautifulSoup) -> str:
    return soup.title.get_text(strip=True) if soup.title else ""


def _option_value(option: Tag) -> str:
    return option.get("value", option.get_text(strip=True))


def parse_fields(form: Tag) -> dict[str, dict[str, Any]]:
    """Form fields with the values a browser would submit by default."""
    fields: dict[str, dict[str, Any]] = {}
    for el in form.find_all(["input", "textarea", "select"])[:400]:
        name = el.get("name")
        kind = (el.get("type") or el.name).lower() if el.name == "input" else el.name
        if not name or kind in ("submit", "button", "reset"):
            continue
        if kind in ("radio", "checkbox"):
            field = fields.setdefault(name, {"type": kind, "value": [], "options": []})
            value = el.get("value", "on")
            field["options"].append(value)
            if el.has_attr("checked"):
                field["value"].append(value)
        elif kind == "select":
            options = el.find_all("option")
            chosen = [o for o in options if o.has_attr("selected")]
            if el.has_attr("multiple"):
                value = [_option_value(o) for o in chosen]
            else:
                value = _option_value((chosen or options)[0]) if options else ""
            fields[name] = {
                "type": kind,
                "value": value,
                "options": [_option_value(o) for o in options[:60]],
            }
        else:
            value = el.get_text() if kind == "textarea" else el.get("value", "")
            fields[name] = {"type": kind, "value": value}
    return fields


def parse_page(html: str, page_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    title = page_title(soup)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    links: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        links.setdefault(urljoin(page_url, a["href"]), " ".join(a.get_text().split())[:80])

    tables = []
    for table in soup.find_all("table")[:10]:
        rows = [
            [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            for tr in table.find_all("tr")[:100]
        ]
        rows = [r for r in rows if any(r)]
        if rows:
            tables.append({"rows": rows})

    return {
        "url": page_url,
        "title": title,
        "text": " ".join(soup.get_text().split())[:20000],
        "tables": tables,
        "forms": [
            {
                "method": (form.get("method") or "GET").upper(),
                "action": urljoin(page_url, form.get("action") or page_url),
                "fields": parse_fields(form),
            }
            for form in soup.find_all("form")[:10]
        ],
        "links": [{"href": h, "text": t} for h, t in list(links.items())[:60]],
        "logged_in": logged_in(html),
    }


def select_options(html: str, name: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", id=name) or soup.find("select", attrs={"name": name})
    if select is None:
        return []
    return [
        (o["value"].strip(), " ".join(o.get_text().split()))
        for o in select.find_all("option")
        if o.get("value", "").strip()
    ]


def parse_grades(page: str) -> dict[str, Any]:
    """Parse viewGradesToStudent. Its <tr>s are never closed and the course
    type sits in a readonly <input>, so BeautifulSoup's table parse nests
    rows; split on <tr> and read cells directly instead."""
    def clean(s: str) -> str:
        s = re.sub(r"<[^>]+>", " ", s)
        return re.sub(r"\s+", " ", html_lib.unescape(s)).strip()

    def label(name: str) -> str:
        m = re.search(rf"<strong>{name}:</strong>.*?<div[^>]*>(.*?)</div>", page, re.S)
        return clean(m.group(1)) if m else ""

    courses: list[dict[str, str]] = []
    semesters: list[dict[str, str]] = []
    body = page[page.find("<tbody"):]
    for chunk in re.split(r"<tr\b[^>]*>", body)[1:]:
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", chunk, re.S)
        cpi = re.search(r"CPI/SPI\s*--\s*([\d.]+)\s*/\s*([\d.]+)", clean(chunk))
        if len(cells) >= 11 and clean(cells[0]).isdigit():
            ctype = re.search(r'value="([^"]*)"', cells[5])
            courses.append({
                "session": clean(cells[1]),
                "semester": clean(cells[2]),
                "course_id": clean(cells[3]),
                "course_name": clean(cells[4]),
                "course_type": ctype.group(1) if ctype else clean(cells[5]),
                "grade": clean(cells[6]),
                "credits": clean(cells[7]),
                "repeat_substitute": clean(cells[8]),
                "repeat_substitute_course": clean(cells[9]),
                "remarks": clean(cells[10]),
            })
        if cpi and courses:
            semesters.append({
                "session": courses[-1]["session"],
                "semester": courses[-1]["semester"],
                "cpi": cpi.group(1),
                "spi": cpi.group(2),
            })
    return {
        "current_cpi": label("Current CPI"),
        "current_course_credits": label("Current Course Credits"),
        "semesters": semesters,
        "courses": courses,
    }


def parse_response(r: requests.Response) -> dict[str, Any]:
    return {**parse_page(r.text, r.url), "ok": r.status_code == 200, "status_code": r.status_code}


def parse_menu(html: str) -> list[dict[str, str]]:
    """Every page in the portal menu as {link, name}, sorted by name."""
    load_form = r"javascript:loadForm(?:ext)?\('([^']+)'"
    names = {link: link for link in re.findall(load_form, html)}
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=re.compile(load_form)):
        text = " ".join(a.get_text().split())
        if text:
            names[re.search(load_form, a["href"]).group(1)] = text
    for option in soup.find_all("option", value=re.compile(r"^\s*[a-zA-Z]")):
        text = " ".join(option.get_text().split())
        if text:
            names[option["value"].strip()] = text
    return sorted(
        ({"link": k, "name": v} for k, v in names.items()), key=lambda i: i["name"].lower()
    )


def login_fields(html: str) -> dict[str, str] | None:
    """Text and hidden fields (including _csrf) of the login form."""
    for form in BeautifulSoup(html, "html.parser").find_all("form"):
        if "j_spring_security_check" in form.get("action", ""):
            return {
                name: field["value"]
                for name, field in parse_fields(form).items()
                if field["type"] not in ("checkbox", "radio")
            }
    return None
