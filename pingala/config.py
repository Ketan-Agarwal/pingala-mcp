"""Settings from the config file and environment variables."""

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "username": "",
    "base_url": "https://pingala.iitk.ac.in",
    "login_path": "/IITK-0/login",
    "login_check_path": "/IITK-0/logincheck",
    "login_post_path": "/IITK-0/j_spring_security_check",
    "logout_path": "/IITK-0/j_spring_security_logout",
    "timeout_seconds": 15,
    "verify_tls": True,
    "cache_password": True,
}


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    path = Path(
        os.environ.get("PINGALA_CONFIG")
        or Path.home() / ".config" / "pingala" / "config.json"
    )
    if path.exists():
        user_cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in user_cfg.items() if k in DEFAULTS and v is not None})
    if os.environ.get("PINGALA_USER"):
        cfg["username"] = os.environ["PINGALA_USER"]
    if os.environ.get("PINGALA_BASE_URL"):
        cfg["base_url"] = os.environ["PINGALA_BASE_URL"]
    if os.environ.get("PINGALA_TIMEOUT"):
        cfg["timeout_seconds"] = int(os.environ["PINGALA_TIMEOUT"])
    if os.environ.get("PINGALA_NO_CACHE_PASS", "").lower() in ("1", "true", "yes"):
        cfg["cache_password"] = False
    cfg["base_url"] = cfg["base_url"].rstrip("/")
    return cfg


CFG = load_config()
