# ETF轮动资产配置系统

基于动量择时的ETF轮动策略，支持4个策略版本，可每日自动运行并通过QQ邮箱推送持仓建议。

## 策略原理

### 核心逻辑

```
市场择时 → 动量评分 → TOP3选股 → 等权持仓
```

1. **择时过滤**：沪深300站上MA60 → 进攻模式（Risk On），否则 → 避险模式（100%国债ETF）
2. **动量评分**：计算每只ETF的相对动量，选最强TOP3
3. **等权持仓**：33% / 33% / 34% 分配

### 策略版本

| 版本 | 名称 | 择时 | 评分公式 | 特点 |
|------|------|------|----------|------|
| V1 | 基础版 | 价格 > MA60 | 0.7 × R60 + 0.3 × R20 | 简单稳健 |
| V2 | 趋势版 | 价格 > MA60 且 MA60向上 | 同V1 | 避免均线假突破 |
| V3 | 波动率版 | 同V2 | (0.7×R60 + 0.3×R20) / σ20 | 风险调整，类似夏普 |
| V4 | 风格版 | 同V2 | 同V3 + 风格加分 | 中证1000>沪深300→成长加分，反之→价值加分 |

### ETF池

| 类别 | 代码 | 名称 |
|------|------|------|
| 宽基 | 510300, 510500, 512100, 159915, 588000 | 沪深300, 中证500, 中证1000, 创业板, 科创50 |
| 红利价值 | 510880, 512800 | 红利, 银行 |
| 周期资源 | 512400, 518880, 515220 | 有色, 黄金, 煤炭 |
| 成长科技 | 512480, 562500, 515880, 516120 | 半导体, 机器人, 通信, 创新药 |
| 海外 | 513180 | 恒生科技 |
| 避险 | 511010 | 国债ETF（弱势时100%持有） |

## 快速开始

### 安装

```bash
git clone https://github.com/你的用户名/funds.git
cd funds/etf_rotation
pip install -r requirements.txt
```

### 运行策略

```bash
# 运行V1策略（默认）
python main.py

# 运行其他版本
python main.py -v 2
python main.py -v 3
python main.py -v 4

# 运行并发送邮件通知
python main.py --email

# 仅发送已有信号的邮件（不重新运行策略）
python main.py --email-only
```

### 回测

```bash
# 1年回测
python main.py --backtest -y 1

# 3年回测
python main.py --backtest -y 3
```

### 仅下载数据

```bash
python main.py --download
```

### 定时运行（本地）

```bash
# 每日17:00自动运行V1
python main.py --schedule

# 每日14:30运行V3
python main.py --schedule --time 14:30 -v 3
```

## 邮件通知配置

### 获取QQ邮箱SMTP授权码

1. 登录 [QQ邮箱](https://mail.qq.com)
2. **设置** → **账户** → 找到 **POP3/SMTP服务**
3. 点击开启，按提示用手机发送短信验证
4. 获得16位授权码（**不是QQ密码**）

### 本地运行时配置

通过环境变量设置，不要把授权码写在配置文件中：

```bash
# Linux/Mac
export QQ_EMAIL_SENDER="你的QQ号@qq.com"
export QQ_EMAIL_AUTH_CODE="16位授权码"
export QQ_EMAIL_RECEIVER="收件人邮箱@qq.com"

python main.py --email
```

```powershell
# Windows PowerShell
$env:QQ_EMAIL_SENDER="你的QQ号@qq.com"
$env:QQ_EMAIL_AUTH_CODE="16位授权码"
$env:QQ_EMAIL_RECEIVER="收件人邮箱@qq.com"

python main.py --email
```

## GitHub Actions 自动运行

项目已配置 GitHub Actions，每个工作日北京时间 **14:30** 自动运行策略并发送邮件。

### 配置步骤

1. 将项目推送到 GitHub 仓库

2. 进入仓库 **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

   添加3个密钥：

   | Secret名称 | 值 | 说明 |
   |------------|----|------|
   | `QQ_EMAIL_SENDER` | `你的QQ号@qq.com` | 发件人邮箱 |
   | `QQ_EMAIL_AUTH_CODE` | `16位授权码` | SMTP授权码（非QQ密码） |
   | `QQ_EMAIL_RECEIVER` | `收件人邮箱` | 接收日报的邮箱（可与发件人相同） |

3. 手动触发测试：**Actions** → **ETF轮动策略** → **Run workflow**

4. 确认邮件送达后，系统将每个工作日14:30自动运行

### 修改运行时间

编辑 `.github/workflows/etf_daily.yml` 中的 cron 表达式：

```yaml
schedule:
  # cron时区为UTC，北京时间 = UTC + 8
  # 北京时间14:30 = UTC 06:30
  - cron: '30 6 * * 1-5'
```

常用时间对照：

| 北京时间 | UTC cron | 说明 |
|----------|----------|------|
| 14:30 | `30 6 * * 1-5` | 当前配置 |
| 15:00 | `0 7 * * 1-5` | 收盘后 |
| 17:00 | `0 9 * * 1-5` | 原配置 |
| 20:00 | `0 12 * * 1-5` | 晚间复盘 |

### 修改策略版本

手动触发时可选择版本（1-4）。如需更改默认版本，修改 workflow 中：

```yaml
run: |
  VERSION="${{ github.event.inputs.version || '1' }}"  # 改 '1' 为其他版本
  python3 main.py -v ${VERSION} --email
```

## 项目结构

```
etf_rotation/
├── main.py           # 主入口（命令行参数解析）
├── config.py         # 配置加载（从config.yaml读取）
├── config.yaml       # 策略参数配置
├── downloader.py     # 数据下载（腾讯财经主 + 东方财富备）
├── strategy.py       # 策略核心（择时、动量、持仓）
├── backtest.py       # 回测模块
├── email_notify.py   # 邮件通知（QQ邮箱SMTP）
├── dashboard.py      # 仪表盘
├── scheduler.py      # 本地定时任务
├── requirements.txt  # Python依赖
├── signals/          # 每日信号JSON输出
├── backtest/         # 回测图表输出
├── etf_daily/        # ETF数据缓存（自动生成）
└── data/             # 其他数据缓存（自动生成）
```

## 数据源

| 数据类型 | 主源 | 备源 |
|----------|------|------|
| ETF行情 | 腾讯财经K线API | 东方财富（akshare） |
| 指数行情 | 新浪财经（akshare） | — |

腾讯财经API稳定可靠，东方财富近期不稳定已降为备用。两个数据源均带缓存机制（4小时有效期），避免重复请求。

## 自定义配置

编辑 `config.yaml` 可调整：

```yaml
# ETF池 - 添加/删除ETF
etf_pool:
  "510300": "沪深300ETF"
  # ...

# 择时参数
timing:
  ma_days: 60          # 均线天数（可改为20/120等）

# 动量参数
momentum:
  lookback_long: 60    # 长期回看天数
  lookback_short: 20   # 短期回看天数
  weight_long: 0.7     # 长期权重
  weight_short: 0.3    # 短期权重

# 持仓参数
portfolio:
  top_n: 3             # 持有TOP N（可改为2/5等）
```

## 免责声明

本系统仅供学习研究使用，不构成任何投资建议。投资有风险，入市需谨慎。
