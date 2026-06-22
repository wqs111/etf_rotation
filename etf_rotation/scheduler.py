"""
ETF轮动资产配置系统 - 每日自动执行入口
========================================
17:00 收盘后自动运行:
  下载数据 → 判断市场 → 计算动量 → 选出TOP3 → 输出持仓 → 记录净值 → 发送邮件
"""

import os
import time
import json
from datetime import datetime
from pathlib import Path

from config import SIGNAL_DIR
from strategy import ETFRotationStrategy


def schedule_run(run_time: str = "17:00", version: int = 1,
                 send_email_after_run: bool = True):
    """
    每日定时执行
    run_time: 执行时间, 默认17:00(收盘后)
    send_email_after_run: 执行后是否发送邮件通知
    """
    print(f"ETF轮动系统已启动, 每日 {run_time} 执行 (V{version})")
    if send_email_after_run and os.environ.get("QQ_EMAIL_SENDER"):
        print("邮件通知: 已开启")
    else:
        print("邮件通知: 未配置 (设置QQ_EMAIL_SENDER等环境变量以开启)")
    print("按 Ctrl+C 终止\n")

    executed_today = False

    while True:
        try:
            now = datetime.now()
            target = now.replace(
                hour=int(run_time[:2]),
                minute=int(run_time[3:]),
                second=0
            )

            if now >= target and not executed_today:
                print(f"\n{'=' * 50}")
                print(f"  定时触发: {now.strftime('%Y-%m-%d %H:%M:%S')}")
                print(f"{'=' * 50}")

                try:
                    strategy = ETFRotationStrategy(version=version)
                    signal = strategy.run()

                    # 打印摘要
                    if signal:
                        print(f"\n  执行完成!")
                        mode = signal.get("mode", "unknown")
                        print(f"  模式: {'进攻' if mode == 'risk_on' else '避险'}")
                        for h in signal.get("holdings", []):
                            print(f"    {h['weight']:.0%} {h['name']}")

                    # 邮件通知
                    if send_email_after_run and signal:
                        try:
                            from email_notify import send_email
                            send_email(signal=signal)
                        except Exception as e:
                            print(f"  [邮件] 发送失败: {e}")

                except Exception as e:
                    print(f"  [错误] 执行失败: {e}")

                executed_today = True

            # 午夜重置
            if now.hour == 0 and now.minute == 0:
                executed_today = False

            time.sleep(30)

        except KeyboardInterrupt:
            print("\n系统已停止")
            break


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="ETF轮动系统 - 定时任务")
    parser.add_argument("-v", "--version", type=int, default=1, choices=[1, 2, 3, 4])
    parser.add_argument("--time", default="17:00", help="执行时间 (默认17:00)")
    args = parser.parse_args()

    schedule_run(run_time=args.time, version=args.version)
