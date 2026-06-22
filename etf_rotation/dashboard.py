"""
ETF轮动资产配置系统 - 净值曲线记录与可视化
============================================
"""

import pandas as pd
import numpy as np
import json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from datetime import datetime
from pathlib import Path

from config import SIGNAL_DIR, BACKTEST_DIR


class Dashboard:
    """净值曲线与持仓展示"""

    def __init__(self):
        self.signal_dir = SIGNAL_DIR
        self.backtest_dir = BACKTEST_DIR

    def load_signals(self) -> pd.DataFrame:
        """加载所有历史信号"""
        records = []
        for f in sorted(self.signal_dir.glob("signal_*.json")):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                records.append({
                    "date": data["date"],
                    "mode": data["mode"],
                    "version": data.get("version", 1),
                    "holdings": data["holdings"],
                })
            except Exception:
                continue
        if not records:
            return pd.DataFrame()
        return pd.DataFrame(records)

    def print_holdings_history(self, n: int = 10):
        """打印最近N次持仓变化"""
        df = self.load_signals()
        if df.empty:
            print("  无历史信号")
            return

        df = df.tail(n)
        print(f"\n  最近{len(df)}次持仓变化:")
        print("  " + "=" * 60)
        for _, row in df.iterrows():
            mode_str = "进攻" if row["mode"] == "risk_on" else "避险"
            holdings_str = " | ".join(
                f"{h['name']}({h['weight']:.0%})" for h in row["holdings"]
            )
            print(f"  {row['date']} [{mode_str}] {holdings_str}")

    def plot_cumulative(self, backtest_df: pd.DataFrame, version: int = 1):
        """绘制累计净值曲线"""
        if backtest_df is None or backtest_df.empty:
            print("  无数据")
            return

        plt.rcParams["font.sans-serif"] = ["SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        fig, axes = plt.subplots(2, 1, figsize=(14, 10))
        fig.suptitle(f"ETF轮动策略 V{version} 净值曲线", fontsize=14, fontweight="bold")

        # 净值
        ax1 = axes[0]
        if "cum_bench" in backtest_df.columns:
            ax1.plot(backtest_df.index, backtest_df["cum_bench"],
                     label="CSI 300", color="gray", alpha=0.7)
        ax1.plot(backtest_df.index, backtest_df["cum_strategy"],
                 label="Strategy", color="#2196F3", linewidth=2)
        ax1.set_title("Cumulative Net Value")
        ax1.set_ylabel("Net Value")
        ax1.legend()
        ax1.grid(True, alpha=0.3)

        # 回撤
        ax2 = axes[1]
        dd = backtest_df["cum_strategy"] / backtest_df["cum_strategy"].cummax() - 1
        ax2.fill_between(backtest_df.index, dd, 0, color="#F44336", alpha=0.5)
        ax2.set_title("Strategy Drawdown")
        ax2.set_ylabel("Drawdown")
        ax2.grid(True, alpha=0.3)
        ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f"{y:.0%}"))

        plt.tight_layout()
        path = self.backtest_dir / f"dashboard_v{version}.png"
        plt.savefig(path, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"  图表已保存: {path}")


if __name__ == "__main__":
    dash = Dashboard()
    dash.print_holdings_history()
