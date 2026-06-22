"""
ETF轮动资产配置系统 - 策略核心模块
====================================

V1 规则:
  市场过滤: 沪深300站上60日均线 → risk_on, 否则 → risk_off(国债ETF)
  动量评分: Score = 0.7 × R60 + 0.3 × R20
  排名:     按Score降序，选TOP3
  仓位:     等权 33%/33%/34%

V2 规则 (趋势斜率):
  MA60向上才进场: MA60(t) > MA60(t-10)

V3 规则 (波动率调整):
  Score = (0.7×R60 + 0.3×R20) / σ20

V4 规则 (风格识别):
  中证1000 > 沪深300 → 成长加权
  沪深300 > 中证1000 → 价值加权
"""

import pandas as pd
import numpy as np
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from config import (
    ETF_POOL, SAFE_HAVEN, TIMING, MOMENTUM, PORTFOLIO,
    SIGNAL_DIR, BASE_DIR
)
from downloader import Downloader

BASE_DIR_PATH = Path(__file__).parent


class ETFRotationStrategy:
    """ETF轮动资产配置策略"""

    def __init__(self, version: int = 1):
        """
        version: 1~4, 对应V1~V4策略版本
        """
        self.version = version
        self.dl = Downloader()
        self.etf_pool = ETF_POOL
        self.safe_haven = SAFE_HAVEN
        self.timing = TIMING
        self.momentum = MOMENTUM
        self.portfolio = PORTFOLIO

    # ============================================================
    # 市场择时
    # ============================================================

    def check_market(self, idx_df: Optional[pd.DataFrame] = None) -> dict:
        """
        判断市场环境
        返回: {"mode": "risk_on"/"risk_off", "detail": str}
        """
        ma_days = self.timing["ma_days"]

        # 获取指数数据
        if idx_df is None:
            idx_df = self.dl.download_index(
                self.timing["index"],
                symbol=self.timing["index_symbol"],
                days=ma_days + 30
            )

        if idx_df is None or len(idx_df) < ma_days + 1:
            return {"mode": "risk_off", "detail": "数据不足，默认避险"}

        close = idx_df["close"].dropna()
        if len(close) < ma_days + 1:
            return {"mode": "risk_off", "detail": "有效数据不足，默认避险"}

        current = close.iloc[-1]
        ma = close.rolling(ma_days).mean().iloc[-1]

        result = {"current": round(current, 2), "ma": round(ma, 2)}

        # V1: 仅判断价格 vs 均线
        if self.version == 1:
            if current > ma:
                result["mode"] = "risk_on"
                result["detail"] = f"沪深300={current:.0f} > MA{ma_days}={ma:.0f}，强势"
            else:
                result["mode"] = "risk_off"
                result["detail"] = f"沪深300={current:.0f} < MA{ma_days}={ma:.0f}，弱势"

        # V2+: 增加趋势斜率判断 MA60向上
        elif self.version >= 2:
            ma_series = close.rolling(ma_days).mean()
            ma_now = ma_series.iloc[-1]
            ma_prev = ma_series.iloc[-11] if len(ma_series) >= 11 else ma_now

            slope_up = ma_now > ma_prev

            if current > ma and slope_up:
                result["mode"] = "risk_on"
                result["detail"] = (
                    f"沪深300={current:.0f} > MA{ma_days}={ma:.0f}，"
                    f"且MA{ma_days}向上 → 强势"
                )
            elif current > ma and not slope_up:
                result["mode"] = "risk_off"
                result["detail"] = (
                    f"沪深300={current:.0f} > MA{ma_days}={ma:.0f}，"
                    f"但MA{ma_days}走平/下行 → 趋势不稳，避险"
                )
            else:
                result["mode"] = "risk_off"
                result["detail"] = (
                    f"沪深300={current:.0f} < MA{ma_days}={ma:.0f}，弱势"
                )

        return result

    # ============================================================
    # 动量评分
    # ============================================================

    def calc_momentum_scores(self, etf_data: dict) -> pd.DataFrame:
        """
        计算所有ETF的动量评分
        返回: DataFrame [code, name, price, r60, r20, score, vol20]
        """
        w_long = self.momentum["weight_long"]
        w_short = self.momentum["weight_short"]
        lb_long = self.momentum["lookback_long"]
        lb_short = self.momentum["lookback_short"]

        results = []
        for code, df in etf_data.items():
            if df is None or df.empty:
                continue

            close = df["close"].dropna() if "close" in df.columns else pd.Series(dtype=float)
            if len(close) < lb_long:
                continue

            try:
                price = close.iloc[-1]
                r_long = (close.iloc[-1] / close.iloc[-lb_long] - 1) * 100
                r_short = (close.iloc[-1] / close.iloc[-lb_short] - 1) * 100 if len(close) >= lb_short else 0

                # 基础动量分
                raw_score = w_long * r_long + w_short * r_short

                # 波动率(20日)
                ret = close.pct_change().dropna()
                vol20 = ret.tail(20).std() * np.sqrt(252) * 100 if len(ret) >= 10 else 999

                name = self.etf_pool.get(code, self.safe_haven.get(code, code))

                results.append({
                    "code": code,
                    "name": name,
                    "price": round(price, 4),
                    "r60": round(r_long, 2),
                    "r20": round(r_short, 2),
                    "vol20": round(vol20, 2),
                    "raw_score": round(raw_score, 2),
                })
            except Exception:
                continue

        if not results:
            return pd.DataFrame()

        df = pd.DataFrame(results)

        # 根据版本计算最终score
        if self.version <= 2:
            # V1/V2: 纯动量
            df["score"] = df["raw_score"]
        elif self.version >= 3:
            # V3: 动量/波动率 (简化夏普)
            df["score"] = df["raw_score"] / df["vol20"].replace(0, 999)
            df["score"] = df["score"].round(4)

        df = df.sort_values("score", ascending=False).reset_index(drop=True)
        return df

    # ============================================================
    # V4: 风格识别
    # ============================================================

    def _check_style(self) -> Optional[str]:
        """
        V4: 市场风格识别
        返回: "growth" / "value" / None
        """
        if self.version < 4:
            return None

        # 中证1000 vs 沪深300
        csi1000 = self.dl.download_index("000852", symbol="sh000852", days=30)
        csi300 = self.dl.download_index("000300", symbol="sh000300", days=30)

        if csi1000 is None or csi300 is None:
            return None

        r1000 = csi1000["close"].pct_change(20).iloc[-1]
        r300 = csi300["close"].pct_change(20).iloc[-1]

        if r1000 > r300:
            return "growth"  # 成长风格
        else:
            return "value"   # 价值风格

    def _apply_style_weight(self, scores: pd.DataFrame, style: str) -> pd.DataFrame:
        """
        V4: 根据风格调整权重
        """
        if style is None:
            return scores

        # 成长类ETF
        growth_codes = {"512480", "562500", "515880", "516120", "513180",
                        "159915", "588000"}
        # 价值类ETF
        value_codes = {"510880", "512800", "518880", "515220", "512400",
                        "510300"}

        if style == "growth":
            bonus = 5.0  # 成长风格，成长ETF加分
            for code in growth_codes:
                scores.loc[scores["code"] == code, "score"] += bonus
        elif style == "value":
            bonus = 5.0  # 价值风格，价值ETF加分
            for code in value_codes:
                scores.loc[scores["code"] == code, "score"] += bonus

        scores = scores.sort_values("score", ascending=False).reset_index(drop=True)
        return scores

    # ============================================================
    # 持仓构建
    # ============================================================

    def build_portfolio(self, scores: pd.DataFrame, market: dict) -> dict:
        """
        根据动量评分和市场环境，构建持仓
        返回: {"mode", "holdings": [...]}
        """
        top_n = self.portfolio["top_n"]
        mode = market["mode"]

        if mode == "risk_off":
            # 弱势: 100%国债ETF
            safe_code = list(self.safe_haven.keys())[0]
            safe_name = list(self.safe_haven.values())[0]
            return {
                "mode": "risk_off",
                "holdings": [{
                    "code": safe_code,
                    "name": safe_name,
                    "weight": 1.0,
                    "reason": market["detail"]
                }]
            }

        # 强势: 选TOP N
        if scores.empty:
            safe_code = list(self.safe_haven.keys())[0]
            safe_name = list(self.safe_haven.values())[0]
            return {
                "mode": "risk_off",
                "holdings": [{
                    "code": safe_code,
                    "name": safe_name,
                    "weight": 1.0,
                    "reason": "无有效ETF数据"
                }]
            }

        top = scores.head(top_n)
        base_weight = 1.0 / top_n

        holdings = []
        for _, row in top.iterrows():
            w = round(base_weight, 4) if len(holdings) < top_n - 1 else round(1.0 - base_weight * (top_n - 1), 4)
            holdings.append({
                "code": row["code"],
                "name": row["name"],
                "weight": w,
                "r60": row["r60"],
                "r20": row["r20"],
                "score": round(row["score"], 2),
            })

        return {"mode": "risk_on", "holdings": holdings}

    # ============================================================
    # 主入口: 每日运行
    # ============================================================

    def run(self) -> dict:
        """
        每日运行入口
        返回: 完整信号JSON
        """
        print("=" * 50)
        print(f"  ETF轮动资产配置系统 V{self.version}")
        print(f"  日期: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        print("=" * 50)

        # 1. 下载数据
        all_etfs = {**self.etf_pool, **self.safe_haven}
        data = self.dl.download_all(
            etf_pool=all_etfs,
            index_code=self.timing["index"],
            index_symbol=self.timing["index_symbol"],
            days=self.momentum["lookback_long"] + 30
        )

        # 2. 市场择时
        print("\n" + "-" * 50)
        print("  市场判断")
        print("-" * 50)
        market = self.check_market(data["index"])
        mode_str = "🔴 风险开启 (Risk On)" if market["mode"] == "risk_on" else "🟢 避险模式 (Risk Off)"
        print(f"  {mode_str}")
        print(f"  {market['detail']}")

        # 3. 动量评分
        print("\n" + "-" * 50)
        print("  动量评分")
        print("-" * 50)
        scores = self.calc_momentum_scores(data["etf"])

        if not scores.empty:
            # V4: 风格识别
            style = None
            if self.version >= 4:
                style = self._check_style()
                style_str = {"growth": "成长风格", "value": "价值风格"}.get(style, "未知")
                print(f"  市场风格: {style_str}")
                scores = self._apply_style_weight(scores, style)

            # 打印排名
            print(f"\n  {'排名':>4} {'代码':<8} {'名称':<14} {'R60':>8} {'R20':>8} {'波动率':>8} {'评分':>8}")
            print("  " + "-" * 62)
            for i, (_, row) in enumerate(scores.iterrows()):
                marker = " ★" if i < self.portfolio["top_n"] else ""
                print(f"  {i+1:>4} {row['code']:<8} {row['name']:<14} "
                      f"{row['r60']:>+7.2f}% {row['r20']:>+7.2f}% "
                      f"{row['vol20']:>7.2f}% {row['score']:>+8.2f}{marker}")

        # 4. 构建持仓
        portfolio = self.build_portfolio(scores, market)

        # 5. 输出结果
        print("\n" + "=" * 50)
        print("  今日持仓建议")
        print("=" * 50)

        if portfolio["mode"] == "risk_off":
            h = portfolio["holdings"][0]
            print(f"\n  🟢 避险模式")
            print(f"  100% {h['name']} ({h['code']})")
            print(f"  原因: {h['reason']}")
        else:
            print(f"\n  🔴 进攻模式")
            for h in portfolio["holdings"]:
                print(f"  {h['weight']:.0%} {h['name']} ({h['code']}) "
                      f"[R60={h['r60']:+.1f}%, R20={h['r20']:+.1f}%]")

        # 6. 保存信号
        signal = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "time": datetime.now().strftime("%H:%M"),
            "version": self.version,
            "mode": portfolio["mode"],
            "market_detail": market.get("detail", ""),
            "style": style if self.version >= 4 else None,
            "holdings": portfolio["holdings"],
        }

        signal_path = SIGNAL_DIR / f"signal_{datetime.now().strftime('%Y%m%d')}.json"
        with open(signal_path, "w", encoding="utf-8") as f:
            json.dump(signal, f, ensure_ascii=False, indent=2)
        print(f"\n  信号已保存: {signal_path}")

        return signal


# 命令行入口
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="ETF轮动资产配置系统")
    parser.add_argument("-v", "--version", type=int, default=1, choices=[1, 2, 3, 4],
                        help="策略版本 (1-4)")
    args = parser.parse_args()

    strategy = ETFRotationStrategy(version=args.version)
    strategy.run()
