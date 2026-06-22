"""
ETF轮动资产配置系统 - 邮件通知模块
===================================
将每日策略信号通过邮件发送到指定邮箱

使用QQ邮箱SMTP发送:
  1. 登录QQ邮箱 → 设置 → 账户 → 开启SMTP服务
  2. 生成授权码(不是QQ密码)
  3. 将授权码配置到环境变量或config.yaml

环境变量:
  QQ_EMAIL_SENDER    发件人QQ邮箱地址
  QQ_EMAIL_AUTH_CODE QQ邮箱SMTP授权码
  QQ_EMAIL_RECEIVER  收件人邮箱地址(默认同发件人)
"""

import smtplib
import os
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from datetime import datetime
from pathlib import Path
from typing import Optional

from config import SIGNAL_DIR, BACKTEST_DIR


# ============================================================
# 邮件内容生成
# ============================================================

def _load_signal(date_str: str = None) -> Optional[dict]:
    """加载信号文件"""
    if date_str is None:
        date_str = datetime.now().strftime("%Y%m%d")
    path = SIGNAL_DIR / f"signal_{date_str}.json"
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def _build_email_html(signal: dict, backtest_img_path: Path = None) -> str:
    """生成邮件HTML内容"""

    mode = signal.get("mode", "unknown")
    date = signal.get("date", "")
    time = signal.get("time", "")
    market_detail = signal.get("market_detail", "")
    version = signal.get("version", 1)
    style = signal.get("style")

    if mode == "risk_on":
        mode_label = "进攻模式 (Risk On)"
        mode_color = "#e74c3c"
        mode_emoji = "\U0001f534"
    else:
        mode_label = "避险模式 (Risk Off)"
        mode_color = "#27ae60"
        mode_emoji = "\U0001f7e2"

    # 持仓表格行
    holdings_rows = ""
    for h in signal.get("holdings", []):
        code = h.get("code", "")
        name = h.get("name", "")
        weight = h.get("weight", 0)
        weight_str = f"{weight:.0%}"
        r60 = h.get("r60")
        r20 = h.get("r20")
        score = h.get("score")
        reason = h.get("reason", "")

        r60_cell = f"<td>{r60:+.2f}%</td>" if r60 is not None else "<td>-</td>"
        r20_cell = f"<td>{r20:+.2f}%</td>" if r20 is not None else "<td>-</td>"
        score_cell = f"<td>{score:+.2f}</td>" if score is not None else "<td>-</td>"

        holdings_rows += f"""
        <tr>
          <td><strong>{code}</strong></td>
          <td>{name}</td>
          <td>{weight_str}</td>
          {r60_cell}{r20_cell}{score_cell}
          <td>{reason}</td>
        </tr>"""

    # 风格信息
    style_info = ""
    if style:
        style_map = {"growth": "成长风格", "value": "价值风格"}
        style_info = f"""
        <tr>
          <td>市场风格</td>
          <td>{style_map.get(style, style)}</td>
        </tr>"""

    # 回测图片
    backtest_img_section = ""
    if backtest_img_path and backtest_img_path.exists():
        backtest_img_section = f"""
    <hr style="border: 1px solid #eee; margin: 20px 0;">
    <h3>回测净值曲线</h3>
    <img src="cid:backtest_chart" style="max-width:100%; border-radius:8px; box-shadow:0 2px 8px rgba(0,0,0,0.1);">
    """

    html = f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, "Microsoft YaHei", sans-serif; background: #f5f5f5; margin: 0; padding: 20px; }}
    .container {{ max-width: 680px; margin: 0 auto; background: white; border-radius: 12px; overflow: hidden; box-shadow: 0 2px 12px rgba(0,0,0,0.08); }}
    .header {{ background: linear-gradient(135deg, #2c3e50, #3498db); color: white; padding: 24px 30px; }}
    .header h1 {{ margin: 0 0 8px 0; font-size: 22px; }}
    .header .subtitle {{ opacity: 0.85; font-size: 14px; }}
    .content {{ padding: 24px 30px; }}
    .mode-badge {{ display: inline-block; background: {mode_color}; color: white; padding: 6px 16px; border-radius: 20px; font-size: 16px; font-weight: bold; margin: 12px 0; }}
    table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 14px; }}
    th {{ background: #f8f9fa; text-align: left; padding: 10px 12px; border-bottom: 2px solid #dee2e6; }}
    td {{ padding: 10px 12px; border-bottom: 1px solid #eee; }}
    tr:hover {{ background: #f8f9fa; }}
    .info-table {{ margin-bottom: 20px; }}
    .info-table td {{ padding: 6px 12px; border: none; }}
    .info-table td:first-child {{ color: #666; width: 100px; }}
    .footer {{ background: #f8f9fa; padding: 16px 30px; font-size: 12px; color: #999; text-align: center; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>{mode_emoji} ETF轮动策略日报</h1>
      <div class="subtitle">{date} {time} | V{version}</div>
    </div>
    <div class="content">
      <div class="mode-badge">{mode_label}</div>

      <table class="info-table">
        <tr>
          <td>市场判断</td>
          <td>{market_detail}</td>
        </tr>{style_info}
      </table>

      <h3>今日持仓建议</h3>
      <table>
        <thead>
          <tr>
            <th>代码</th>
            <th>名称</th>
            <th>权重</th>
            <th>60日涨幅</th>
            <th>20日涨幅</th>
            <th>评分</th>
            <th>备注</th>
          </tr>
        </thead>
        <tbody>
          {holdings_rows}
        </tbody>
      </table>
      {backtest_img_section}
    </div>
    <div class="footer">
      ETF轮动资产配置系统 | 本报告仅供学习参考，不构成投资建议<br>
      生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    </div>
  </div>
</body>
</html>
"""
    return html


def _build_email_text(signal: dict) -> str:
    """生成纯文本邮件内容(备用)"""

    mode = signal.get("mode", "unknown")
    date = signal.get("date", "")
    time_str = signal.get("time", "")
    market_detail = signal.get("market_detail", "")
    version = signal.get("version", 1)

    mode_str = "进攻模式" if mode == "risk_on" else "避险模式"

    lines = [
        f"ETF轮动策略日报 - {date} {time_str}",
        f"策略版本: V{version}",
        f"市场判断: {market_detail}",
        f"当前模式: {mode_str}",
        "",
        "今日持仓建议:",
        "-" * 50,
    ]

    for h in signal.get("holdings", []):
        code = h.get("code", "")
        name = h.get("name", "")
        weight = f"{h.get('weight', 0):.0%}"
        r60 = h.get("r60")
        r20 = h.get("r20")
        reason = h.get("reason", "")

        info = f"  {weight} {code} {name}"
        if r60 is not None:
            info += f" [R60={r60:+.2f}%"
        if r20 is not None:
            info += f" R20={r20:+.2f}%]"
        if reason:
            info += f" ({reason})"
        lines.append(info)

    lines.extend([
        "",
        "-" * 50,
        "本报告仅供学习参考，不构成投资建议",
    ])

    return "\n".join(lines)


# ============================================================
# 邮件发送
# ============================================================

def send_email(
    signal: dict = None,
    sender: str = None,
    auth_code: str = None,
    receiver: str = None,
    include_backtest_chart: bool = True,
):
    """
    发送策略信号邮件

    参数:
      signal: 信号字典, None则自动加载当天信号
      sender: 发件人QQ邮箱, None则从环境变量QQ_EMAIL_SENDER读取
      auth_code: QQ邮箱授权码, None则从环境变量QQ_EMAIL_AUTH_CODE读取
      receiver: 收件人邮箱, None则从环境变量QQ_EMAIL_RECEIVER读取(默认同发件人)
      include_backtest_chart: 是否包含回测图表
    """
    # 1. 获取配置
    sender = sender or os.environ.get("QQ_EMAIL_SENDER", "")
    auth_code = auth_code or os.environ.get("QQ_EMAIL_AUTH_CODE", "")
    receiver = receiver or os.environ.get("QQ_EMAIL_RECEIVER", sender)

    if not sender or not auth_code:
        print("  [邮件] 缺少发件人邮箱或授权码，跳过发送")
        print("  [邮件] 请设置环境变量: QQ_EMAIL_SENDER, QQ_EMAIL_AUTH_CODE, QQ_EMAIL_RECEIVER")
        return False

    if not receiver:
        print("  [邮件] 缺少收件人邮箱，跳过发送")
        return False

    # 2. 加载信号
    if signal is None:
        signal = _load_signal()
    if signal is None:
        print("  [邮件] 无今日信号数据，跳过发送")
        return False

    # 3. 构建邮件
    date = signal.get("date", datetime.now().strftime("%Y-%m-%d"))
    mode = signal.get("mode", "unknown")
    mode_str = "进攻" if mode == "risk_on" else "避险"

    msg = MIMEMultipart("related")
    msg["Subject"] = f"ETF轮动日报 {date} - {mode_str}模式"
    msg["From"] = f"ETF轮动策略 <{sender}>"
    msg["To"] = receiver

    # HTML内容
    backtest_img_path = None
    if include_backtest_chart:
        # 查找最新的回测图
        for v in range(4, 0, -1):
            p = BACKTEST_DIR / f"backtest_v{v}.png"
            if p.exists():
                backtest_img_path = p
                break

    html_content = _build_email_html(signal, backtest_img_path)
    text_content = _build_email_text(signal)

    # 纯文本备用
    msg_alt = MIMEMultipart("alternative")
    msg_alt.attach(MIMEText(text_content, "plain", "utf-8"))
    msg_alt.attach(MIMEText(html_content, "html", "utf-8"))
    msg.attach(msg_alt)

    # 内嵌图片
    if backtest_img_path and backtest_img_path.exists():
        with open(backtest_img_path, "rb") as f:
            img = MIMEImage(f.read())
            img.add_header("Content-ID", "<backtest_chart>")
            img.add_header("Content-Disposition", "inline",
                           filename="backtest_chart.png")
            msg.attach(img)

    # 4. 发送
    try:
        print(f"  [邮件] 正在发送到 {receiver}...")
        with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=30) as smtp:
            smtp.login(sender, auth_code)
            smtp.sendmail(sender, [receiver], msg.as_string())
        print(f"  [邮件] 发送成功!")
        return True
    except smtplib.SMTPAuthenticationError:
        print("  [邮件] 认证失败: 请检查邮箱地址和授权码")
        print("  [邮件] QQ邮箱授权码获取: 设置 → 账户 → POP3/SMTP服务 → 生成授权码")
        return False
    except Exception as e:
        print(f"  [邮件] 发送失败: {e}")
        return False


# ============================================================
# 命令行入口
# ============================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="ETF轮动策略 - 邮件通知")
    parser.add_argument("--date", help="指定日期信号 (YYYYMMDD), 默认今天")
    parser.add_argument("--no-chart", action="store_true", help="不包含回测图表")
    parser.add_argument("--sender", help="发件人QQ邮箱")
    parser.add_argument("--auth-code", help="QQ邮箱授权码")
    parser.add_argument("--receiver", help="收件人邮箱")
    args = parser.parse_args()

    signal = _load_signal(args.date)
    if signal is None:
        print(f"未找到 {args.date or '今天'} 的信号文件")
        exit(1)

    ok = send_email(
        signal=signal,
        sender=args.sender,
        auth_code=args.auth_code,
        receiver=args.receiver,
        include_backtest_chart=not args.no_chart,
    )
    exit(0 if ok else 1)
