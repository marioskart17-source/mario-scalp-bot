"""
Convert an MT5 "Export Bars" file into the UTC CSV that replay_backtest.py needs.

MT5 exports are TAB separated, have <DATE> <TIME> columns, and the times are BROKER SERVER time,
not UTC. The session and news filters depend on UTC, so a wrong clock gives wrong results.

Usage (run in the backend folder):
    python convert_mt5_csv.py EURUSD15.csv EURUSD_M15.csv
    python convert_mt5_csv.py EURUSD15.csv EURUSD_M15.csv --server-tz ny7      (default)
    python convert_mt5_csv.py EURUSD15.csv EURUSD_M15.csv --server-tz zone:Europe/Athens
    python convert_mt5_csv.py EURUSD15.csv EURUSD_M15.csv --server-tz fixed:+2
    python convert_mt5_csv.py EURUSD15.csv EURUSD_M15.csv --server-tz utc

--server-tz modes
  ny7              (default) New York time + 7 hours. This is "GMT+2 in winter, GMT+3 in summer with US
                   daylight saving". Most forex brokers (IC Markets, Pepperstone, Exness, XM...) use it.
  zone:<name>      a real timezone, e.g. zone:Europe/Athens (GMT+2/+3 with EUROPEAN daylight saving).
  fixed:+2         a constant offset, no daylight saving.
  utc              the file is already UTC.

CHECK THE RESULT: the script prints when each week's first candle opens. In UTC the forex week opens
on Sunday at 21:00 (summer) or 22:00 (winter). If you see something else, the timezone mode is wrong:
try another --server-tz.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter

import pandas as pd


def _read(path: str) -> pd.DataFrame:
    """MT5 exports are tab separated and are often UTF-16 (or UTF-8 with a BOM). Detect that instead of guessing."""
    with open(path, "rb") as fh:
        head = fh.read(4096)
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc = "utf-16"
    elif head.startswith(b"\xef\xbb\xbf"):
        enc = "utf-8-sig"
    else:
        enc = "utf-8"
    first = head.decode(enc if enc != "utf-16" else "utf-16", errors="ignore").splitlines()[0] if head else ""
    sep = "\t" if "\t" in first else ";" if first.count(";") > first.count(",") else ","
    first = first.lstrip("\ufeff").strip()
    dated = bool(re.match(r"^\d{4}[.\-/]\d{2}[.\-/]\d{2}[ T]\d{2}:\d{2}", first))      # 2026.09.07 20:30,4412.20000,...
    df = pd.read_csv(path, sep=sep, encoding=enc, engine="c", index_col=False, header=None if dated else "infer")
    cols = [str(c).strip() for c in df.columns]
    if dated or (len(cols) >= 5 and all(re.fullmatch(r"-?\d+(\.\d+)?", c) for c in cols[:5])):
        # No header row (e.g. "2026.09.07 20:30,4412.20000,4412.51000,4411.25000,4411.32000,42,0" or "202609072030,441220000,...").
        df = pd.read_csv(path, sep=sep, encoding=enc, header=None, index_col=False, usecols=range(5), names=["time", "open", "high", "low", "close"], dtype=str)
        t = df["time"].str.strip()
        if t.str.fullmatch(r"\d{12}").mean() > 0.9:
            dt = pd.to_datetime(t, format="%Y%m%d%H%M", errors="coerce")
        else:
            dt = pd.to_datetime(t.str.replace(r"^(\d{4})[./](\d{2})[./](\d{2})", r"\1-\2-\3", regex=True), errors="coerce")
        df["time"] = dt.dt.strftime("%Y-%m-%d %H:%M:%S")
        has_dot = bool(df["close"].str.contains(".", regex=False).any())
        for c in ("open", "high", "low", "close"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        scale = 1.0
        if not has_dot:                                              # integer prices: find the scale that gives a believable price
            scale = 1e5
            for sc in (1e5, 1e4, 1e3, 1e2, 1.0):
                if 50 <= df["close"].median() / sc <= 50000:
                    scale = sc; break
        for c in ("open", "high", "low", "close"):
            df[c] = df[c] / scale
        print(f"Headerless file detected: {len(df):,} rows, prices divided by {scale:g}.")
        return df.dropna(subset=["time"])
    df.columns = [re.sub(r"[^a-z0-9]+", "", str(c).lower()) for c in df.columns]
    return df


def _naive_times(df: pd.DataFrame) -> pd.Series:
    if "date" in df.columns and "time" in df.columns:
        raw = df["date"].astype(str).str.replace(".", "-", regex=False) + " " + df["time"].astype(str)
    elif "time" in df.columns:
        raw = df["time"].astype(str).str.replace(r"^(\d{4})\.(\d{2})\.(\d{2})", r"\1-\2-\3", regex=True)
    elif "timestamp" in df.columns:
        num = pd.to_numeric(df["timestamp"], errors="coerce")
        if num.notna().mean() > 0.9:                      # epoch number (dukascopy-node uses milliseconds)
            unit = "ms" if num.dropna().abs().median() > 1e11 else "s"
            return pd.to_datetime(num, unit=unit, errors="coerce")
        raw = df["timestamp"].astype(str)
    else:
        raise SystemExit(f"No date/time columns found. Columns: {list(df.columns)}")
    return pd.to_datetime(raw, errors="coerce")


def to_utc(naive: pd.Series, mode: str) -> pd.Series:
    mode = mode.strip()
    if mode == "utc":
        return naive.dt.tz_localize("UTC")
    if mode == "ny7":
        wall = naive - pd.Timedelta(hours=7)
        return wall.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    if mode.startswith("zone:"):
        return naive.dt.tz_localize(mode[5:], ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    m = re.fullmatch(r"fixed:([+-]?\d+(?:\.\d+)?)", mode)
    if m:
        return (naive - pd.Timedelta(hours=float(m.group(1)))).dt.tz_localize("UTC")
    raise SystemExit(f"Unknown --server-tz '{mode}'. Use ny7, utc, zone:<name> or fixed:+2")


def convert(src: str, dst: str, server_tz: str = "ny7") -> pd.DataFrame:
    df = _read(src)
    for need in ("open", "high", "low", "close"):
        if need not in df.columns:
            raise SystemExit(f"Missing column '{need}'. Columns: {list(df.columns)}")
    naive = _naive_times(df)
    utc = to_utc(naive, server_tz)
    vol_col = next((c for c in ("tickvol", "tickvolume", "volume", "vol") if c in df.columns), None)
    out = pd.DataFrame({
        "timestamp": utc,
        "open": pd.to_numeric(df["open"], errors="coerce"),
        "high": pd.to_numeric(df["high"], errors="coerce"),
        "low": pd.to_numeric(df["low"], errors="coerce"),
        "close": pd.to_numeric(df["close"], errors="coerce"),
        "volume": pd.to_numeric(df[vol_col], errors="coerce") if vol_col else 0.0,
    })
    before = len(out)
    out = out.dropna(subset=["timestamp", "open", "high", "low", "close"])
    out = out.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    dropped = before - len(out)

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    out.to_csv(dst, index=False)

    # ---- report + week-open sanity check
    print(f"Read {before:,} rows, wrote {len(out):,} to {dst} (dropped {dropped}: unparseable or daylight-saving gaps)")
    print(f"Range (UTC): {out['timestamp'].iloc[0]}  ->  {out['timestamp'].iloc[-1]}")
    step = out["timestamp"].diff().dropna().median()
    print(f"Typical candle spacing: {step}   (15 minutes expected)")
    t = out["timestamp"]
    week_open = t[t.diff() > pd.Timedelta(hours=24)]        # first candle after each weekend gap
    if len(week_open):
        good = ((week_open.dt.dayofweek == 6) & (week_open.dt.hour.isin([21, 22, 23]))).mean()
        days = {0: "Mon", 1: "Tue", 2: "Wed", 3: "Thu", 4: "Fri", 5: "Sat", 6: "Sun"}
        seen = Counter(f"{days[x.dayofweek]} {x.hour:02d}:00" for x in week_open)
        print("When each week's first candle opens (UTC):", dict(seen.most_common(4)))
        print("Expected: Sun 21:00 (summer) or Sun 22:00 (winter).")
        if good < 0.7:
            print("WARNING: most weeks do NOT open on Sunday 21:00-23:00 UTC, so the timezone mode is probably wrong "
                  "for your broker. Try --server-tz zone:Europe/Athens, fixed:+2, fixed:+3, or utc.")
        else:
            print("Week-open check looks right.")
    else:
        print("Could not find weekend gaps to check the timezone (file too short?).")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--server-tz", default="ny7")
    a = ap.parse_args()
    convert(a.src, a.dst, a.server_tz)
