"""
ETF轮动资产配置系统 - 数据下载模块
===================================
数据源优先级:
  ETF: 腾讯财经(主) → 东方财富(备) — 东方财富API近期不稳定，腾讯更可靠
  指数: 新浪财经(akshare)
API频率控制: 每分钟不超过1次请求
"""

import json
import pandas as pd
import requests
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

warnings.filterwarnings("ignore")

# 项目根目录
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
ETF_DAILY_DIR = BASE_DIR / "etf_daily"

# 确保目录存在
DATA_DIR.mkdir(exist_ok=True)
ETF_DAILY_DIR.mkdir(exist_ok=True)

# API频率控制
API_INTERVAL = 1.2  # 秒


class Downloader:
    """ETF/指数数据下载器，带频率控制、缓存和重试
    
    ETF数据源优先级:
      1. 腾讯财经K线API (主) — 稳定、无需akshare依赖
      2. 东方财富 (备) — akshare接口，近期不稳定
    
    指数数据源:
      akshare stock_zh_index_daily (新浪源)
    """

    # 腾讯财经API常量
    TENCENT_KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    # ETF代码 → 市场前缀映射 (51/51开头=上海sh, 15/56/58开头=深圳sz)
    SH_PREFIXES = ("510", "511", "512", "513", "515", "516", "518", "588", "562")
    SZ_PREFIXES = ("159", "562")

    def __init__(self, api_interval: float = API_INTERVAL, retries: int = 3, backoff: int = 5):
        self.api_interval = api_interval
        self.retries = retries
        self.backoff = backoff
        self.last_call = 0

    def _wait(self):
        """控制API调用频率"""
        elapsed = time.time() - self.last_call
        if elapsed < self.api_interval:
            time.sleep(self.api_interval - elapsed)
        self.last_call = time.time()

    def _call_with_retry(self, func, **kwargs):
        """带重试的API调用"""
        for attempt in range(self.retries):
            try:
                self._wait()
                result = func(**kwargs)
                if result is not None and (not isinstance(result, pd.DataFrame) or not result.empty):
                    return result
            except Exception as e:
                if attempt < self.retries - 1:
                    print(f"    [重试 {attempt+1}/{self.retries}] {e}")
                    time.sleep(self.backoff * (attempt + 1))
                else:
                    raise
        return None

    def _cache_path(self, prefix: str, code: str) -> Path:
        """缓存文件路径"""
        date_str = datetime.now().strftime("%Y%m%d")
        return ETF_DAILY_DIR / f"{prefix}_{code}_{date_str}.csv"

    def _load_cache(self, prefix: str, code: str, max_age_hours: float = 6) -> Optional[pd.DataFrame]:
        """加载缓存"""
        path = self._cache_path(prefix, code)
        if path.exists():
            try:
                age_h = (datetime.now().timestamp() - path.stat().st_mtime) / 3600
                if age_h <= max_age_hours:
                    return pd.read_csv(path, index_col=0)
            except Exception:
                pass
        return None

    def _save_cache(self, prefix: str, code: str, df: pd.DataFrame):
        """保存缓存"""
        df.to_csv(self._cache_path(prefix, code))

    # --------------------------------------------------
    # ETF行情 - 腾讯财经(主) + 东方财富(备)
    # --------------------------------------------------
    def _etf_market_prefix(self, code: str) -> str:
        """根据ETF代码判断市场前缀 (sh/sz)"""
        for prefix in self.SH_PREFIXES:
            if code.startswith(prefix):
                return "sh"
        for prefix in self.SZ_PREFIXES:
            if code.startswith(prefix):
                return "sz"
        # 默认: 6开头=上海, 其他=深圳
        return "sh" if code.startswith("6") else "sz"

    def _download_etf_tencent(self, code: str, days: int = 120, adjust: str = "qfq") -> Optional[pd.DataFrame]:
        """从腾讯财经K线API下载ETF历史行情
        
        数据格式: [date, open, close, high, low, volume]
        复权: qfq=前复权, hfq=后复权, 空=不复权
        """
        market = self._etf_market_prefix(code)
        full_code = f"{market}{code}"
        
        # 腾讯API的复权参数
        fq_type = "qfq" if adjust == "qfq" else ("hfq" if adjust == "hfq" else "")
        var_name = f"kline_day{fq_type}_{code}" if fq_type else f"kline_day_{code}"

        for attempt in range(self.retries):
            try:
                self._wait()
                params = {
                    "param": f"{full_code},day,,,{days + 30},{fq_type}",
                    "_var": var_name,
                }
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Referer": "https://gu.qq.com/",
                }
                resp = requests.get(
                    self.TENCENT_KLINE_URL, params=params,
                    headers=headers, timeout=15
                )
                resp.raise_for_status()

                # 解析JSON (响应格式: var_name={...})
                text = resp.text
                json_str = text.split("=", 1)[1] if "=" in text else text
                data = json.loads(json_str)

                # 获取K线数据: qfqday / hfqday / day
                code_data = data.get("data", {}).get(full_code, {})
                kline_key = f"{fq_type}day" if fq_type else "day"
                klines = code_data.get(kline_key, [])

                if not klines:
                    # 有些ETF只有不复权数据，尝试 fallback
                    if fq_type:
                        klines = code_data.get("day", [])
                    if not klines:
                        if attempt < self.retries - 1:
                            print(f"    [腾讯重试 {attempt+1}/{self.retries}] {code}: 无数据")
                            time.sleep(self.backoff)
                            continue
                        print(f"  [腾讯空] {code}: 无K线数据")
                        return None

                # 转换为DataFrame
                # 字段顺序: [date, open, close, high, low, volume]
                df = pd.DataFrame(klines, columns=["date", "open", "close", "high", "low", "volume"])
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date").sort_index()

                for col in ["open", "close", "high", "low", "volume"]:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

                # 腾讯字段顺序是 open/close/high/low, 需要调整为 open/high/low/close
                df = df[["open", "high", "low", "close", "volume"]]

                # 过滤日期范围
                start_dt = datetime.now() - timedelta(days=days + 30)
                df = df[df.index >= start_dt]

                print(f"  [腾讯] {code} - {len(df)}天")
                return df

            except Exception as e:
                if attempt < self.retries - 1:
                    print(f"    [腾讯重试 {attempt+1}/{self.retries}] {e}")
                    time.sleep(self.backoff * (attempt + 1))
                else:
                    print(f"  [腾讯失败] {code}: {e}")
                    return None

    def _download_etf_akshare(self, code: str, days: int = 120, adjust: str = "qfq") -> Optional[pd.DataFrame]:
        """从akshare(东方财富)下载ETF历史行情 (备用源)"""
        self._wait()
        try:
            end_date = datetime.now().strftime("%Y%m%d")
            start_date = (datetime.now() - timedelta(days=days + 30)).strftime("%Y%m%d")

            import akshare as ak
            raw = self._call_with_retry(
                ak.fund_etf_hist_em,
                symbol=code, period="daily",
                start_date=start_date, end_date=end_date,
                adjust=adjust
            )
            if raw is None or raw.empty:
                print(f"  [东财空] {code}")
                return None

            # 标准化列名
            df = raw.copy()
            col_map = {}
            for c in df.columns:
                if "日" in str(c) or "date" in str(c).lower():
                    col_map[c] = "date"
                elif "开" in str(c):
                    col_map[c] = "open"
                elif "高" in str(c):
                    col_map[c] = "high"
                elif "低" in str(c):
                    col_map[c] = "low"
                elif "收" in str(c) or "close" in str(c).lower():
                    col_map[c] = "close"
                elif "量" in str(c) or "volume" in str(c).lower():
                    col_map[c] = "volume"
                elif "额" in str(c):
                    col_map[c] = "amount"
            df = df.rename(columns=col_map)

            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date").sort_index()

            for col in ["open", "high", "low", "close", "volume"]:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            # 确保列顺序统一
            df = df[["open", "high", "low", "close", "volume"]]

            print(f"  [东财] {code} - {len(df)}天")
            return df

        except Exception as e:
            print(f"  [东财失败] {code}: {e}")
            return None

    def download_etf(self, code: str, days: int = 120, adjust: str = "qfq") -> Optional[pd.DataFrame]:
        """
        下载ETF历史行情
        优先使用腾讯财经(稳定), 失败时回退到东方财富(akshare)
        返回: DataFrame with columns [open, high, low, close, volume], index=date
        """
        cached = self._load_cache("etf", code, max_age_hours=4)
        if cached is not None and len(cached) >= days - 5:
            print(f"  [缓存] {code}")
            return cached

        # 主源: 腾讯财经
        df = self._download_etf_tencent(code, days=days, adjust=adjust)
        if df is not None and not df.empty:
            self._save_cache("etf", code, df)
            return df

        # 备源: 东方财富(akshare)
        print(f"  [回退] {code} → 东方财富...")
        df = self._download_etf_akshare(code, days=days, adjust=adjust)
        if df is not None and not df.empty:
            self._save_cache("etf", code, df)
            return df

        print(f"  [全部失败] {code}")
        return None

    # --------------------------------------------------
    # 指数行情
    # --------------------------------------------------
    def download_index(self, code: str, symbol: str = None, days: int = 120) -> Optional[pd.DataFrame]:
        """
        下载指数历史行情 (新浪源)
        code: 6位数字如 "000300"
        symbol: 新浪代码如 "sh000300"，为None则自动拼接
        """
        cached = self._load_cache("idx", code, max_age_hours=4)
        if cached is not None:
            print(f"  [缓存] {code}")
            return cached

        if symbol is None:
            prefix = "sh" if code.startswith(("000", "510")) else "sz"
            symbol = f"{prefix}{code}"

        self._wait()
        try:
            import akshare as ak  # 延迟导入: 缓存可用时无需 akshare/联网
            raw = self._call_with_retry(ak.stock_zh_index_daily, symbol=symbol)
            if raw is None or raw.empty:
                print(f"  [空] {code}")
                return None

            df = raw.copy()
            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date").sort_index()

            for col in ["open", "high", "low", "close", "volume"]:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            # 过滤日期范围
            start_dt = datetime.now() - timedelta(days=days + 30)
            df = df[df.index >= start_dt]

            self._save_cache("idx", code, df)
            print(f"  [下载] {code} - {len(df)}天")
            return df

        except Exception as e:
            print(f"  [失败] {code}: {e}")
            return None

    # --------------------------------------------------
    # 批量下载
    # --------------------------------------------------
    def download_all(self, etf_pool: dict, index_code: str = "000300",
                     index_symbol: str = "sh000300", days: int = 120) -> dict:
        """
        批量下载ETF池 + 择时指数
        返回: {"etf": {code: df, ...}, "index": df}
        """
        print("=" * 50)
        print("  数据下载开始")
        print("=" * 50)

        # 1. 下载择时指数
        print(f"\n  [指数] 沪深300...")
        idx_df = self.download_index(index_code, symbol=index_symbol, days=days)

        # 2. 下载ETF
        etf_data = {}
        for code, name in etf_pool.items():
            print(f"  [ETF] {code} {name}...")
            df = self.download_etf(code, days=days)
            if df is not None and not df.empty:
                etf_data[code] = df

        print(f"\n  完成: {len(etf_data)}/{len(etf_pool)} 只ETF + 指数")
        return {"etf": etf_data, "index": idx_df}


# 命令行入口
if __name__ == "__main__":
    from config import ETF_POOL, SAFE_HAVEN, TIMING

    # 合并所有ETF
    all_etfs = {**ETF_POOL, **SAFE_HAVEN}
    dl = Downloader()
    result = dl.download_all(
        etf_pool=all_etfs,
        index_code=TIMING["index"],
        index_symbol=TIMING["index_symbol"],
        days=120
    )

    # 保存汇总
    summary = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "etf_count": len(result["etf"]),
        "has_index": result["index"] is not None
    }
    import json
    with open(DATA_DIR / "download_summary.json", "w") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"\n  汇总已保存: {DATA_DIR / 'download_summary.json'}")
