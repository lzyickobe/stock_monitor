# 📊 Stock Monitor — A股/港股价格监控工具

一个轻量级的本地股票价格监控工具，支持 **A股** 和 **港股** 实时行情监控，当股价触及预设的高/低价位时，通过系统通知及时提醒你。

![Python](https://img.shields.io/badge/Python-3.9+-blue?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0+-green?logo=flask&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-macOS%20|%20Windows%20|%20Linux-lightgrey)

## ✨ 功能特性

- **A股 + 港股**：支持沪市、深市、港股实时行情，数据来自东方财富
- **多级价格提醒**：每只股票可设置多个高价位和低价位，分别触发告警
- **跨平台通知**：自动适配 macOS / Windows / Linux 系统通知
- **浏览器通知**：通过 SSE 实时推送 + Web Notification API，浏览器也能收到告警
- **声音开关**：可选择开启或关闭通知声音
- **Web UI 管理**：现代化的浏览器界面，添加/编辑/删除监控股票，实时显示价格
- **后台运行**：启动后自动在后台持续监控，可随时暂停/恢复
- **通知冷却**：同一告警在冷却期内不会重复推送，避免骚扰
- **配置持久化**：所有设置保存在本地 JSON 文件中，重启后自动恢复

## 📸 界面预览

启动后打开浏览器访问 `http://127.0.0.1:5868`：

- 顶部：监控状态指示、暂停/刷新/测试通知按钮
- 添加监控：输入股票代码 → 查询 → 设置高低价位 → 确认添加
- 监控列表：实时价格、涨跌幅、告警价位一览，支持启用/禁用、编辑、删除
- 设置：检测间隔、通知冷却时间、声音开关、浏览器通知授权

## 🚀 快速开始

### 环境要求

- Python 3.9+
- pip

### 安装

```bash
git clone https://github.com/your-username/stock_monitor.git
cd stock_monitor
pip install -r requirements.txt
```

### 运行

```bash
python app.py
```

启动后访问 **http://127.0.0.1:5868** 即可使用。

## 📖 使用说明

### 股票代码格式

| 市场 | 格式 | 示例 |
|------|------|------|
| 沪市 A 股 | `sh` + 6位代码，或直接输入6开头的6位数字 | `sh600519`、`600519` |
| 深市 A 股 | `sz` + 6位代码，或直接输入0/3开头的6位数字 | `sz000001`、`000001` |
| 港股 | `hk` + 5位代码，或直接输入5位数字 | `hk00700`、`00700` |

### 添加监控

1. 在「添加监控」中输入股票代码，点击 **查询**
2. 确认股票名称和当前价格
3. 分别添加高价提醒和低价提醒（支持多个价位）
4. 点击 **确认添加**

### 告警规则

- **高价告警**：当前价 ≥ 设定价位时触发（多个价位只报最高触发项）
- **低价告警**：当前价 ≤ 设定价位时触发（多个价位只报最低触发项）
- 同一告警触发后进入冷却期（默认 5 分钟），冷却期内不重复通知

### 通知方式

| 平台 | 系统通知 | 声音 |
|------|---------|------|
| macOS | osascript (原生通知中心) | Glass 提示音 |
| Windows | PowerShell BalloonTip (自动转 Toast) | SystemSounds |
| Linux | notify-send | paplay |

此外，所有平台均支持 **浏览器通知**（需在设置中授权）和 **浏览器内提示音**（Web Audio API）。

## ⚙️ 配置说明

配置自动保存在项目目录下的 `config.json` 中：

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `interval` | 15 | 价格检测间隔（秒），最低 5 秒 |
| `notification_cooldown` | 300 | 通知冷却时间（秒），最低 60 秒 |
| `notification_sound` | true | 是否播放通知声音 |

## 🛠️ 技术栈

- **后端**：Python + Flask
- **行情数据**：东方财富实时行情 API（免费，无需 API Key）
- **系统通知**：原生系统调用（osascript / PowerShell / notify-send）
- **实时推送**：Server-Sent Events (SSE)
- **前端**：原生 HTML + CSS + JavaScript（无框架依赖）

## 📄 License

MIT
