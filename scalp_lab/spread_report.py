"""Shows the real gold spread by UTC hour from results/spread_log.csv (written by the Asia+London mode).
Run:  python -m scalp_lab.spread_report      The backtest assumed a total cost of $0.20 per trade. Not financial advice."""
import sys
import pandas as pd

def main(path: str = "results/spread_log.csv") -> None:
    try:
        df = pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        print("No spread data yet. Run the Asia + London mode first."); return
    if df.empty:
        print("No spread data yet."); return
    df["h"] = df["hour"].astype(float).astype(int)
    g = df.groupby("h")["spread"].agg(["count", "median", lambda x: x.quantile(0.9), "max"])
    g.columns = ["samples", "median", "p90", "max"]
    print("Gold spread in $/oz by UTC hour (Lagos = UTC+1). Backtest assumed about $0.15 spread + $0.05 slippage.\n")
    print(g.round(3).to_string())
    a = df[df["h"] < 7]["spread"]
    if len(a):
        print(f"\nAsia hours 00-07 UTC: median {a.median():.3f}, 90% of the time under {a.quantile(0.9):.3f}")
        print("Rule of thumb: if the median is above about $0.30 the Asia test is in doubt.")

if __name__ == "__main__":
    main(*(sys.argv[1:2]))
