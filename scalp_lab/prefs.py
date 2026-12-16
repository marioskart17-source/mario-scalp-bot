"""Tiny saved-settings store for the dashboard (results/dash_prefs.json). Never stores passwords."""
from __future__ import annotations
import json, os

UI_KEYS = {"theme": str, "sound": bool, "desktop": bool, "n_trade": bool, "n_result": bool, "n_alert": bool, "n_backtest": bool,
           "read_before": float, "cleared_before": float, "photo": str, "risk_toggle": bool}


def load(path: str = "results/dash_prefs.json") -> dict:
    try:
        return json.load(open(path))
    except Exception:
        return {}


def clean_ui(d: dict) -> dict:
    out = {}
    for k, typ in UI_KEYS.items():
        if k in d and isinstance(d[k], (typ, int, float)) and not (typ is str and not isinstance(d[k], str)):
            v = d[k]
            if typ is str:
                v = v[:250000] if k == "photo" else v[:20]
                if k == "theme" and v not in ("dark", "light"):
                    continue
                if k == "photo" and v and not v.startswith("data:image/"):
                    continue
            out[k] = typ(v) if typ is not str else v
    return out


def save(bot: dict | None, ui: dict | None, path: str = "results/dash_prefs.json") -> dict:
    cur = load(path)
    if bot is not None:
        cur["bot"] = bot
    if ui is not None:
        cur["ui"] = {**cur.get("ui", {}), **clean_ui(ui)}
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    json.dump(cur, open(path, "w"))
    return cur
