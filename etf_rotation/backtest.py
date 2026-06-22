"""
ETF轮动资产配置系统 - 回测模块
================================
用历史数据验证策略表现
"""

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from config import (
    ETF_POOL, SAFE_HAVEN, TIMING, MOMENTUM, PORTFOLIO,
    BACKTEST_DIR, BASE_DIR
)
from downloader import Downloader

BASE_DIR_PATH = Path(__file__).parent

# 指数新浪代码映射
INDEX_SYMBOLS = {
    "000300": "sh000300", "000905": "sh000905",
    "000852": "sh000852", "399006": "sz399006",
    "399967": "sz399967", "399971": "sz399971",
}


class Backtester:
    """ETF轮动策略回测引擎"""

    def __init__(self, version: int = 1):
        self.version = version
        self.dl = Downloader()

    def _get_index_data(self, code: str, days: int) -> Optional[pd.DataFrame]:
        """获取指数数据"""
        symbol = INDEX_SYMBOLS.get(code, f"sh{code}")
        return self.dl.download_index(code, symbol=symbol, days=days)

    def _check_market_at(self, close: pd.Series, ma_days: int, idx: int) -> bool:
        """
        在某个时间点判断市场环境
        返回: True=risk_on, False=risk_off
        """
        if idx < ma_days:
            return True  # 数据不足默认入场

        window = close.iloc[:idx + 1]
        current = window.iloc[-1]
        ma = window.rolling(ma_days).mean().iloc[-1]

        # V1: 仅价格 > 均线
        if self.version == 1:
            return current > ma

        # V2+: 价格 > 均线 且 均线向上
        elif self.version >= 2:
            ma_series = window.rolling(ma_days).mean()
            if len(ma_series) >= 11:
                slope_up = ma_series.iloc[-1] > ma_series.iloc[-11]
            else:
                slope_up = True
            return current > ma and slope_up

    def _calc_score(self, prices: pd.Series, idx: int) -> float:
        """在某个时间点计算动量评分"""
        lb_long = MOMENTUM["lookback_long"]
        lb_short = MOMENTUM["lookback_short"]
        w_long = MOMENTUM["weight_long"]
        w_short = MOMENTUM["weight_short"]

        if idx < lb_long:
            return -999

        r_long = (prices.iloc[idx] / prices.iloc[idx - lb_long] - 1) * 100
        r_short = (prices.iloc[idx] / prices.iloc[idx - lb_short] - 1) * 100 if idx >= lb_short else 0

        raw_score = w_long * r_long + w_short * r_short

        # V3+: 波动率调整
        if self.version >= 3:
            window_ret = prices.iloc[idx - 20:idx].pct_change().dropna()
            vol = window_ret.std() * np.sqrt(252) * 100 if len(window_ret) >= 10 else 999
            if vol > 0:
                raw_score = raw_score / vol

        return raw_score

    def run(self, n_years: int = 3) -> Optional[pd.DataFrame]:
        """
        运行回测
        n_years: 回测年数
        """
        print("=" * 50)
        print(f"  ETF轮动策略 V{self.version} 回测")
        print(f"  回测区间: 近{n_years}年")
        print("=" * 50)

        ma_days = TIMING["ma_days"]
        lb_long = MOMENTUM["lookback_long"]
        total_days = n_years * 365 + 60
        start_dt = datetime.now() - timedelta(days=total_days)

        # 1. 下载指数数据(择时) - 获取全部历史
        print("\n  [1/3] 下载择时指数...")
        idx_df = self._get_index_data(TIMING["index"], days=total_days)
        if idx_df is None or idx_df.empty:
            print("  [错误] 无法获取沪深300数据")
            return None
        # 确保index是datetime
        if not pd.api.types.is_datetime64_any_dtype(idx_df.index):
            idx_df.index = pd.to_datetime(idx_df.index)
        idx_df = idx_df[idx_df.index >= pd.Timestamp(start_dt)]

        # 如果缓存数据不足，重新下载完整数据
        if len(idx_df) < 200:
            print(f"  [注意] 缓存数据仅{len(idx_df)}天，重新下载完整数据...")
            # 清除旧缓存强制重新下载
            cache_file = self.dl._cache_path("idx", TIMING["index"])
            if cache_file.exists():
                cache_file.unlink()
            idx_df = self._get_index_data(TIMING["index"], days=total_days)
            if idx_df is not None and not pd.api.types.is_datetime64_any_dtype(idx_df.index):
                idx_df.index = pd.to_datetime(idx_df.index)
            if idx_df is not None:
                idx_df = idx_df[idx_df.index >= pd.Timestamp(start_dt)]

        if idx_df is None:
            print("  [错误] 无法获取沪深300数据")
            return None
        print(f"  沪深300: {len(idx_df)} 天")

        # 2. 下载ETF数据
        print("\n  [2/3] 下载ETF行情...")
        all_etfs = {**ETF_POOL, **SAFE_HAVEN}
        etf_data = {}
        for code, name in all_etfs.items():
            print(f"  {code} {name}...")
            df = self.dl.download_etf(code, days=total_days)
            if df is not None and not df.empty and len(df) >= lb_long:
                df = df[df.index >= pd.Timestamp(start_dt)]
                if len(df) >= lb_long:
                    etf_data[code] = df

        print(f"  有效ETF: {len(etf_data)} 只")

        if len(etf_data) < 3:
            print("  [错误] ETF数据不足")
            return None

        # 3. 构建统一价格矩阵
        print("\n  [3/3] 运行回测...")
        price_dict = {}
        for code, df in etf_data.items():
            if "close" in df.columns:
                price_dict[code] = df["close"]

        prices = pd.DataFrame(price_dict)
        prices = prices.resample("D").last().ffill()
        prices = prices.dropna(how="all")

        # 对齐指数
        idx_close = idx_df["close"].reindex(prices.index).ffill()

        # 4. 月度调仓回测
        top_n = PORTFOLIO["top_n"]
        rebal_freq = "ME"  # 月度调仓
        monthly_dates = prices.resample(rebal_freq).last().index

        strategy_rets = []
        bench_rets = []

        for i in range(1, len(monthly_dates)):
            # 月初: 计算信号
            month_end = monthly_dates[i]
            month_start = monthly_dates[i - 1]

            # 到上月末的可用数据
            available = prices.loc[:month_start]
            if len(available) < lb_long:
                continue

            # 市场择时
            idx_available = idx_close.loc[:month_start].dropna()
            risk_on = self._check_market_at(idx_available, ma_days, len(idx_available) - 1)

            if not risk_on:
                # 避险: 国债ETF收益 (用0近似)
                mask = (prices.index > month_start) & (prices.index <= month_end)
                daily_idx = prices.loc[mask].index
                for d in daily_idx:
                    strategy_rets.append({"date": d, "ret": 0.0})
                    if d in idx_close.index and pd.notna(idx_close.loc[d]):
                        prev_idx = idx_close.index.get_indexer([d], method="ffill")[0]
                        if prev_idx > 0:
                            bench_r = (idx_close.iloc[prev_idx] / idx_close.iloc[prev_idx - 1] - 1)
                        else:
                            bench_r = 0.0
                    else:
                        bench_r = 0.0
                    bench_rets.append({"date": d, "ret": bench_r})
                continue

            # 动量评分
            scores = {}
            for code in prices.columns:
                if code not in available.columns:
                    continue
                col_data = available[code].dropna()
                if len(col_data) < lb_long:
                    continue
                scores[code] = self._calc_score(col_data, len(col_data) - 1)

            # 选TOP N
            if not scores:
                continue
            sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
            top_codes = [c for c, _ in sorted_scores[:top_n]]

            # 计算本月策略收益
            mask = (prices.index > month_start) & (prices.index <= month_end)
            month_prices = prices.loc[mask, top_codes]
            if month_prices.empty:
                continue

            month_ret = month_prices.pct_change().mean(axis=1)
            for d, r in month_ret.items():
                strategy_rets.append({"date": d, "ret": r})
                # 基准收益
                if d in idx_close.index and pd.notna(idx_close.loc[d]):
                    prev_idx = idx_close.index.get_indexer([d], method="ffill")[0]
                    if prev_idx > 0:
                        bench_r = (idx_close.iloc[prev_idx] / idx_close.iloc[prev_idx - 1] - 1)
                    else:
                        bench_r = 0.0
                else:
                    bench_r = 0.0
                bench_rets.append({"date": d, "ret": bench_r})

        if not strategy_rets:
            print("  [错误] 无回测结果")
            return None

        # 5. 汇总
        strat_df = pd.DataFrame(strategy_rets).set_index("date").sort_index()
        strat_df["ret"] = pd.to_numeric(strat_df["ret"], errors="coerce").fillna(0)
        strat_df["cum_strategy"] = (1 + strat_df["ret"]).cumprod()

        bench_df = pd.DataFrame(bench_rets).set_index("date").sort_index()
        bench_df["ret"] = pd.to_numeric(bench_df["ret"], errors="coerce").fillna(0)
        strat_df["cum_bench"] = (1 + bench_df["ret"]).cumprod()

        # 6. 计算指标
        self._print_metrics(strat_df["ret"], bench_df["ret"])

        # 7. 画图
        self._plot(strat_df)

        return strat_df

    def _calc_metric(self, name: str, returns: pd.Series) -> str:
        """计算回测指标"""
        cum = (1 + returns).cumprod()
        total_ret = cum.iloc[-1] - 1
        years = max((returns.index[-1] - returns.index[0]).days / 365.25, 0.01)

        if name == "总收益率":
            return f"{total_ret:.2%}"
        elif name == "年化收益率":
            return f"{((1 + total_ret) ** (1 / years) - 1):.2%}"
        elif name == "年化波动率":
            return f"{returns.std() * np.sqrt(252):.2%}"
        elif name == "夏普比率":
            sharpe = (returns.mean() / returns.std()) * np.sqrt(252) if returns.std() > 0 else 0
            return f"{sharpe:.2f}"
        elif name == "最大回撤":
            dd = (cum / cum.cummax() - 1).min()
            return f"{dd:.2%}"
        return "-"

    def _print_metrics(self, strat_ret: pd.Series, bench_ret: pd.Series):
        """打印回测指标"""
        print(f"\n  {'指标':<14} {'策略':>14} {'沪深300基准':>14}")
        print("  " + "-" * 46)
        for name in ["总收益率", "年化收益率", "年化波动率", "夏普比率", "最大回撤"]:
            s = self._calc_metric(name, strat_ret.dropna())
            b = self._calc_metric(name, bench_ret.dropna())
            print(f"  {name:<14} {s:>14} {b:>14}")

    def _plot(self, df: pd.DataFrame):
        """绘制回测图"""
        plt.rcParams["font.sans-serif"] = ["SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

        fig, axes = plt.subplots(2, 1, figsize=(14, 10))
        version_str = f"V{self.version}"
        fig.suptitle(f"ETF轮动策略 {version_str} 回测", fontsize=14, fontweight="bold")

        # 累计净值
        ax1 = axes[0]
        ax1.plot(df.index, df["cum_bench"], label="CSI 300", color="gray", alpha=0.7)
        ax1.plot(df.index, df["cum_strategy"], label=f"Strategy {version_str}", color="#2196F3", linewidth=2)
        ax1.fill_between(df.index, df["cum_bench"], df["cum_strategy"],
                         where=df["cum_strategy"] >= df["cum_bench"], color="green", alpha=0.1)
        ax1.fill_between(df.index, df["cum_bench"], df["cum_strategy"],
                         where=df["cum_strategy"] < df["cum_bench"], color="red", alpha=0.1)
        ax1.set_title("Cumulative Net Value")
        ax1.set_ylabel("Net Value")
        ax1.legend()
        ax1.grid(True, alpha=0.3)

        # 回撤
        ax2 = axes[1]
        dd = df["cum_strategy"] / df["cum_strategy"].cummax() - 1
        ax2.fill_between(df.index, dd, 0, color="#F44336", alpha=0.5)
        ax2.set_title("Strategy Drawdown")
        ax2.set_ylabel("Drawdown")
        ax2.grid(True, alpha=0.3)
        ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f"{y:.0%}"))

        plt.tight_layout()
        path = BACKTEST_DIR / f"backtest_v{self.version}.png"
        plt.savefig(path, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"\n  图表已保存: {path}")


# 命令行入口
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="ETF轮动策略回测")
    parser.add_argument("-v", "--version", type=int, default=1, choices=[1, 2, 3, 4],
                        help="策略版本")
    parser.add_argument("-y", "--years", type=int, default=3, help="回测年数")
    args = parser.parse_args()

    bt = Backtester(version=args.version)
    bt.run(n_years=args.years)
