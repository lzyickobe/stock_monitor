#!/usr/bin/env python3
"""
股票监控工具 - 支持A股和港股
自动检测股价，支持 macOS / Windows 系统通知 + 浏览器通知
"""
import json
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from queue import Queue, Empty

import requests
from flask import Flask, Response, render_template, jsonify, request as flask_request

# ============================================================
# 平台检测
# ============================================================
PLATFORM = platform.system()  # "Darwin" / "Windows" / "Linux"

# ============================================================
# 配置
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
DEFAULT_CONFIG = {
    "stocks": [],
    "interval": 15,
    "notification_cooldown": 300,
    "notification_sound": True,
}

app = Flask(__name__)

# ============================================================
# 全局状态
# ============================================================
config: dict = {}
config_lock = threading.Lock()
monitor_running = False
monitor_thread = None
last_prices: dict = {}                # stock_id -> {price, name, change_pct, time}
notification_history: dict = {}       # (stock_id, alert_type, alert_value) -> datetime
alert_queues: list[Queue] = []        # SSE 客户端队列（浏览器通知推送）


# ============================================================
# 配置读写
# ============================================================
def load_config():
    global config
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
    else:
        config = {**DEFAULT_CONFIG, "stocks": []}
        save_config()


def save_config():
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


# ============================================================
# 股票代码解析
# ============================================================
def parse_stock_code(code: str):
    """
    解析股票代码，返回 (market_id, pure_code, display_code)
    支持格式: sh600000 / sz000001 / hk00700 / 600000 / 000001 / 00700
    """
    code = code.strip().lower().replace(" ", "")

    if code.startswith("sh"):
        return "1", code[2:], code
    if code.startswith("sz"):
        return "0", code[2:], code
    if code.startswith("hk"):
        return "116", code[2:], code

    if code.isdigit():
        if len(code) == 5:
            return "116", code, f"hk{code}"
        if len(code) == 6:
            if code[0] in ("6", "9"):
                return "1", code, f"sh{code}"
            if code[0] in ("0", "3", "2"):
                return "0", code, f"sz{code}"

    return None, None, None


def get_currency_symbol(code: str) -> str:
    if code.startswith("hk"):
        return "HK$"
    return "¥"


# ============================================================
# 行情获取 (东方财富 API)
# ============================================================
def fetch_stock_prices(stock_codes: list[str]) -> dict:
    """
    批量获取实时行情
    stock_codes: ['sh600000', 'sz000001', 'hk00700']
    返回: {display_code: {name, price, change_pct}}
    """
    secids = []
    code_map: dict[str, str] = {}

    for code in stock_codes:
        market, pure_code, display = parse_stock_code(code)
        if market and pure_code:
            secid = f"{market}.{pure_code}"
            secids.append(secid)
            code_map[secid] = display

    if not secids:
        return {}

    try:
        url = "http://push2.eastmoney.com/api/qt/ulist.np/get"
        params = {
            "fltt": "2",
            "secids": ",".join(secids),
            "fields": "f1,f2,f3,f12,f13,f14",
        }
        headers = {
            "Referer": "https://quote.eastmoney.com",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        resp = requests.get(url, params=params, headers=headers, timeout=10)
        data = resp.json()

        results = {}
        if data.get("data") and data["data"].get("diff"):
            for item in data["data"]["diff"]:
                f13 = str(item.get("f13", ""))
                f12 = str(item.get("f12", ""))
                secid = f"{f13}.{f12}"
                display_code = code_map.get(secid, f12)

                price = item.get("f2")
                if price is None or price == "-":
                    continue

                results[display_code] = {
                    "name": item.get("f14", ""),
                    "price": float(price),
                    "change_pct": float(item.get("f3", 0)),
                }
        return results

    except Exception as e:
        print(f"[错误] 获取行情失败: {e}")
        return {}


# ============================================================
# 跨平台系统通知 (macOS / Windows / Linux)
# ============================================================
def _notify_macos(title: str, message: str, sound: bool):
    escaped_title = title.replace('"', '\\"')
    escaped_msg = message.replace('"', '\\"')
    sound_part = ' sound name "Glass"' if sound else ""
    subprocess.run(
        [
            "osascript", "-e",
            f'display notification "{escaped_msg}" with title "{escaped_title}"{sound_part}',
        ],
        timeout=5,
        capture_output=True,
    )


def _notify_windows(title: str, message: str, sound: bool):
    title_safe = title.replace("'", "''").replace('"', '`"')
    message_safe = message.replace("'", "''").replace('"', '`"')

    ps_lines = [
        "Add-Type -AssemblyName System.Windows.Forms",
    ]
    if sound:
        ps_lines.append("[System.Media.SystemSounds]::Exclamation.Play()")
    ps_lines.extend([
        "$n = New-Object System.Windows.Forms.NotifyIcon",
        "$n.Icon = [System.Drawing.SystemIcons]::Information",
        "$n.BalloonTipIcon = 'Info'",
        f"$n.BalloonTipTitle = '{title_safe}'",
        f"$n.BalloonTipText = '{message_safe}'",
        "$n.Visible = $True",
        "$n.ShowBalloonTip(5000)",
        "Start-Sleep -Seconds 6",
        "$n.Dispose()",
    ])
    script = "; ".join(ps_lines)

    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    subprocess.Popen(
        ["powershell", "-ExecutionPolicy", "Bypass", "-Command", script],
        startupinfo=si,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _notify_linux(title: str, message: str, sound: bool):
    subprocess.run(["notify-send", title, message], timeout=5, capture_output=True)
    if sound:
        # 尝试使用 paplay 播放系统提示音
        for snd in [
            "/usr/share/sounds/freedesktop/stereo/complete.oga",
            "/usr/share/sounds/gnome/default/alerts/glass.ogg",
        ]:
            if os.path.exists(snd):
                subprocess.Popen(["paplay", snd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                break


def send_notification(title: str, message: str, sound: bool = True):
    """发送系统通知，自动适配当前操作系统"""
    try:
        if PLATFORM == "Darwin":
            _notify_macos(title, message, sound)
        elif PLATFORM == "Windows":
            _notify_windows(title, message, sound)
        elif PLATFORM == "Linux":
            _notify_linux(title, message, sound)
        else:
            print(f"[通知] {title}: {message}")
    except Exception as e:
        print(f"[错误] 发送通知失败: {e}")


# ============================================================
# SSE 广播（推送给浏览器）
# ============================================================
def broadcast_alert(alert_data: dict):
    """向所有 SSE 客户端推送告警"""
    dead = []
    for q in alert_queues:
        try:
            q.put_nowait(alert_data)
        except Exception:
            dead.append(q)
    for q in dead:
        alert_queues.remove(q)


# ============================================================
# 价格告警检测
# ============================================================
def check_alerts():
    global last_prices, notification_history

    with config_lock:
        stocks = list(config.get("stocks", []))
        cooldown = config.get("notification_cooldown", 300)
        sound = config.get("notification_sound", True)

    if not stocks:
        return

    codes = [s["code"] for s in stocks if s.get("enabled", True)]
    if not codes:
        return

    prices = fetch_stock_prices(codes)
    now = datetime.now()

    for stock in stocks:
        if not stock.get("enabled", True):
            continue

        code = stock["code"]
        stock_id = stock.get("id", code)
        currency = get_currency_symbol(code)

        if code not in prices:
            continue

        info = prices[code]
        current_price = info["price"]
        name = info.get("name", code)

        last_prices[stock_id] = {
            "price": current_price,
            "name": name,
            "change_pct": info.get("change_pct", 0),
            "time": now.strftime("%H:%M:%S"),
        }

        # ---------- 高价告警（从高到低，只报最高触发项）----------
        for hp in sorted(stock.get("high_alerts", []), reverse=True):
            if current_price >= hp:
                key = (stock_id, "high", hp)
                last_time = notification_history.get(key)
                if last_time is None or (now - last_time).total_seconds() >= cooldown:
                    alert_title = f"📈 {name} 高价预警"
                    alert_msg = f"{name}({code}) 当前 {currency}{current_price}，已高于 {currency}{hp}"
                    send_notification(alert_title, alert_msg, sound=sound)
                    broadcast_alert({"title": alert_title, "message": alert_msg, "type": "high"})
                    notification_history[key] = now
                break

        # ---------- 低价告警（从低到高，只报最低触发项）----------
        for lp in sorted(stock.get("low_alerts", [])):
            if current_price <= lp:
                key = (stock_id, "low", lp)
                last_time = notification_history.get(key)
                if last_time is None or (now - last_time).total_seconds() >= cooldown:
                    alert_title = f"📉 {name} 低价预警"
                    alert_msg = f"{name}({code}) 当前 {currency}{current_price}，已低于 {currency}{lp}"
                    send_notification(alert_title, alert_msg, sound=sound)
                    broadcast_alert({"title": alert_title, "message": alert_msg, "type": "low"})
                    notification_history[key] = now
                break


# ============================================================
# 后台监控线程
# ============================================================
def monitor_loop():
    global monitor_running
    while monitor_running:
        try:
            check_alerts()
        except Exception as e:
            print(f"[错误] 监控异常: {e}")

        with config_lock:
            interval = config.get("interval", 15)

        for _ in range(interval):
            if not monitor_running:
                break
            time.sleep(1)


# ============================================================
# Flask 路由
# ============================================================
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/stocks", methods=["GET"])
def api_get_stocks():
    with config_lock:
        stocks = list(config.get("stocks", []))

    result = []
    for s in stocks:
        s = dict(s)
        sid = s.get("id", s["code"])
        if sid in last_prices:
            lp = last_prices[sid]
            s["current_price"] = lp["price"]
            s["price_name"] = lp["name"]
            s["change_pct"] = lp["change_pct"]
            s["last_update"] = lp["time"]
        result.append(s)

    return jsonify(result)


@app.route("/api/stocks", methods=["POST"])
def api_add_stock():
    data = flask_request.json or {}
    code = data.get("code", "").strip().lower()

    market, pure_code, display = parse_stock_code(code)
    if not market:
        return jsonify({"error": "无效的股票代码格式"}), 400

    with config_lock:
        for s in config.get("stocks", []):
            if s["code"] == display:
                return jsonify({"error": "该股票已在监控列表中"}), 400

    prices = fetch_stock_prices([display])
    if not prices or display not in prices:
        return jsonify({"error": "无法获取股票信息，请检查代码是否正确"}), 400

    info = prices[display]
    high_alerts = sorted([float(x) for x in data.get("high_alerts", []) if x], reverse=True)
    low_alerts = sorted([float(x) for x in data.get("low_alerts", []) if x])

    stock = {
        "id": str(uuid.uuid4())[:8],
        "code": display,
        "name": info["name"],
        "high_alerts": high_alerts,
        "low_alerts": low_alerts,
        "enabled": True,
    }

    with config_lock:
        config.setdefault("stocks", []).append(stock)
        save_config()

    last_prices[stock["id"]] = {
        "price": info["price"],
        "name": info["name"],
        "change_pct": info.get("change_pct", 0),
        "time": datetime.now().strftime("%H:%M:%S"),
    }

    stock["current_price"] = info["price"]
    stock["change_pct"] = info.get("change_pct", 0)
    return jsonify(stock), 201


@app.route("/api/stocks/<stock_id>", methods=["PUT"])
def api_update_stock(stock_id):
    data = flask_request.json or {}
    with config_lock:
        for s in config.get("stocks", []):
            if s["id"] == stock_id:
                if "high_alerts" in data:
                    s["high_alerts"] = sorted(
                        [float(x) for x in data["high_alerts"] if x is not None and x != ""],
                        reverse=True,
                    )
                if "low_alerts" in data:
                    s["low_alerts"] = sorted(
                        [float(x) for x in data["low_alerts"] if x is not None and x != ""]
                    )
                if "enabled" in data:
                    s["enabled"] = data["enabled"]
                save_config()
                return jsonify(s)

    return jsonify({"error": "股票未找到"}), 404


@app.route("/api/stocks/<stock_id>", methods=["DELETE"])
def api_delete_stock(stock_id):
    with config_lock:
        stocks = config.get("stocks", [])
        config["stocks"] = [s for s in stocks if s.get("id") != stock_id]
        save_config()

    last_prices.pop(stock_id, None)
    keys_to_remove = [k for k in notification_history if k[0] == stock_id]
    for k in keys_to_remove:
        del notification_history[k]

    return jsonify({"success": True})


@app.route("/api/stock/lookup")
def api_lookup_stock():
    code = flask_request.args.get("code", "").strip().lower()
    market, pure_code, display = parse_stock_code(code)
    if not market:
        return jsonify({"error": "无效的股票代码"}), 400

    prices = fetch_stock_prices([display])
    if not prices or display not in prices:
        return jsonify({"error": "无法找到该股票"}), 404

    p = prices[display]
    return jsonify({
        "code": display,
        "name": p["name"],
        "price": p["price"],
        "change_pct": p["change_pct"],
    })


@app.route("/api/monitor/start", methods=["POST"])
def api_start_monitor():
    global monitor_running, monitor_thread
    if monitor_running:
        return jsonify({"status": "already_running"})
    monitor_running = True
    monitor_thread = threading.Thread(target=monitor_loop, daemon=True)
    monitor_thread.start()
    return jsonify({"status": "started"})


@app.route("/api/monitor/stop", methods=["POST"])
def api_stop_monitor():
    global monitor_running
    monitor_running = False
    return jsonify({"status": "stopped"})


@app.route("/api/monitor/status")
def api_monitor_status():
    return jsonify({
        "running": monitor_running,
        "stocks_count": len(config.get("stocks", [])),
        "interval": config.get("interval", 15),
    })


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    with config_lock:
        return jsonify({
            "interval": config.get("interval", 15),
            "notification_cooldown": config.get("notification_cooldown", 300),
            "notification_sound": config.get("notification_sound", True),
        })


@app.route("/api/settings", methods=["PUT"])
def api_update_settings():
    data = flask_request.json or {}
    with config_lock:
        if "interval" in data:
            config["interval"] = max(5, int(data["interval"]))
        if "notification_cooldown" in data:
            config["notification_cooldown"] = max(60, int(data["notification_cooldown"]))
        if "notification_sound" in data:
            config["notification_sound"] = bool(data["notification_sound"])
        save_config()
    return jsonify({"success": True})


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    with config_lock:
        stocks = list(config.get("stocks", []))

    codes = [s["code"] for s in stocks]
    if not codes:
        return jsonify({"success": True})

    prices = fetch_stock_prices(codes)
    now = datetime.now()

    for stock in stocks:
        code = stock["code"]
        sid = stock.get("id", code)
        if code in prices:
            last_prices[sid] = {
                "price": prices[code]["price"],
                "name": prices[code].get("name", ""),
                "change_pct": prices[code].get("change_pct", 0),
                "time": now.strftime("%H:%M:%S"),
            }

    return jsonify({"success": True})


@app.route("/api/test_notification", methods=["POST"])
def api_test_notification():
    with config_lock:
        sound = config.get("notification_sound", True)
    send_notification("股票监控测试", "通知功能正常工作！", sound=sound)
    broadcast_alert({"title": "股票监控测试", "message": "通知功能正常工作！", "type": "test"})
    return jsonify({"success": True})


@app.route("/api/alerts/stream")
def api_alert_stream():
    """SSE 端点：实时推送告警事件给浏览器"""
    def generate():
        q = Queue()
        alert_queues.append(q)
        try:
            while True:
                try:
                    alert = q.get(timeout=30)
                    yield f"data: {json.dumps(alert, ensure_ascii=False)}\n\n"
                except Empty:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            pass
        finally:
            if q in alert_queues:
                alert_queues.remove(q)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/platform")
def api_platform():
    return jsonify({"platform": PLATFORM})


# ============================================================
# 启动
# ============================================================
if __name__ == "__main__":
    load_config()

    monitor_running = True
    monitor_thread = threading.Thread(target=monitor_loop, daemon=True)
    monitor_thread.start()

    print("=" * 50)
    print("  股票监控工具已启动")
    print("  打开浏览器访问: http://127.0.0.1:5868")
    print("=" * 50)

    app.run(host="127.0.0.1", port=5868, debug=False)
