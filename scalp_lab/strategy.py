"""Signals use ONLY the closed candle i. The backtester enters at the open of candle i+1."""
from __future__ import annotations
import numpy as np
import pandas as pd


def candle_signals(df: pd.DataFrame, trend_n: int = 0, session: list | None = None,
                   min_body: float = 0.0) -> np.ndarray:
    """+1 after a green candle, -1 after a red one, 0 otherwise.
    trend_n>0: only trade WITH the trend (close vs SMA(trend_n) of closed bars).
    session=[start_hour,end_hour) in UTC: only signal on candles that close inside it."""
    o, c = df["open"].to_numpy(), df["close"].to_numpy()
    sig = np.zeros(len(df), dtype=np.int8)
    body = c - o
    sig[body > min_body] = 1
    sig[body < -min_body] = -1
    if trend_n > 0:
        sma = pd.Series(c).rolling(trend_n).mean().to_numpy()
        ok_up = c > sma
        ok_dn = c < sma
        sig = np.where((sig == 1) & ok_up, 1, np.where((sig == -1) & ok_dn, -1, 0)).astype(np.int8)
    if session:
        h = df["timestamp"].dt.hour.to_numpy()
        inside = (h >= session[0]) & (h < session[1])
        sig = np.where(inside, sig, 0).astype(np.int8)
    return sig


def _rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    d = pd.Series(c).diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(50).to_numpy()


def _atr(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean().to_numpy()


def pullback_signals(df: pd.DataFrame, fast: int = 50, slow: int = 200, rsi_buy: float = 40,
                     rsi_sell: float = 60, session: list | None = None) -> np.ndarray:
    """Idea 1: buy a dip inside an up-trend (SMA fast > SMA slow, price > slow, RSI low); mirror for sells."""
    c = df["close"].to_numpy(); s = pd.Series(c)
    f, sl = s.rolling(fast).mean().to_numpy(), s.rolling(slow).mean().to_numpy()
    r = _rsi(c)
    sig = np.zeros(len(c), dtype=np.int8)
    sig[(f > sl) & (c > sl) & (r < rsi_buy)] = 1
    sig[(f < sl) & (c < sl) & (r > rsi_sell)] = -1
    if session:
        h = df["timestamp"].dt.hour.to_numpy()
        sig = np.where((h >= session[0]) & (h < session[1]), sig, 0).astype(np.int8)
    return sig


def spike_signals(df: pd.DataFrame, mult: float = 2.0, mode: str = "fade", session: list | None = None) -> np.ndarray:
    """Idea 2: a candle whose range is > mult x ATR (of the PREVIOUS bars) is a spike.
    mode=fade: trade against it; mode=follow: trade with it."""
    atr = pd.Series(_atr(df)).shift(1).to_numpy()
    rng = (df["high"] - df["low"]).to_numpy(); body = (df["close"] - df["open"]).to_numpy()
    spike = rng > mult * atr
    sign = np.sign(body) * (-1 if mode == "fade" else 1)
    sig = np.where(spike, sign, 0).astype(np.int8)
    if session:
        h = df["timestamp"].dt.hour.to_numpy()
        sig = np.where((h >= session[0]) & (h < session[1]), sig, 0).astype(np.int8)
    return sig


def make_signals(df: pd.DataFrame, v: dict) -> np.ndarray:
    kind = v.get("kind", "candle")
    kw = {k: x for k, x in v.items() if k != "kind"}
    return {"candle": candle_signals, "pullback": pullback_signals, "spike": spike_signals}[kind](df, **kw)
