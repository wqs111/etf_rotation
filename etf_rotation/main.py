"""
ETF轮动资产配置系统
===================

机构风格的资产配置系统
- MA60择时 + ETF动量TOP3 + 等权持仓
- V1~V4 策略版本

用法:
  python3 main.py              # 运行V1策略
  python3 main.py -v 2          # 运行V2策略(趋势斜率)
  python3 main.py -v 3          # 运行V3策略(波动率调整)
  python3 main.py -v 4          # 运行V4策略(风格识别)
  python3 main.py --backtest    # 运行回测
  python3 main.py --schedule    # 每日17:00定时运行
  python3 main.py --download    # 仅下载数据
  python3 main.py --email       # 运行策略并发送邮件
"""

import argparse
from datetime import datetime


def main():
    parser = argparse.ArgumentParser(
        description="ETF轮动资产配置系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
策略版本:
  V1: MA60择时 + 动量评分(0.7*R60 + 0.3*R20) + TOP3等权
  V2: V1 + MA60趋势斜率过滤(避免假突破)
  V3: V2 + 波动率调整(动量/波动率, 简化夏普)
  V4: V3 + 风格识别(成长/价值加权)
        """
    )
    parser.add_argument("-v", "--version", type=int, default=1, choices=[1, 2, 3, 4],
                        help="策略版本 (默认1)")
    parser.add_argument("--backtest", action="store_true",
                        help="运行历史回测")
    parser.add_argument("--schedule", action="store_true",
                        help="启动每日定时任务(17:00)")
    parser.add_argument("--download", action="store_true",
                        help="仅下载数据")
    parser.add_argument("--time", default="17:00",
                        help="定时执行时间 (默认17:00)")
    parser.add_argument("-y", "--years", type=int, default=3,
                        help="回测年数 (默认3)")
    parser.add_argument("--email", action="store_true",
                        help="运行策略后发送邮件通知")
    parser.add_argument("--email-only", action="store_true",
                        help="仅发送已有信号的邮件(不重新运行策略)")

    args = parser.parse_args()

    if args.download:
        from downloader import Downloader
        from config import ETF_POOL, SAFE_HAVEN, TIMING
        all_etfs = {**ETF_POOL, **SAFE_HAVEN}
        dl = Downloader()
        dl.download_all(
            etf_pool=all_etfs,
            index_code=TIMING["index"],
            index_symbol=TIMING["index_symbol"],
            days=120
        )
        return

    if args.email_only:
        from email_notify import send_email
        send_email()
        return

    if args.schedule:
        from scheduler import schedule_run
        schedule_run(run_time=args.time, version=args.version)
        return

    if args.backtest:
        from backtest import Backtester
        bt = Backtester(version=args.version)
        bt.run(n_years=args.years)
        return

    # 默认: 运行策略
    from strategy import ETFRotationStrategy
    strategy = ETFRotationStrategy(version=args.version)
    signal = strategy.run()

    # 邮件通知
    if args.email and signal:
        from email_notify import send_email
        send_email(signal=signal)


if __name__ == "__main__":
    main()
