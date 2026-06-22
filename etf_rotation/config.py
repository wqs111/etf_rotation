"""
ETF轮动资产配置系统 - 配置模块
================================
从config.yaml加载配置，提供默认值
"""

import yaml
from pathlib import Path

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "config.yaml"


def load_config() -> dict:
    """加载YAML配置"""
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


# 加载配置
_cfg = load_config()

# ETF池
ETF_POOL = _cfg.get("etf_pool", {
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "512100": "中证1000ETF",
    "159915": "创业板ETF",
    "588000": "科创50ETF",
    "510880": "红利ETF",
    "512800": "银行ETF",
    "512400": "有色ETF",
    "518880": "黄金ETF",
    "515220": "煤炭ETF",
    "512480": "半导体ETF",
    "562500": "机器人ETF",
    "515880": "通信ETF",
    "516120": "创新药ETF",
    "513180": "恒生科技ETF",
})

# 避险资产
SAFE_HAVEN = _cfg.get("safe_haven", {"511010": "国债ETF"})

# 择时参数
TIMING = _cfg.get("timing", {
    "index": "000300",
    "ma_days": 60,
    "index_symbol": "sh000300",
})

# 动量参数
MOMENTUM = _cfg.get("momentum", {
    "lookback_long": 60,
    "lookback_short": 20,
    "weight_long": 0.7,
    "weight_short": 0.3,
})

# 持仓参数
PORTFOLIO = _cfg.get("portfolio", {
    "top_n": 3,
    "equal_weight": True,
})

# API参数
API = _cfg.get("api", {
    "interval": 1.2,
    "retries": 3,
    "backoff": 5,
})

# 路径
PATHS = _cfg.get("paths", {})
DATA_DIR = BASE_DIR / PATHS.get("data_dir", "data")
ETF_DAILY_DIR = BASE_DIR / PATHS.get("etf_daily_dir", "etf_daily")
SIGNAL_DIR = BASE_DIR / PATHS.get("signal_dir", "signals")
BACKTEST_DIR = BASE_DIR / PATHS.get("backtest_dir", "backtest")

# 确保目录存在
for d in [DATA_DIR, ETF_DAILY_DIR, SIGNAL_DIR, BACKTEST_DIR]:
    d.mkdir(exist_ok=True)
