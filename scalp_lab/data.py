"""Load UTC OHLC CSV (timestamp,open,high,low,close[,volume])."""
from __future__ import annotations
import pandas as pd


def load_ohlc(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    for c in ("timestamp", "open", "high", "low", "close"):
        if c not in df.columns:
            raise SystemExit(f"Missing column '{c}'. Found: {list(df.columns)}")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    df = df.dropna(subset=["timestamp", "open", "high", "low", "close"])
    df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    return df
