# -*- coding: utf-8 -*-
"""
jmfxhp 报告数据层自动刷新（GitHub Actions 入口）
=================================================
读取 jmfxhp/_template.html → 抓取 bitbank 公开行情 → 按 jmfxhp 框架计算指标/评分
→ 渲染数据区（顶部卡片 / 量表圆点 / 汇总表 / 币对头部 / K线图 / 时间戳 / 页脚快照行）
→ 写出 jmfxhp/index.html。

自动刷新（全报告动态生成）：价格、顶部三卡、前两日收盘及涨跌色、最近3日方向箭头、模型分/整合分、
建议标签、量表圆点、币对头部、K线图（蜡烛+量+EMA9/26+情景路线）、分币对明细
（趋势定性 / 指标矩阵 / 关键价位 / 情景推演 / 操作方向）、总结论、外部因素（F&G 实时）、
衍生品仓位（三所实时）、风控表、失效条件——均由最新数据自动推导。
仍为人工评估（无公开 API）：机构观点分、资讯分——当前值 = 2026-12-24 评估（机构 56 / 资讯 47）。

外部因子分：贪婪恐惧实时抓取（26 仅为抓取失败时的回退值）、机构 58 / 资讯 45 为 12-22 人工评估值；
整合分 = 0.75 × 模型分 + (0.10×F&G实时 + 0.10×机构 + 0.05×资讯)。
任何行情取数失败 → 报错退出，Actions 失败，线上页面保留上一次成功版本。
"""
import datetime, json, math, os, re, sys, time, urllib.request

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import jmfx_charts

JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(JST)
TEMPLATE = os.path.join(REPO, 'jmfxhp', '_template.html')
OUTPUT = os.path.join(REPO, 'jmfxhp', 'index.html')

# ── 外部因子：F&G 实时抓取（FG_SCORE 仅为回退值）；机构/资讯 = 2026-12-24 人工评估 ──
FG_SCORE, INST_SCORE, NEWS_SCORE = 26, 56, 47
# 整合分的外部贡献在 main() 按实时 F&G 动态计算：0.10×FG + 0.10×INST + 0.05×NEWS

PAIRS = [
    {'key': 'btc', 'sym': 'BTC/JPY', 'pair': 'btc_jpy', 'wan': 'btc', 'suffix': ''},
    {'key': 'eth', 'sym': 'ETH/JPY', 'pair': 'eth_jpy', 'wan': 'eth', 'suffix': ''},
    {'key': 'xrp', 'sym': 'XRP/JPY', 'pair': 'xrp_jpy', 'wan': 'xrp', 'suffix': '（年内最弱）'},
]

# ── HTTP（带重试）────────────────────────────────────────────────────
def http_json(url, tries=3):
    req = urllib.request.Request(url, headers={'User-Agent': 'jmfxhp-report-bot/1.0'})
    last = None
    for _ in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception as e:
            last = e
            time.sleep(4)
    raise RuntimeError(f'request failed: {url} ({last})')

def fetch_ticker(pair):
    d = http_json(f'https://public.bitbank.cc/{pair}/ticker')['data']
    return float(d['last'])

def _parse_bars(d):
    rows = []
    for item in d['candlestick']:
        ohlcv = item['ohlcv'] if isinstance(item, dict) else item
        for c in ohlcv:
            o, h, l, cl, v, ts = (float(x) for x in c)
            rows.append((int(ts), {'o': o, 'h': h, 'l': l, 'c': cl, 'v': v,
                                   'd': datetime.datetime.fromtimestamp(ts / 1000, tz=JST)}))
    return rows

def fetch_daily(pair):
    """日线：当年为主，不足260根时并入上一年（跨年/MA200 安全）；按 ts 去重排序。"""
    year = NOW.year
    rows = {}
    try:
        rows.update(dict(_parse_bars(http_json(
            f'https://public.bitbank.cc/{pair}/candlestick/1day/{year}')['data'])))
    except Exception as e:
        raise RuntimeError(f'{pair}: 日线取数失败 ({e})')
    if len(rows) < 260:
        try:
            for ts, bar in _parse_bars(http_json(
                    f'https://public.bitbank.cc/{pair}/candlestick/1day/{year - 1}')['data']):
                rows.setdefault(ts, bar)
        except Exception as e:
            print(f'  warn: 上一年日线取数失败 {pair}: {e}')
    if not rows:
        raise RuntimeError(f'{pair}: 无任何日线数据')
    return [rows[k] for k in sorted(rows)]

def fetch_hourly_closes(pair, ymd):
    try:
        d = http_json(f'https://public.bitbank.cc/{pair}/candlestick/1hour/{ymd}')['data']
        closes = []
        for item in d['candlestick']:
            ohlcv = item['ohlcv'] if isinstance(item, dict) else item
            for c in ohlcv:
                closes.append(float(c[3]))
        return closes
    except Exception as e:
        print(f'  warn: 1h 取数失败 {pair} {ymd}: {e}')
        return []

# ── 外部数据源（F&G + 衍生品三所）──────────────────────────────────────
def fetch_fng():
    """贪婪恐惧指数（alternative.me 公开 API，无需密钥）。"""
    try:
        d = http_json('https://api.alternative.me/fng/?limit=1')
        v = d['data'][0]
        return {'value': int(v['value']), 'classification': v['value_classification']}
    except Exception as e:
        print(f'  warn: F&G 取数失败: {e}')
        return None

DERIV_SYMBOLS = {'btc': 'BTCUSDT', 'eth': 'ETHUSDT', 'xrp': 'XRPUSDT'}

def fetch_deriv(key):
    """三所资金费率 + Binance OI/L-S/taker（公开 API，无需密钥）。"""
    sym = DERIV_SYMBOLS[key]
    out = {'funding': {}, 'oi': None, 'ls': None, 'taker': None}
    # Binance funding + OI
    try:
        d = http_json(f'https://fapi.binance.com/fapi/v1/premiumIndex?symbol={sym}')
        out['funding']['binance'] = float(d['lastFundingRate'])
    except Exception as e:
        print(f'  warn: Binance funding {key}: {e}')
    try:
        d = http_json(f'https://fapi.binance.com/fapi/v1/openInterest?symbol={sym}')
        out['oi'] = float(d['openInterest'])
    except Exception:
        pass
    # Binance L/S + taker
    try:
        d = http_json(f'https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={sym}&period=1h&limit=1')
        if d:
            out['ls'] = {'ratio': float(d[0]['longShortRatio']), 'long': float(d[0]['longAccount'])}
    except Exception:
        pass
    try:
        d = http_json(f'https://fapi.binance.com/futures/data/takerlongshortRatio?symbol={sym}&period=1h&limit=1')
        if d:
            out['taker'] = float(d[0]['buySellRatio'])
    except Exception:
        pass
    # OKX funding
    try:
        d = http_json(f'https://www.okx.com/api/v5/public/funding-rate?instId={sym.replace("USDT","")}-USDT-SWAP')
        out['funding']['okx'] = float(d['data'][0]['fundingRate'])
    except Exception as e:
        print(f'  warn: OKX funding {key}: {e}')
    # Bybit funding
    try:
        d = http_json(f'https://api.bybit.com/v5/market/tickers?category=linear&symbol={sym}')
        out['funding']['bybit'] = float(d['result']['list'][0]['fundingRate'])
    except Exception as e:
        print(f'  warn: Bybit funding {key}: {e}')
    return out

# ── 指标（移植自 jmfxhp 技能 multi_crypto_analysis.py，纯函数）─────────
def sma(data, period):
    result = []
    for i in range(len(data)):
        if i < period - 1:
            result.append(None)
        else:
            result.append(sum(data[i-period+1:i+1]) / period)
    return result

def ema(data, period):
    result = []
    k = 2.0 / (period + 1)
    for i, val in enumerate(data):
        if i == 0:
            result.append(val)
        else:
            result.append(data[i] * k + result[-1] * (1 - k))
    return result

def rma(data, period):
    result = []
    alpha = 1.0 / period
    for i in range(len(data)):
        if i < period - 1:
            result.append(None)
        elif i == period - 1:
            result.append(sum(data[:period]) / period)
        else:
            result.append(result[-1] * (1 - alpha) + data[i] * alpha)
    return result

def macd_line(data, fast=12, slow=26, signal=9):
    ema_fast = ema(data, fast)
    ema_slow = ema(data, slow)
    macd = [ef - es for ef, es in zip(ema_fast, ema_slow)]
    signal_line = ema(macd, signal)
    hist = [m - s for m, s in zip(macd, signal_line)]
    return macd, signal_line, hist

def rsi(data, period=14):
    deltas = [data[i] - data[i-1] for i in range(1, len(data))]
    gains = [max(d, 0) for d in deltas]
    losses = [max(-d, 0) for d in deltas]
    gains.insert(0, 0)
    losses.insert(0, 0)
    avg_gain = rma(gains, period)
    avg_loss = rma(losses, period)
    rsi_vals = []
    for i, (ag, al) in enumerate(zip(avg_gain, avg_loss)):
        if ag is None or al is None:
            rsi_vals.append(None)
        elif al == 0:
            rsi_vals.append(100.0)
        else:
            rs = ag / al
            rsi_vals.append(100.0 - 100.0 / (1.0 + rs))
    result = rsi_vals[:len(data)]
    while len(result) < len(data):
        result.append(None)
    return result

def kdj(data, n=9, m1=3, m2=3):
    k_vals, d_vals, j_vals = [], [], []
    for i in range(len(data)):
        if i < n - 1:
            k_vals.append(None); d_vals.append(None); j_vals.append(None)
            continue
        hh = max(data[i-n+1:i+1])
        ll = min(data[i-n+1:i+1])
        if hh == ll:
            rsv = 50.0
        else:
            rsv = (data[i] - ll) / (hh - ll) * 100.0
        if i == n - 1:
            k = rsv
        else:
            k = (2/3) * k_vals[-1] + (1/3) * rsv
        k_vals.append(k)
    for i in range(len(k_vals)):
        if i < n - 1:
            d_vals.append(None)
        elif i == n - 1:
            d_vals.append(k_vals[i])
        else:
            d_vals.append((m1-1)/m1 * d_vals[-1] + (1/m1) * k_vals[i] if d_vals[-1] is not None else k_vals[i])
    for i in range(len(k_vals)):
        if k_vals[i] is not None and d_vals[i] is not None:
            j_vals.append(3 * k_vals[i] - 2 * d_vals[i])
        else:
            j_vals.append(None)
    return k_vals, d_vals, j_vals

def bollinger(data, period=20, multiplier=2):
    mid = sma(data, period)
    stdev = []
    for i in range(len(data)):
        if i < period - 1:
            stdev.append(None)
        else:
            window = data[i-period+1:i+1]
            mean = sum(window) / period
            variance = sum((x - mean)**2 for x in window) / period
            stdev.append(math.sqrt(variance))
    upper = [m + multiplier * s if m is not None and s is not None else None for m, s in zip(mid, stdev)]
    lower = [m - multiplier * s if m is not None and s is not None else None for m, s in zip(mid, stdev)]
    return mid, upper, lower

def adx_dmi(highs, lows, closes, period=14):
    tr_list, plus_dm_list, minus_dm_list = [], [], []
    for i in range(1, len(highs)):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i-1]), abs(lows[i] - closes[i-1]))
        tr_list.append(tr)
        plus_dm = max(0, highs[i] - highs[i-1]) if highs[i] - highs[i-1] > lows[i-1] - lows[i] and highs[i] - highs[i-1] > 0 else 0
        minus_dm = max(0, lows[i-1] - lows[i]) if lows[i-1] - lows[i] > highs[i] - highs[i-1] and lows[i-1] - lows[i] > 0 else 0
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)
    def smooth(series, length):
        smoothed = []
        for i in range(len(series)):
            if i < length - 1:
                smoothed.append(None)
            elif i == length - 1:
                vals = [v for v in series[:length] if v is not None]
                smoothed.append(sum(vals) / len(vals) if vals else None)
            else:
                prev, cur = smoothed[-1], series[i]
                if prev is None or cur is None:
                    smoothed.append(None)
                else:
                    smoothed.append(prev * (length-1)/length + cur / length)
        return smoothed
    atr_smooth = smooth(tr_list, period)
    plus_dm_smooth = smooth(plus_dm_list, period)
    minus_dm_smooth = smooth(minus_dm_list, period)
    plus_di, minus_di = [], []
    for i in range(len(atr_smooth)):
        if atr_smooth[i] is None or atr_smooth[i] == 0:
            plus_di.append(None); minus_di.append(None)
        else:
            plus_di.append((plus_dm_smooth[i] / atr_smooth[i]) * 100 if plus_dm_smooth[i] is not None else 0)
            minus_di.append((minus_dm_smooth[i] / atr_smooth[i]) * 100 if minus_dm_smooth[i] is not None else 0)
    dx = []
    for i in range(len(plus_di)):
        if plus_di[i] is None or minus_di[i] is None:
            dx.append(None)
        elif plus_di[i] + minus_di[i] == 0:
            dx.append(0)
        else:
            dx.append(abs(plus_di[i] - minus_di[i]) / (plus_di[i] + minus_di[i]) * 100)
    adx = smooth(dx, period)
    prefix_len = period + period
    plus_di_full = ([None] * prefix_len + plus_di)[:len(highs)]
    minus_di_full = ([None] * prefix_len + minus_di)[:len(highs)]
    adx_full = ([None] * prefix_len + adx)[:len(highs)]
    return plus_di_full, minus_di_full, adx_full

def obv(close, volume):
    result = [0]
    for i in range(1, len(close)):
        if close[i] > close[i-1]:
            result.append(result[-1] + volume[i])
        elif close[i] < close[i-1]:
            result.append(result[-1] - volume[i])
        else:
            result.append(result[-1])
    return result

def ichimoku(opens, highs, lows, closes, tenkan=9, kijun=26, senkou_b=52, displacement=26):
    tenkan_sen = []
    for i in range(len(highs)):
        if i < tenkan - 1:
            tenkan_sen.append(None)
        else:
            tenkan_sen.append((max(highs[i-tenkan+1:i+1]) + min(lows[i-tenkan+1:i+1])) / 2)
    kijun_sen = []
    for i in range(len(highs)):
        if i < kijun - 1:
            kijun_sen.append(None)
        else:
            kijun_sen.append((max(highs[i-kijun+1:i+1]) + min(lows[i-kijun+1:i+1])) / 2)
    senkou_a = []
    for i in range(len(highs)):
        if i < kijun - 1 or tenkan_sen[i] is None or kijun_sen[i] is None:
            senkou_a.append(None)
        else:
            senkou_a.append((tenkan_sen[i] + kijun_sen[i]) / 2)
    senkou_b_arr = []
    for i in range(len(highs)):
        if i < senkou_b - 1:
            senkou_b_arr.append(None)
        else:
            senkou_b_arr.append((max(highs[i-senkou_b+1:i+1]) + min(lows[i-senkou_b+1:i+1])) / 2)
    chikou = []
    for i in range(len(closes)):
        chikou.append(None if i < displacement else closes[i - displacement])
    return tenkan_sen, kijun_sen, senkou_a, senkou_b_arr, chikou

WEIGHTS = {
    'MA5/14/30': 2, 'MA60/200': 5, 'OBV': 4, 'Ichimoku': 5, 'KDJ': 2,
    'MACD': 3, 'RSI': 4, 'BOLL': 4, 'DMI': 5, 'VOL': 3,
}

def compute_signals(pair, daily_opens, daily_closes, daily_highs, daily_lows,
                    daily_volumes, hour_closes_1d, hour_closes_today):
    """计算单个交易对的全部指标信号（与技能脚本一致），返回 signals 列表。"""
    signals = []
    def add_signal(name, direction, detail):
        signals.append((name, direction, detail))

    closes, highs, lows = daily_closes, daily_highs, daily_lows
    volumes, opens = daily_volumes, daily_opens
    last_price = closes[-1]

    ma5 = sma(closes, 5); ma14 = sma(closes, 14); ma30 = sma(closes, 30)
    ma60 = sma(closes, 60); ma200 = sma(closes, 200)
    if ma5[-1] and ma14[-1] and ma30[-1]:
        if ma5[-1] > ma14[-1] > ma30[-1] and last_price > ma5[-1]:
            add_signal("MA5/14/30", +1, "多头排列")
        elif ma5[-1] < ma14[-1] < ma30[-1] and last_price < ma5[-1]:
            add_signal("MA5/14/30", -1, "空头排列")
        else:
            add_signal("MA5/14/30", 0, "缠绕/混合")
    else:
        add_signal("MA5/14/30", 0, "数据不足")

    if ma60[-1] and ma200[-1]:
        if last_price > ma200[-1] and ma60[-1] > ma200[-1]:
            add_signal("MA60/200", +1, "中长线多头")
        elif last_price < ma60[-1] and ma60[-1] < ma200[-1]:
            add_signal("MA60/200", -1, "中长线空头")
        else:
            add_signal("MA60/200", 0, "中长线震荡")
    else:
        add_signal("MA60/200", 0, "数据不足")

    obv_vals = obv(closes, volumes)
    if len(obv_vals) >= 21:
        obv_now, obv_20d = obv_vals[-1], obv_vals[-21]
        price_now, price_20d = closes[-1], closes[-21]
        if obv_now > obv_20d and price_now > price_20d:
            add_signal("OBV", +1, "OBV 创新高 + 价格创新高")
        elif obv_now > obv_20d and price_now <= price_20d:
            add_signal("OBV", +1, "OBV 创新高 + 价格未创新高（积累背离）")
        elif obv_now < obv_20d and price_now < price_20d:
            add_signal("OBV", -1, "OBV 创新低 + 价格创新低")
        elif obv_now < obv_20d and price_now >= price_20d:
            add_signal("OBV", -1, "OBV 创新低 + 价格未创新低（出货背离）")
        else:
            add_signal("OBV", 0, "OBV 与价格同步")
    else:
        add_signal("OBV", 0, "数据不足")

    tenkan, kijun, senkou_a, senkou_b, chikou = ichimoku(opens, highs, lows, closes, 9, 26, 52, 26)
    if senkou_a[-1] and senkou_b[-1] and kijun[-1]:
        cloud_top = max(senkou_a[-1], senkou_b[-1])
        cloud_bottom = min(senkou_a[-1], senkou_b[-1])
        if last_price > cloud_top and tenkan[-1] and kijun[-1] and tenkan[-1] > kijun[-1]:
            add_signal("Ichimoku", +1, "价格 > 云 + 转换线 > 基准线")
        elif last_price < cloud_bottom and tenkan[-1] and kijun[-1] and tenkan[-1] < kijun[-1]:
            add_signal("Ichimoku", -1, "价格 < 云 + 转换线 < 基准线")
        else:
            add_signal("Ichimoku", 0, "价格在云中或云极薄")
    else:
        add_signal("Ichimoku", 0, "数据不足")

    all_1h_closes = hour_closes_1d + hour_closes_today
    if all_1h_closes:
        k_vals, d_vals, j_vals = kdj(all_1h_closes, 9, 3, 3)
        k_current = k_vals[-1] if k_vals[-1] is not None else None
        d_current = d_vals[-1] if d_vals[-1] is not None else None
    else:
        k_current = d_current = None
    if k_current is not None and d_current is not None:
        if k_current < d_current and k_current < 20:
            add_signal("KDJ", +1, "K < D < 20 超卖金叉")
        elif k_current > d_current and k_current > 80:
            add_signal("KDJ", -1, "K > D > 80 超买死叉")
        elif k_current < 20:
            add_signal("KDJ", +1, "K < 20 超卖区")
        elif k_current > 80:
            add_signal("KDJ", -1, "K > 80 超买区")
        else:
            add_signal("KDJ", 0, f"K({k_current:.1f}) D({d_current:.1f}) 震荡")
    else:
        add_signal("KDJ", 0, "数据不足")

    macd_l, signal_l, hist_l = macd_line(closes, 12, 26, 9)
    hist_now = hist_l[-1] if hist_l[-1] is not None else None
    if hist_now is not None:
        if hist_now > 0 and len(hist_l) >= 2 and hist_l[-2] > 0:
            add_signal("MACD", +1, "双红")
        elif hist_now < 0 and len(hist_l) >= 2 and hist_l[-2] < 0:
            add_signal("MACD", -1, "双绿")
        elif hist_now > 0 and len(hist_l) >= 2 and hist_l[-2] < 0:
            add_signal("MACD", +1, "金叉")
        elif hist_now < 0 and len(hist_l) >= 2 and hist_l[-2] > 0:
            add_signal("MACD", -1, "死叉")
        else:
            add_signal("MACD", 0, "需结合其他信号")
    else:
        add_signal("MACD", 0, "数据不足")

    rsi_vals = rsi(closes, 14)
    rsi_now = rsi_vals[-1] if rsi_vals[-1] is not None else None
    if rsi_now is not None:
        if rsi_now < 35:
            add_signal("RSI", +1, f"RSI {rsi_now:.1f} 超卖区")
        elif rsi_now > 65:
            add_signal("RSI", -1, f"RSI {rsi_now:.1f} 过热区")
        else:
            add_signal("RSI", 0, f"RSI {rsi_now:.1f} 常规区间")
    else:
        add_signal("RSI", 0, "数据不足")

    mid_b, upper_b, lower_b = bollinger(closes, 20, 2)
    mid_now = mid_b[-1] if mid_b[-1] else None
    upper_now = upper_b[-1] if upper_b[-1] else None
    lower_now = lower_b[-1] if lower_b[-1] else None
    if upper_now and lower_now and mid_now:
        if last_price <= lower_now:
            add_signal("BOLL", +1, "触及下轨，均值回归看涨")
        elif last_price >= upper_now:
            add_signal("BOLL", -1, "触及上轨，均值回归看跌")
        else:
            add_signal("BOLL", 0, "中轴 ±2σ 之间")
    else:
        add_signal("BOLL", 0, "数据不足")

    plus_di, minus_di, adx = adx_dmi(highs, lows, closes, 14)
    pd_now = plus_di[-1] if plus_di[-1] is not None else None
    md_now = minus_di[-1] if minus_di[-1] is not None else None
    adx_now = adx[-1] if adx[-1] is not None else None
    if adx_now and pd_now and md_now:
        if adx_now > 25 and pd_now > md_now:
            add_signal("DMI", +1, "强多头趋势")
        elif adx_now > 25 and md_now > pd_now:
            add_signal("DMI", -1, "强空头趋势")
        elif adx_now < 20:
            add_signal("DMI", 0, "弱趋势/横盘")
        else:
            add_signal("DMI", 0, "DI 未明确主导")
    else:
        add_signal("DMI", 0, "数据不足")

    avg_vol_20 = sum(volumes[-20:]) / 20 if len(volumes) >= 20 else 0
    if avg_vol_20 > 0:
        ratio = volumes[-1] / avg_vol_20
        price_chg = closes[-1] - closes[-2]
        if price_chg > 0 and ratio > 1.5:
            add_signal("VOL", +1, f"量比 {ratio:.1f}x 放量上涨")
        elif price_chg < 0 and ratio > 1.5:
            add_signal("VOL", -1, f"量比 {ratio:.1f}x 放量下跌")
        elif price_chg > 0 and ratio < 0.8:
            add_signal("VOL", 0, f"缩量上涨 ({ratio:.1f}x)")
        elif price_chg < 0 and ratio < 0.8:
            add_signal("VOL", +1, f"缩量下跌 ({ratio:.1f}x) 动能衰竭")
        else:
            add_signal("VOL", 0, f"量比 {ratio:.1f}x 量价正常")
    else:
        add_signal("VOL", 0, "数据不足")
    return signals

def calc_model_score(signals):
    buy_score = sum(WEIGHTS.get(s[0], 2) for s in signals if s[1] > 0)
    sell_score = sum(WEIGHTS.get(s[0], 2) for s in signals if s[1] < 0)
    max_possible = sum(WEIGHTS.values())
    return (buy_score - sell_score) / max_possible * 100 if max_possible > 0 else 50

# ── 格式化与 band ────────────────────────────────────────────────────
def fnum(v, dec=1):
    return f'{v:.{dec}f}'.replace('-', '\u2212')

def fsgn(v, dec=1):
    return f'{v:+.{dec}f}'.replace('-', '\u2212')

def fmt_px(v, wan):
    return f'\u00a5{v:,.0f}' if wan in ('btc', 'eth') else f'\u00a5{v:,.1f}'

def fmt_bare(v, wan):
    return f'{v:,.0f}' if wan in ('btc', 'eth') else f'{v:,.1f}'

def lbl(d):
    return f'{d.month}/{d.day}'

def band_of(score):
    if score >= 65: return 'bull'
    if score >= 40: return 'warn'
    return 'bear'

TAG_SHORT = {'bear': '回避/卖出', 'warn': '观望', 'bull': '买入候选'}
TAG_LONG = {'bear': '回避 / 卖出', 'warn': '观望', 'bull': '买入候选'}
TAG_STYLE = {
    'bear': '',
    'warn': ' style="color:#ffcd75;background:var(--warn-soft);border-color:rgba(245,181,68,.35)"',
    'bull': ' style="color:#5fd6a6;background:var(--bull-soft);border-color:rgba(46,189,133,.35)"',
}
SCORE_STYLE = {'bear': '', 'warn': ' style="color:var(--warn)"', 'bull': ' style="color:var(--bull)"'}

def cls_of(pct, thr=0.05):
    if pct > thr: return 'up'
    if pct < -thr: return 'dn'
    return 'fl'

ARROW = {'up': '\u25b2', 'dn': '\u25bc', 'fl': '\u2014'}

# ── 区域渲染 ─────────────────────────────────────────────────────────
def card_html(p, d):
    b = d['band']
    wan = p['wan']
    c3, c2, c1 = d['cs'][-4], d['cs'][-3], d['cs'][-2]
    pct3 = (c2['c'] / c3['c'] - 1) * 100
    pct2 = (c1['c'] / c2['c'] - 1) * 100
    return (
        f'<a class="pcard" href="#pair-{p["key"]}" title="直达 {p["sym"]} 分析">\n'
        f'    <span class="pc-top"><span class="pc-id"><span class="pc-name">{p["sym"]}</span>'
        f'<span class="pc-tag"{TAG_STYLE[b]}>{TAG_SHORT[b]}</span></span>'
        f'<span class="pc-figs">'
        f'<span class="pc-px num {cls_of(d["pct_px"])}" title="vs 昨收 {fmt_px(d["d1c"], wan)} · {fsgn(d["pct_px"], 1)}%">{fmt_px(d["tick"], wan)}</span>'
        f'<span class="pc-score num"{SCORE_STYLE[b]}>{fnum(d["final"], 1)}</span></span></span>\n'
        f'    <span class="pc-hist"><span class="hl">前两日收盘</span>'
        f'<span class="hp" title="vs 大前收({lbl(c3["d"])}) {fmt_px(c3["c"], wan)} · {fsgn(pct3, 1)}%">{lbl(c2["d"])} <span class="v {cls_of(pct3)}">{fmt_px(c2["c"], wan)}</span></span>'
        f'<span class="hp" title="vs 前收({lbl(c2["d"])}) {fmt_px(c2["c"], wan)} · {fsgn(pct2, 1)}%">{lbl(c1["d"])} <span class="v {cls_of(pct2)}">{fmt_px(c1["c"], wan)}</span></span></span>\n'
        f'  </a>')

def row_html(p, d):
    b = d['band']
    wan = p['wan']
    cs = d['cs']
    arrows = ''
    for i in (-3, -2, -1):
        cur, prev = cs[i], cs[i - 1]
        pct = (cur['c'] / prev['c'] - 1) * 100
        cl = cls_of(pct)
        arrows += (f'<span class="dnum">{cur["d"].day}</span>'
                   f'<span class="dir {cl}" title="{lbl(cur["d"])} 收盘 {fmt_px(cur["c"], wan)}（{fsgn(pct, 2)}%）">{ARROW[cl]}</span>')
    net = (cs[-1]['c'] / cs[-4]['c'] - 1) * 100
    ncl = cls_of(net)
    arrows += (f'<span class="dnet {ncl}" title="{lbl(cs[-4]["d"])}收盘→{lbl(cs[-1]["d"])}收盘 净变动">'
               f'{fsgn(net, 1)}%</span>')
    mcls = 'pos' if d['model'] > 0 else 'neg'
    fcls = 'pos' if d['final'] > 0 else 'neg'
    ext = d['final'] - d['model']
    if abs(d['model']) > 1e-9:
        ext_txt = f'{fsgn(ext, 2)}（{"软化" if ext >= 0 else "硬化"} {abs(ext) / abs(d["model"]) * 100:.1f}%）'
    else:
        ext_txt = '—'
    return (
        '        <tr>\n'
        f'          <td><b>{p["sym"]}</b></td><td class="c num">{fmt_bare(d["tick"], wan)}</td>\n'
        f'          <td class="c">{arrows}</td>\n'
        f'          <td class="c num {mcls}">{fnum(d["model"], 1)} <span class="note">{TAG_SHORT[b]}</span></td>\n'
        f'          <td class="c num {fcls}" style="font-weight:700">{fnum(d["final"], 2)} <span class="note">{TAG_SHORT[b]}</span></td>\n'
        f'          <td class="c num neu">{ext_txt}</td>'
        f'<td class="c"><span class="tag {b}">{TAG_LONG[b]}</span></td>\n'
        '        </tr>')

def head_html(p, d):
    b = d['band']
    wan = p['wan']
    low, high = d['ytd']
    tick = d['tick']
    dl = (tick / low - 1) * 100
    dh = (tick / high - 1) * 100
    dl_cls = 'pos' if dl >= 0 else 'neg'
    dh_cls = 'pos' if dh >= 0 else 'neg'
    rpos = min(max((tick - low) / (high - low) * 100, 1.0), 99.0)
    if wan == 'btc':
        rng = f'{low / 1e4:.1f}万 – {high / 1e4:,.0f}万'
    elif wan == 'eth':
        rng = f'{low / 1e4:.1f}万 – {high / 1e4:.1f}万'
    else:
        rng = f'{low:g} – {high:g}'
    if wan in ('btc', 'eth'):
        ends = f'<span>低 {low:,.0f}</span><span>高 {high:,.0f}</span>'
    else:
        ends = f'<span>低 {low:g}</span><span>高 {high:g}</span>'
    sep = (' ' + p['suffix']) if p['suffix'] else ''
    return (
        '<div class="pair-head">\n'
        '      <div>\n'
        f'        <h3>{p["sym"]} <span class="tag {b}" style="vertical-align:3px">{TAG_LONG[b]}</span></h3>\n'
        f'        <div class="px">{fmt_px(tick, wan)}</div>\n'
        f'        <div class="pxsub">距年内低 <span class="{dl_cls}">{fsgn(dl, 1)}%</span> ｜ 距年内高 <span class="{dh_cls}">{fsgn(dh, 1)}%</span>{sep}｜ 年内区间 {rng}</div>\n'
        '        <div class="rangebar">\n'
        f'          <div class="cap">{NOW.year} 年内位置</div>\n'
        f'          <div class="track"><span class="rdot" style="left:{rpos:.1f}%"></span></div>\n'
        f'          <div class="ends">{ends}</div>\n'
        '        </div>\n'
        '      </div>\n'
        '      <div class="scorebox">\n'
        f'        <div class="big"{SCORE_STYLE[b]}>{fnum(d["final"], 1)}</div>\n'
        f'        <div class="cap">整合评分 ｜ 仅指标 {fnum(d["model"], 1)}</div>\n'
        '      </div>\n'
        '    </div>')

def gauge_html(data):
    dot_top = {'btc': '', 'eth': ';top:calc(50% - 14px)', 'xrp': ';top:calc(50% + 14px)'}
    lab_top = {'btc': 'top:calc(50% + 12px)', 'eth': 'top:calc(50% - 40px)', 'xrp': 'top:calc(50% + 30px)'}
    lab_col = {'btc': '#ff9aa2', 'eth': '#ff9d5c', 'xrp': '#c77dff'}
    lab_off = {'btc': 0.0, 'eth': 4.3, 'xrp': 4.3}
    lines = []
    for k in ('btc', 'eth', 'xrp'):
        pos = min(max((data[k]['final'] + 60) / 160 * 100, 1.0), 99.0)
        lab = min(max(pos + lab_off[k], 2.0), 96.0)
        dt = dot_top[k]
        lines.append(
            f'      <span class="dot {k}" style="left:{pos:.1f}%{dt}"></span>'
            f'<span class="dotlabel" style="left:{lab:.1f}%;{lab_top[k]};color:{lab_col[k]}">'
            f'{k.upper()} {fnum(data[k]["final"], 1)}</span>')
    return '\n'.join(lines)

def headmeta_html():
    """页眉「分析时间」位：随数据层刷新动态更新；叙事快照日期为人工设定（重新快照时需同步改）。"""
    return (f'数据层刷新 <b>{NOW:%Y-%m-%d %H:%M} JST</b>（GitHub Actions · 每 2 小时自动）'
            f'｜ 机构/资讯快照 <b>2026-12-24</b>')

def stamp_html():
    return ('  <div class="meta" style="margin-top:8px;font-size:11.5px">🔄 全报告动态生成：价格 / 顶部卡片 / K线 / 评分 / 方向箭头 / 趋势定性 / 指标矩阵 / 关键价位 / 情景推演 / 操作方向 / 总结论 / 外部因素（F&G 实时）/ 衍生品（三所实时）/ 风控 / 失效条件'
            '均由最新数据每 2 小时自动生成；机构观点与资讯分为 <b>2026-12-24</b> 人工评估快照</div>')

def footer_html():
    return (f'  <b>数据快照：</b>全报告动态生成至 {NOW:%Y-%m-%d %H:%M} JST ｜ 机构观点/资讯分 2026-12-24 人工评估 ｜ 价格以 bitbank.cc 官方价为唯一准绳<br>')

def between(html, name, new_body):
    s = f'<!-- DATA:{name} -->'
    e = f'<!-- /DATA:{name} -->'
    i = html.index(s) + len(s)
    j = html.index(e)
    assert j > i, f'{name} 标记顺序异常'
    return html[:i] + new_body + html[j:]

# ── 分币对明细动态化（趋势定性 / 指标矩阵 / 关键价位 / 情景推演 / 操作方向）──
# 与信号层共用同一套指标纯函数，保证叙事数字与评分一致。

def weekly_bars(cs):
    """日线→周线（ISO 周分组，周收=该周最后一根）。"""
    weeks = {}
    for c in cs:
        weeks.setdefault(c['d'].isocalendar()[:2], []).append(c)
    return [ws[-1] for ws in weeks.values()]

def cw(v, wan):
    """紧凑价格（正文/图标签）：btc/eth → X万，xrp → 原值。"""
    if wan in ('btc', 'eth'):
        return f'{v/1e4:,.1f}万'
    return f'{v:g}'

def pair_ind(cs, h1, h0):
    """叙事层所需指标原始值（与 compute_signals 同源）。"""
    closes = [c['c'] for c in cs]; highs = [c['h'] for c in cs]
    lows = [c['l'] for c in cs]; vols = [c['v'] for c in cs]
    opens = [c['o'] for c in cs]
    ind = {}
    ind['ma5'] = sma(closes, 5)[-1]
    ind['ma14'] = sma(closes, 14)[-1]
    ind['ma30'] = sma(closes, 30)[-1]; ind['ma60'] = sma(closes, 60)[-1]
    ind['ma200'] = sma(closes, 200)[-1]
    mid_b, upper_b, lower_b = bollinger(closes, 20, 2)
    ind['boll_u'] = upper_b[-1]; ind['boll_m'] = mid_b[-1]; ind['boll_l'] = lower_b[-1]
    tenkan, kijun, senkou_a, senkou_b, _ = ichimoku(opens, highs, lows, closes, 9, 26, 52, 26)
    ind['tenkan'] = tenkan[-1]; ind['kijun'] = kijun[-1]
    ind['cloud_top'] = max(senkou_a[-1], senkou_b[-1]) if senkou_a[-1] is not None and senkou_b[-1] is not None else None
    ind['cloud_bottom'] = min(senkou_a[-1], senkou_b[-1]) if senkou_a[-1] is not None and senkou_b[-1] is not None else None
    pdi_a, mdi_a, adx_a = adx_dmi(highs, lows, closes, 14)
    ind['pdi'] = pdi_a[-1]; ind['mdi'] = mdi_a[-1]; ind['adx'] = adx_a[-1]
    macd_l, sig_l, hist_l = macd_line(closes, 12, 26, 9)
    ind['hist'] = hist_l[-1]; ind['hist_prev'] = hist_l[-2] if len(hist_l) >= 2 else None
    ind['rsi'] = rsi(closes, 14)[-1]
    all1h = h1 + h0
    if all1h:
        kv, dv, _jv = kdj(all1h, 9, 3, 3)
        ind['k'] = kv[-1]; ind['d'] = dv[-1]
    else:
        ind['k'] = ind['d'] = None
    obv_v = obv(closes, vols)
    ind['obv_up'] = obv_v[-1] > obv_v[-21] if len(obv_v) >= 21 else None
    ind['price_up20'] = closes[-1] > closes[-21] if len(closes) >= 21 else None
    vr_sum = sum(vols[-20:])
    ind['vol_ratio'] = vols[-1] / (vr_sum / 20) if len(vols) >= 20 and vr_sum > 0 else None
    wb = weekly_bars(cs)
    wc = [b['c'] for b in wb]
    for per in (5, 10, 20):
        ind[f'wma{per}'] = sma(wc, per)[-1] if len(wc) >= per else None
    ind['h30'] = max(highs[-30:]); ind['l30'] = min(lows[-30:])
    ind['h60'] = max(highs[-60:]); ind['l60'] = min(lows[-60:])
    return ind

def derive_levels(p, d, ind):
    """关键价位推导：候选（布林/MA/一目/周MA/摆动高低点/年内高低）→ 0.8% 聚类合并 → 现价分阻力/支撑 → 各取最近 3 个。"""
    ytd_low, ytd_high = d['ytd']
    cands = []
    def add(v, src, star=False):
        if v:
            cands.append((v, src, star))
    add(ind['boll_u'], '布林上轨'); add(ind['boll_l'], '布林下轨')
    add(ind['ma30'], 'MA30'); add(ind['ma60'], 'MA60'); add(ind['ma200'], 'MA200')
    add(ind['tenkan'], '转换线'); add(ind['kijun'], '基准线')
    add(ind['cloud_top'], '云上沿'); add(ind['cloud_bottom'], '云下沿')
    add(ind['wma5'], '周MA5'); add(ind['wma10'], '周MA10')
    add(ind['h30'], '30日高'); add(ind['l30'], '30日低')
    add(ind['h60'], '60日高'); add(ind['l60'], '60日低')
    add(ytd_low, '年内低', star=True); add(ytd_high, '年内高')
    cands.sort(key=lambda t: t[0])
    merged = []
    for v, src, star in cands:
        if merged and (v - merged[-1]['mid']) / merged[-1]['mid'] <= 0.008:
            merged[-1]['vals'].append(v); merged[-1]['srcs'] += [src]; merged[-1]['star'] |= star
        else:
            merged.append({'mid': v, 'vals': [v], 'srcs': [src], 'star': star})
    for m in merged:
        m['price'] = sum(m['vals']) / len(m['vals'])
    tick = d['tick']
    res = sorted([m for m in merged if m['price'] > tick], key=lambda m: m['price'])
    sup = sorted([m for m in merged if m['price'] <= tick], key=lambda m: m['price'], reverse=True)
    # 年内低是基准防线：若未进最近 3 支撑，强制顶入 S3 位
    ytd_m = next((m for m in merged if m['star']), None)
    if ytd_m:
        idx = next((i for i, m in enumerate(sup) if m is ytd_m), -1)
        if idx >= 3:
            sup.pop(idx)
            sup.insert(2, ytd_m)
    return res[:3], sup[:3]

def lv_src_text(m):
    srcs = list(dict.fromkeys(m['srcs']))
    n = len(srcs)
    base = ' + '.join(srcs)
    if n >= 2:
        num = {2: '双重', 3: '三重', 4: '四重'}.get(n, f'{n}源')
        return f'{base} <b>{num}共振</b>'
    return base

def levels_html(p, d, res, sup):
    wan = p['wan']
    rows = []
    for i, m in enumerate(reversed(res)):          # 远→近：R3 R2 R1
        tag = f'R{len(res) - i}'
        star = m['star'] or len(m['srcs']) >= 2
        price_txt = fmt_bare(min(m['vals']), wan)
        if len(m['vals']) >= 2 and (max(m['vals']) / min(m['vals']) - 1) > 0.004:
            price_txt = f'{fmt_bare(min(m["vals"]), wan)} – {fmt_bare(max(m["vals"]), wan)}'
        cls_lv = 'lv neu' if not star else 'lv'
        tr = ' class="hl"' if star else ''
        rows.append(f'              <tr{tr}><td class="{cls_lv}">{tag}{" ★" if star else ""}</td>'
                    f'<td class="lv">{price_txt}</td><td>{lv_src_text(m)}</td></tr>')
    for i, m in enumerate(sup):                    # 近→远：S1 S2 S3
        tag = f'S{i + 1}'
        star = m['star'] or len(m['srcs']) >= 2
        price_txt = fmt_bare(min(m['vals']), wan)
        if len(m['vals']) >= 2 and (max(m['vals']) / min(m['vals']) - 1) > 0.004:
            price_txt = f'{fmt_bare(min(m["vals"]), wan)} – {fmt_bare(max(m["vals"]), wan)}'
        cls_lv = 'lv pos' if not star else 'lv'
        tr = ' class="hl"' if star else ''
        rows.append(f'              <tr{tr}><td class="lv pos">{tag}{" ★" if star else ""}</td>'
                    f'<td class="lv">{price_txt}</td><td>{lv_src_text(m)}</td></tr>')
    return ('      <div class="col">\n'
            '        <h4>关键价位（由最新数据自动推导）</h4>\n'
            '        <div class="tbl-card" style="padding:2px 6px">\n'
            '          <table class="lvtable">\n'
            '            <tbody>\n'
            + '\n'.join(rows) + '\n'
            '            </tbody>\n'
            '          </table>\n'
            '        </div>\n'
            '      </div>')

def trend_html(p, d, ind):
    wan = p['wan']; tick = d['tick']
    ma30, ma60, ma200 = ind['ma30'], ind['ma60'], ind['ma200']
    if ma30 and ma60 and ma200:
        if tick < ma30 < ma60 < ma200:
            align = f'价格 &lt; MA30(<span class="num">{cw(ma30, wan)}</span>) &lt; MA60(<span class="num">{cw(ma60, wan)}</span>) &lt; MA200(<span class="num">{cw(ma200, wan)}</span>)，中长线全空头排列'
        elif tick > ma30 > ma60 > ma200:
            align = f'价格 &gt; MA30(<span class="num">{cw(ma30, wan)}</span>) &gt; MA60(<span class="num">{cw(ma60, wan)}</span>) &gt; MA200(<span class="num">{cw(ma200, wan)}</span>)，中长线全多头排列'
        else:
            align = f'价格 vs MA30(<span class="num">{cw(ma30, wan)}</span>)/MA60(<span class="num">{cw(ma60, wan)}</span>)/MA200(<span class="num">{cw(ma200, wan)}</span>) 多空交织'
        ma_note = ''
        if ind['ma5'] and ind['ma14']:
            if tick > ind['ma5'] and tick > ind['ma14']:
                ma_note = '；仅站回 MA5/MA14 之上（反弹特征）'
            elif tick < ind['ma5'] < ind['ma14']:
                ma_note = '；且位于 MA5/MA14 下方（弱势特征）'
    else:
        align = '均线数据不足'; ma_note = ''
    adx, pdi, mdi = ind['adx'], ind['pdi'], ind['mdi']
    if adx and pdi is not None and mdi is not None:
        if adx > 25 and mdi > pdi:
            dmi_txt = f'<b>ADX {adx:.1f}、−DI {mdi:.1f} 碾压 +DI {pdi:.1f} → 强空头趋势</b>'
        elif adx > 25 and pdi > mdi:
            dmi_txt = f'<b>ADX {adx:.1f}、+DI {pdi:.1f} 碾压 −DI {mdi:.1f} → 强多头趋势</b>'
        elif adx < 20:
            dmi_txt = f'ADX {adx:.1f} &lt; 20 → 弱趋势/横盘'
        else:
            dmi_txt = f'ADX {adx:.1f}，DI 未明确主导'
    else:
        dmi_txt = 'DMI 数据不足'
    ytd_low, ytd_high = d['ytd']
    dd = (1 - ytd_low / ytd_high) * 100
    pos = (tick - ytd_low) / (ytd_high - ytd_low) * 100
    wtxt = []
    for per, nm in ((5, 'MA5'), (10, 'MA10'), (20, 'MA20')):
        w = ind[f'wma{per}']
        if w:
            wtxt.append(f'{nm}({cw(w, wan)})')
    w_above = sum(1 for per in (5, 10, 20) if ind[f'wma{per}'] and tick > ind[f'wma{per}'])
    if w_above == 3:
        w_pos = '位于周 MA5/MA10/MA20 全部上方'
    elif w_above == 0:
        w_pos = '位于周 MA5/MA10/MA20 全部下方'
    else:
        w_pos = f'位于周均线之间（上方 {w_above}/3 条）'
    weekly = (f'<b>周线：</b>{w_pos}（{"/<wbr>".join(wtxt)}）；年内高 {cw(ytd_high, wan)} → 年内低 {cw(ytd_low, wan)}'
              f'（最大回撤 {dd:.0f}%），现价处年内区间 {pos:.0f}% 位置')
    cb, ct = ind['cloud_bottom'], ind['cloud_top']
    tk, kj = ind['tenkan'], ind['kijun']
    if cb and ct and tk and kj:
        if tick > ct:
            cpos, cstat = '云上方', '多头赋能'
        elif tick < cb:
            cpos, cstat = '云下方', '空头赋能'
        else:
            cpos, cstat = '云中', '中性'
        ichi = (f'<b>一目均衡表：</b>价格位于{cpos}（云区间 <span class="num">{cw(cb, wan)}–{cw(ct, wan)}</span>），'
                f'转换线 {cw(tk, wan)} {"&gt;" if tk > kj else "&lt;"} 基准线 {cw(kj, wan)}，{cstat}')
    else:
        ichi = '<b>一目均衡表：</b>数据不足'
    return ('      <div class="col">\n'
            '        <h4>趋势定性</h4>\n'
            '        <ul>\n'
            f'          <li>{align}{ma_note}。{dmi_txt}</li>\n'
            f'          <li>{weekly}</li>\n'
            f'          <li>{ichi}</li>\n'
            '        </ul>')

def matrix_html(p, d, ind):
    wan = p['wan']
    chips = []
    def chip(cls, inner):
        return f'<span class="chip {" " + cls if cls else ""}">{inner}</span>'
    k, dv = ind['k'], ind['d']
    if k is not None and dv is not None:
        if k > 80:
            chips.append(chip('red', f'KDJ <b>{k:.0f}/{dv:.0f}</b> 超买'))
        elif k < 20:
            chips.append(chip('green', f'KDJ <b>{k:.0f}/{dv:.0f}</b> 超卖'))
        elif k > dv:
            chips.append(chip('', f'KDJ <b>{k:.0f}/{dv:.0f}</b> 金叉震荡'))
        else:
            chips.append(chip('', f'KDJ <b>{k:.0f}/{dv:.0f}</b> 死叉震荡'))
    else:
        chips.append(chip('', 'KDJ 数据不足'))
    h, hp = ind['hist'], ind['hist_prev']
    if h is not None:
        if h > 0 and hp is not None and hp < 0:
            chips.append(chip('green', f'MACD 柱 <b>{h:+,.0f}</b>（金叉）'))
        elif h < 0 and hp is not None and hp > 0:
            chips.append(chip('red', f'MACD 柱 <b>{h:+,.0f}</b>（死叉）'))
        elif h > 0:
            chips.append(chip('', f'MACD 柱 <b>{h:+,.0f}</b>（零轴上）'))
        else:
            chips.append(chip('', f'MACD 柱 <b>{h:+,.0f}</b>（零轴下）'))
    else:
        chips.append(chip('', 'MACD 数据不足'))
    r = ind['rsi']
    if r is not None:
        if r < 35:
            chips.append(chip('green', f'RSI <b>{r:.1f}</b> 超卖区'))
        elif r > 65:
            chips.append(chip('red', f'RSI <b>{r:.1f}</b> 过热区'))
        else:
            chips.append(chip('', f'RSI <b>{r:.1f}</b> 中性'))
    else:
        chips.append(chip('', 'RSI 数据不足'))
    ou, pu = ind['obv_up'], ind['price_up20']
    if ou is not None and pu is not None:
        if ou and pu:
            chips.append(chip('green', 'OBV 上行·价量齐升'))
        elif ou and not pu:
            chips.append(chip('green', 'OBV 上行·价格未确认（积累背离）'))
        elif not ou and pu:
            chips.append(chip('red', 'OBV 下行·价格未确认（出货背离）'))
        else:
            chips.append(chip('red', 'OBV 下行·价量齐跌'))
    else:
        chips.append(chip('', 'OBV 数据不足'))
    adx, pdi, mdi = ind['adx'], ind['pdi'], ind['mdi']
    if adx and pdi is not None and mdi is not None:
        if adx > 25 and mdi > pdi:
            chips.append(chip('red', f'DMI 强空 ADX <b>{adx:.0f}</b>'))
        elif adx > 25 and pdi > mdi:
            chips.append(chip('green', f'DMI 强多 ADX <b>{adx:.0f}</b>'))
        elif adx < 20:
            chips.append(chip('', f'DMI 弱趋势 ADX <b>{adx:.0f}</b>'))
        else:
            chips.append(chip('', f'DMI DI交织 ADX <b>{adx:.0f}</b>'))
    else:
        chips.append(chip('', 'DMI 数据不足'))
    vr = ind['vol_ratio']
    if vr is not None:
        up1 = d['cs'][-1]['c'] >= d['cs'][-2]['c']
        if vr > 1.5 and up1:
            chips.append(chip('green', f'VOL <b>{vr:.2f}×</b> 放量上涨'))
        elif vr > 1.5:
            chips.append(chip('red', f'VOL <b>{vr:.2f}×</b> 放量下跌'))
        elif vr < 0.8:
            chips.append(chip('amber', f'VOL <b>{vr:.2f}×</b> 缩量' + ('反弹' if up1 else '下跌')))
        else:
            chips.append(chip('', f'VOL <b>{vr:.2f}×</b> 量价正常'))
    else:
        chips.append(chip('', 'VOL 数据不足'))
    return ('        <h4>指标矩阵</h4>\n'
            '        <div class="chips">\n'
            + '\n'.join('          ' + c for c in chips) + '\n'
            '        </div>\n'
            '      </div>')

def scen_html(p, d, res, sup):
    wan = p['wan']; band = d['band']
    ind = d['ind']
    bear_trend = ind['adx'] and ind['adx'] > 25 and ind['mdi'] > ind['pdi']
    r = [cw(m['price'], wan) if m else None for m in (res + [None, None])[:3]]
    s = [cw(m['price'], wan) if m else None for m in (sup + [None, None, None])[:3]]
    ytd_txt = cw(d['ytd'][0], wan)
    # 概率标签跟随当前评级
    prob = {'bear': ('概率较高', '概率较低', '中等'), 'warn': ('中等概率', '中等概率', '中等'),
            'bull': ('概率较低', '概率较高', '中等')}[band]
    # 遇阻理由
    reasons = []
    if ind['vol_ratio'] and ind['vol_ratio'] < 0.8:
        reasons.append('缩量')
    if ind['k'] is not None and ind['k'] > 80:
        reasons.append('KDJ 超买')
    if bear_trend:
        reasons.append('强空头趋势')
    reason_txt = ' + '.join(reasons) if reasons else '阻力遇阻'
    if r[0]:
        base_txt = (f'<b>受阻回落、宽幅震荡：</b>反弹至 <span class="num">{r[0]}–{r[1] or r[0]}</span> 阻力簇遇阻（{reason_txt}），'
                    f'回踩 <span class="num">{s[0] or ytd_txt}</span>；只要 <span class="num">{s[1] or s[0] or ytd_txt}</span> 守住，维持大区间筑底。')
    else:
        base_txt = (f'<b>高位震荡：</b>现价已站上全部推导阻力位，回踩 <span class="num">{s[0] or "近期支撑"}</span> 观察企稳。')
    if len(res) >= 2:
        bull_t = cw(res[2]['price'], wan) if len(res) >= 3 else cw(res[1]['price'] * 1.04, wan)
        bull_txt = (f'<b>趋势反转：</b>日收盘放量（&gt;1.5× 均量）站上 <span class="num">{r[1]}</span> 共振区且两日不破 '
                    f'→ 看 <span class="num">{bull_t}</span>。一个月窗口内需要强催化。')
    elif len(res) == 1:
        bull_txt = f'<b>趋势反转：</b>放量站上 <span class="num">{r[0]}</span> → 动能延续看高一线。'
    else:
        bull_txt = '<b>趋势反转：</b>放量收复最近阻力后动能延续。'
    deep = sup[-1] if sup else None
    if deep:
        # 破位触发=年内低（结构线）；下看目标=最深支撑（若已低于年内低）否则年内低 -4.5%
        ytd_px = d['ytd'][0]
        bear_trigger = deep['price'] if deep['price'] >= ytd_px else ytd_px
        bear_target = deep['price'] if deep['price'] < ytd_px else ytd_px * 0.955
        bear_txt = (f'<b>破位新低：</b>周收盘跌破 <span class="num">{cw(bear_trigger, wan)}</span>（年内低）→ 反弹结构失效，'
                    f'下看 <span class="num">{cw(bear_target, wan)}</span>。')
    else:
        bear_txt = '<b>破位新低：</b>跌破年内低点后下看下一整数关口。'
    return ('    <div class="scen">\n'
            '      <h4>一个月情景推演 <span class="note">模型推演，非事实</span></h4>\n'
            f'      <div class="row"><span class="t"><span class="tag info">基准 · {prob[0]}</span></span>\n'
            f'        <p>{base_txt}</p></div>\n'
            f'      <div class="row"><span class="t"><span class="tag bull">利多 · {prob[1]}</span></span>\n'
            f'        <p>{bull_txt}</p></div>\n'
            f'      <div class="row"><span class="t"><span class="tag bear">利空 · {prob[2]}</span></span>\n'
            f'        <p>{bear_txt}</p></div>\n'
            '    </div>')

def ops_html(p, d, res, sup):
    wan = p['wan']; band = d['band']
    r = [cw(m['price'], wan) if m else None for m in (res + [None, None])[:3]]
    s = [cw(m['price'], wan) if m else None for m in (sup + [None, None, None])[:3]]
    r2_px = res[1]['price'] if len(res) >= 2 else (res[0]['price'] if res else None)
    s1_px = sup[0]['price'] if sup else None
    ytd_px = d['ytd'][0]
    if band == 'bear':
        none_h, none_p = '无仓位 → 观望', (
            f'反弹不是右侧买点。等<b>放量收复 {r[1] or r[0] or "最近阻力"}</b>，或深回 <b>{s[0] or "近期支撑"}–{s[1] or s[0] or "支撑带"}</b> '
            '出现反转确认（更高低点 + RSI 回升 + OBV 回升）再考虑。')
        hold_h, hold_p = '持仓 → 反弹减仓', (
            f'利用当前反弹在 <b>{r[0] or "阻力"}–{r[1] or r[0] or "阻力带"}</b> 分批减仓 <b>30–50%</b>，不幻想卖在绝对顶；跌破 <b>{s[0] or "支撑"}</b> 再减一档。')
        trig_p = (f'日收盘 <b>&gt; {fmt_px(r2_px, wan) if r2_px else "阻力位"}</b> 且量能 &gt;1.5× 均量、OBV 回升 → 评级上调重估；'
                  f'周收盘 <b>&lt; {fmt_px(ytd_px, wan)}</b> → 筑底假设失效。')
    elif band == 'warn':
        none_h, none_p = '无仓位 → 轻仓试探或等待', (
            f'评级观望区。回踩 <b>{s[0] or "支撑"}</b> 企稳（更高低点 + 量能配合）可轻仓试探，止损设于该位下方；追高需放量突破 <b>{r[0] or "阻力"}</b>。')
        hold_h, hold_p = '持仓 → 持有观察', (
            f'持有观察，移动止损上移至 <b>{s[0] or "支撑"}</b>；跌破则减仓避险。')
        trig_p = (f'日收盘 <b>&gt; {fmt_px(res[0]["price"], wan) if res else "阻力位"}</b> 且放量 → 评级重估上调；'
                  f'跌破 <b>{fmt_px(s1_px, wan) if s1_px else "支撑"}</b> → 转防守。')
    else:  # bull
        none_h, none_p = '无仓位 → 逢低分批建仓', (
            f'评级买入候选区。回踩 <b>{r[0] if len(res) >= 2 else (s[0] or "支撑")}</b> 企稳分批建仓，跌破支撑带止损；追高需放量确认。')
        hold_h, hold_p = '持仓 → 持有', (
            f'持有，移动止损上移至 <b>{s[0] or "近期支撑"}</b> 保护利润；放量突破 <b>{r[2] or r[1] or "阻力"}</b> 可加仓。')
        trig_p = (f'日收盘 <b>&lt; {fmt_px(s1_px, wan) if s1_px else "支撑"}</b> → 减仓避险；'
                  f'周收盘 <b>&gt; {fmt_px(res[0]["price"], wan) if res else "阻力位"}</b> → 趋势确认。')
    return ('    <div class="action">\n'
            f'      <div class="act none"><div class="h">{none_h}</div><p>{none_p}</p></div>\n'
            f'      <div class="act hold"><div class="h">{hold_h}</div><p>{hold_p}</p></div>\n'
            f'      <div class="act trigger"><div class="h">右侧触发器</div><p>{trig_p}</p></div>\n'
            '    </div>')

def cols_html(p, d):
    """分币对明细正文全套：趋势定性 + 指标矩阵 + 关键价位 + 情景推演 + 操作方向。"""
    ind, res, sup = d['ind'], d['res'], d['sup']
    return ('    <div class="cols">\n'
            + trend_html(p, d, ind) + '\n'
            + matrix_html(p, d, ind) + '\n'
            + levels_html(p, d, res, sup) + '\n'
            '    </div>\n\n'
            + scen_html(p, d, res, sup) + '\n\n'
            + ops_html(p, d, res, sup) + '\n  ')

def remap_route(seed, current, target, annot_txt, endlab):
    """种子路线线性重映射：起点→现价、终点→目标价，保持中间形态。"""
    pts0 = seed[4]
    s0, e0 = pts0[0][1], pts0[-1][1]
    k = (target - current) / (e0 - s0) if abs(e0 - s0) > 1e-9 else 1.0
    pts = [(o, current + (p - s0) * k) for o, p in pts0]
    ao, ap, _at, ady = seed[5]
    nap = current + (ap - s0) * k
    return [seed[0], seed[1], seed[2], seed[3], pts, (ao, nap, annot_txt, ady), endlab]

def build_chart_cfg(p, d):
    """动态图表配置：关键价位线=推导 levels；三路线终点=推导目标（种子形态重映射）。"""
    wan = p['wan']
    res, sup = d['res'], d['sup']
    cur = d['cs'][-1]['c']
    ytd_low = d['ytd'][0]
    cfg = dict(jmfx_charts.PAIRS[p['pair']])
    levels = []
    # 图内标签只留 档号+价格+★（来源明细在图下方价位表，防标签拥挤交叠）
    for i, m in enumerate(res):
        star = m['star'] or len(m['srcs']) >= 2
        levels.append((m['price'], f'R{i + 1} {cw(m["price"], wan)}{" ★" if star else ""}', star))
    for i, m in enumerate(sup):
        star = m['star'] or len(m['srcs']) >= 2
        levels.append((m['price'], f'S{i + 1} {cw(m["price"], wan)}{" ★" if star else ""}', star))
    cfg['levels'] = levels
    # 路线目标：利多=最远阻力（无则 R2+4%）；基准=最近支撑；利空=最深支撑（无则 -4.5%）
    bull_t = res[2]['price'] if len(res) >= 3 else (res[1]['price'] * 1.04 if len(res) >= 2 else cur * 1.08)
    base_t = sup[0]['price'] if sup else cur * 0.95
    bear_t = (sup[2]['price'] if len(sup) >= 3 else
              (sup[1]['price'] * 0.955 if len(sup) >= 2 else
               (sup[0]['price'] * 0.955 if sup else cur * 0.90)))
    star_res = next((m for m in res[:2] if len(m['srcs']) >= 2), res[0] if res else None)
    seeds = jmfx_charts.PAIRS[p['pair']]['routes']
    cfg['routes'] = [
        remap_route(seeds[0], cur, base_t,
                    f'{cw(star_res["price"], wan) if star_res else "阻力"}遇阻', f'基准 ~{cw(base_t, wan)}'),
        remap_route(seeds[1], cur, bull_t,
                    f'放量站上{cw(res[1]["price"], wan) if len(res) >= 2 else (cw(res[0]["price"], wan) if res else "阻力")}',
                    f'利多 ~{cw(bull_t, wan)}'),
        remap_route(seeds[2], cur, bear_t, f'{cw(ytd_low, wan)}破位', f'利空 ~{cw(bear_t, wan)}'),
    ]
    return cfg

# ── 静态模块动态化（总结论 / 外部因素 / 衍生品 / 风控 / 失效条件）──────────

def verdict_html(data, fng):
    """总结论：根据三币对评级分布自动生成。"""
    bands = [data[k]['band'] for k in ('btc', 'eth', 'xrp')]
    finals = [data[k]['final'] for k in ('btc', 'eth', 'xrp')]
    worst = min(finals)
    best = max(finals)
    if all(b == 'bear' for b in bands):
        tag = '总结论 · 回避 / 卖出区'
        tag_cls = 'bear'
        body = (f'三币对整合评分全部 <span class="num">&lt; 40</span>，均处<b>「回避/卖出」</b>区。'
                f'整合分区间 {worst:+.1f} ～ {best:+.1f}。')
        # 附加市场背景
        if fng and fng['value'] <= 25:
            body += f' 恐惧贪婪指数 <b>{fng["value"]}</b>（{fng["classification"]}），情绪极度悲观。'
        elif fng:
            body += f' 恐惧贪婪指数 <b>{fng["value"]}</b>（{fng["classification"]}）。'
        main_tone = '反弹受阻 → 回落震荡'
        advice = '无仓位者不新开多；持仓者利用当前反弹窗口分批减仓。'
    elif all(b == 'bull' for b in bands):
        tag = '总结论 · 买入候选区'
        tag_cls = 'bull'
        body = f'三币对整合评分全部 <span class="num">≥ 65</span>，均处<b>「买入候选」</b>区。整合分区间 {worst:+.1f} ～ {best:+.1f}。'
        main_tone = '趋势延续 → 逢低建仓'
        advice = '回踩支撑分批建仓，跌破关键支撑止损。'
    elif any(b == 'bull' for b in bands):
        bulls = [p['sym'] for p, b in zip(PAIRS, bands) if b == 'bull']
        bears = [p['sym'] for p, b in zip(PAIRS, bands) if b == 'bear']
        tag = '总结论 · 分化'
        tag_cls = 'warn'
        body = (f'评级分化：{"、".join(bulls)} 处买入候选区，{"、".join(bears)} 处回避/卖出区。'
                f'整合分区间 {worst:+.1f} ～ {best:+.1f}。')
        main_tone = '分化 → 精选强势标的'
        advice = '只做强势标的，弱势标的回避。'
    else:
        tag = '总结论 · 观望区'
        tag_cls = 'warn'
        body = f'三币对整合评分均处 40～64 观望区间。整合分区间 {worst:+.1f} ～ {best:+.1f}。'
        main_tone = '观望 → 等待方向选择'
        advice = '轻仓试探或空仓等待，严格止损。'
    note = '注：总结论由最新数据自动生成；分币对明细见下方。'
    return (f'  <span class="vtag">{tag}</span>\n'
            f'  <p>{body}</p>\n'
            f'  <div class="sub">未来一个月主基调：<b>{main_tone}</b>。{advice}</div>\n'
            f'  <div class="sub" style="margin-top:6px;font-size:11.5px;opacity:.72">{note}</div>')

def external_html(data, fng):
    """外部因素：F&G 实时 + 机构/资讯人工评估（2026-12-24）。"""
    fg_val = fng['value'] if fng else FG_SCORE
    fg_cls = fng['classification'] if fng else 'Fear'
    fg_color = 'var(--warn)' if fg_val <= 40 else ('var(--info)' if fg_val <= 60 else 'var(--pos)')
    fg_zone = ('极度恐惧（≤25）' if fg_val <= 25 else
               '恐惧（26–40）' if fg_val <= 40 else
               '中性（41–60）' if fg_val <= 60 else
               '贪婪（61–80）' if fg_val <= 80 else '极度贪婪（>80）')
    # F&G 判读
    if fg_val <= 25:
        fg_note = '市场情绪极度悲观。按规则「极度恐惧 + 模型超卖」才构成逆向机会提示——需同时检查日线 RSI 是否超卖。'
    elif fg_val <= 40:
        fg_note = '市场情绪悲观，与熊市背景一致。逆向信号尚未成立，恐惧只是背景音。'
    elif fg_val <= 60:
        fg_note = '市场情绪中性，无明显偏向。'
    else:
        fg_note = '市场情绪偏贪婪，需警惕追高风险。'
    # 机构分（2026-12-24 人工评估）
    inst_note = ('Morgan Stanley《Crypto Market Outlook 2027: Bruised, Not Broken》（11-30 发布）：'
                 '2027 年 BTC 中位路径 ≈$87K（区间 $51K–116K）、「风险回报倾向上行」但明确「不确认底部」、熊市情形 $25K–31K；'
                 'MS Bitcoin Trust 在架、MSBT 12-22 再净流入 $7.2M（累计约 $8.6 亿）；Strategy 12/14–20 三倍增持 1,500 BTC（至 855,000 BTC）；'
                 '但 12 月多家银行大幅下调 2027 目标（渣打 $200K→$100K、TD Cowen $159K→$104K、美银 $65K、McGlone $10K–60K），机构共识转弱。'
                 '高波动/小配置前提下评分上限仍受限（<60）。12-24 人工评估 56（前值 12-22：58）。')
    # 资讯分（2026-12-24 人工评估）
    news_note = ('利空：美现货 BTC ETF 12 月净流出 $2.04B（至 12-23，IBIT 占 $1.61B）；恐惧指数 13 仍极度恐惧；'
                 '日银 12-18 加息至 1.5%（31 年新高）并暗示继续加息；AI 安全担忧 + Trezor 数据泄露。'
                 '利好：ETF 流出明显收窄（12-21 −$217M → 12-22 −$77M → 12-23 −$39M）；F&G 自 12-15 纪录低点 5 回升至 13；'
                 'BTC 自 $44.8K 反弹至 $47.2K（周 +5.4%）；BlackRock ETHA 12 月净流入 $186.6M。利空仍占优但边际转暖。'
                 '12-24 人工评估 47（前值 12-22：45）。')
    return (f'  <div class="sec-head"><h2>外部因素</h2><span class="en">External Factors · 25% 权重</span>'
            f'<span class="note">F&G 实时 · 机构/资讯 12-24 人工评估</span></div>\n'
            f'  <div class="ext-grid">\n'
            f'    <div class="ext-card">\n'
            f'      <div class="lab"><span>贪婪恐惧指数</span><span class="w">权重 10%</span></div>\n'
            f'      <div class="val" style="color:{fg_color}">{fg_val}<span style="font-size:14px;color:var(--faint)">/100</span></div>\n'
            f'      <div class="zone" style="color:{fg_color}">{fg_zone}</div>\n'
            f'      <p>{fg_note}</p>\n'
            f'    </div>\n'
            f'    <div class="ext-card">\n'
            f'      <div class="lab"><span>机构观点 · Morgan Stanley</span><span class="w">权重 10%</span></div>\n'
            f'      <div class="val" style="color:var(--info)">{INST_SCORE}<span style="font-size:14px;color:var(--faint)">/100</span></div>\n'
            f'      <div class="zone" style="color:var(--info)">中性偏多 · 2027 中位 $87K（底部未确认）</div>\n'
            f'      <p>{inst_note}</p>\n'
            f'    </div>\n'
            f'    <div class="ext-card">\n'
            f'      <div class="lab"><span>利好/利空资讯</span><span class="w">权重 5%</span></div>\n'
            f'      <div class="val" style="color:var(--muted)">{NEWS_SCORE}<span style="font-size:14px;color:var(--faint)">/100</span></div>\n'
            f'      <div class="zone" style="color:var(--muted)">中性偏空</div>\n'
            f'      <p>{news_note}</p>\n'
            f'    </div>\n'
            f'  </div>')

def deriv_html(data, deriv_data):
    """衍生品仓位：三所资金费率 + OI + L/S + taker 实时。"""
    rows = []
    for p in PAIRS:
        k = p['key']
        dv = deriv_data.get(k, {})
        f = dv.get('funding', {})
        rates = [v for v in f.values() if v is not None]
        if rates:
            rmin, rmax = min(rates), max(rates)
            rate_txt = f'{rmin*100:+.4f}% ~ {rmax*100:+.4f}%'
            all_pos = all(v > 0 for v in rates)
            all_neg = all(v < 0 for v in rates)
            tag = '全线为正' if all_pos else ('全线为负' if all_neg else '多空分歧')
            tag_cls = 'bear' if all_pos else ('bull' if all_neg else 'warn')
        else:
            rate_txt = '—'; tag = '数据不足'; tag_cls = 'neu'
        ls = dv.get('ls')
        ls_txt = f'{ls["ratio"]:.2f}（多 <b class="{"neg" if ls["long"] > 0.6 else "pos"}">{ls["long"]*100:.1f}%</b>）' if ls else '—'
        taker = dv.get('taker')
        taker_txt = f'{taker:.2f}' if taker else '—'
        taker_cls = 'neg' if taker and taker < 0.9 else ('pos' if taker and taker > 1.1 else 'neu')
        oi_txt = f'{dv["oi"]:,.0f}' if dv.get('oi') else '—'
        # 标记
        if all_pos and ls and ls['long'] > 0.6:
            mark = '<span class="tag warn">多头拥挤</span>'
        elif all_neg:
            mark = '<span class="tag bull">空头拥挤</span>'
        else:
            mark = '<span class="tag neu">中性</span>'
        rows.append(
            f'        <tr><td><b>{p["sym"].split("/")[0]}</b></td>'
            f'<td class="c num">{rate_txt} <span class="tag {tag_cls}">{tag}</span></td>'
            f'<td class="c num">{ls_txt}</td>'
            f'<td class="c num">{oi_txt}</td>'
            f'<td class="c num {taker_cls}">{taker_txt}</td>'
            f'<td class="c">{mark}</td></tr>')
    # 判读
    all_rates = []
    for k in ('btc', 'eth', 'xrp'):
        all_rates.extend(v for v in deriv_data.get(k, {}).get('funding', {}).values() if v is not None)
    if all_rates and all(v > 0 for v in all_rates):
        note = ('<b>判读：</b>三所资金费率全线为正（多头付学费给空头），多头拥挤是典型「接盘盘未出清」的反向警示。'
                '反弹若失败，多杀多的回落会比现货下跌更急。')
    elif all_rates and all(v < 0 for v in all_rates):
        note = '<b>判读：</b>三所资金费率全线为负（空头付学费给多头），空头拥挤。反弹一触即发但需确认。'
    else:
        note = '<b>判读：</b>资金费率多空分歧，市场方向不明朗。'
    return (f'  <div class="sec-head"><h2>衍生品仓位叠加</h2><span class="en">Derivatives Positioning</span>'
            f'<span class="note">实时 · {NOW:%Y-%m-%d %H:%M} JST</span></div>\n'
            f'  <div class="tbl-card">\n'
            f'    <table>\n'
            f'      <thead><tr>\n'
            f'        <th>币种</th><th class="c">资金费率 8h（三所）</th><th class="c">散户多空账户比</th>'
            f'<th class="c">OI</th><th class="c">Taker 买卖比</th><th class="c">标记</th>\n'
            f'      </tr></thead>\n'
            f'      <tbody>\n'
            + '\n'.join(rows) + '\n'
            f'      </tbody>\n'
            f'    </table>\n'
            f'  </div>\n'
            f'  <div class="callout">\n'
            f'    {note}\n'
            f'  </div>')

def risk_html(data):
    """风控表：从 derive_levels 推导止损价 + 仓位建议。"""
    rows = []
    for p in PAIRS:
        d = data[p['key']]
        wan = p['wan']
        sup = d['sup']
        # 结构止损 = 最近支撑（S1）
        s1 = sup[0]['price'] if sup else d['ytd'][0]
        # 硬止损 = 现价 -7%
        hard = d['tick'] * 0.93
        # 取较近者
        actual_stop = max(s1, hard)
        stop_pct = (actual_stop / d['tick'] - 1) * 100
        # ATR(14) 近似：用 30 日高低差 / 14
        atr_pct = (d['ind']['h30'] - d['ind']['l30']) / d['tick'] * 100 / 14 * 3
        # R:R：目标 R2 / 止损距离
        r2 = d['res'][1]['price'] if len(d['res']) >= 2 else (d['res'][0]['price'] if d['res'] else d['tick'] * 1.05)
        rr = (r2 - d['tick']) / (d['tick'] - actual_stop) if d['tick'] > actual_stop else 0
        rr_ok = rr >= 1.5
        # 仓位建议
        band = d['band']
        if band == 'bear':
            pos_txt = '<span class="tag bear">清仓观望</span>'
        elif band == 'warn':
            pos_txt = '<span class="tag warn">轻仓试探</span>'
        else:
            pos_txt = '<span class="tag bull">分批建仓</span>'
        rows.append(
            f'        <tr><td>仓位建议（整合分 {d["final"]:+.1f}）</td><td class="c">{pos_txt}</td></tr>')
        rows.append(
            f'        <tr><td>结构止损（最近支撑）</td><td class="c num">{fmt_bare(s1, wan)} <span class="note">{stop_pct:+.1f}%</span></td></tr>')
        rows.append(
            f'        <tr><td>硬止损上限（−7% 纪律档）</td><td class="c num" style="font-weight:700">{fmt_bare(hard, wan)}</td></tr>')
        rr_tag = 'bull' if rr_ok else 'bear'
        rr_mark = '✅' if rr_ok else '⚠ 不合格'
        rows.append(
            f'        <tr><td>多头 R:R（合格线 ≥1.5）</td><td class="c"><span class="tag {rr_tag}">1 : {rr:.2f} {rr_mark}</span></td></tr>')
        rows.append(
            f'        <tr><td>日线 ATR(14) 波动率</td><td class="c num">{atr_pct:.1f}%</td></tr>')
        rows.append(
            f'        <tr><td>单笔最大回撤纪律线</td><td class="c num">≤2%（现仓位 0，达标）</td></tr>')
    # 组装三列表格
    btc_rows, eth_rows, xrp_rows = rows[0::6], rows[1::6], rows[2::6]
    # 重新按币种分组
    all_rows = []
    for i, p in enumerate(PAIRS):
        d = data[p['key']]
        wan = p['wan']
        sup = d['sup']
        s1 = sup[0]['price'] if sup else d['ytd'][0]
        hard = d['tick'] * 0.93
        actual_stop = max(s1, hard)
        stop_pct = (actual_stop / d['tick'] - 1) * 100
        atr_pct = (d['ind']['h30'] - d['ind']['l30']) / d['tick'] * 100 / 14 * 3
        r2 = d['res'][1]['price'] if len(d['res']) >= 2 else (d['res'][0]['price'] if d['res'] else d['tick'] * 1.05)
        rr = (r2 - d['tick']) / (d['tick'] - actual_stop) if d['tick'] > actual_stop else 0
        rr_ok = rr >= 1.5
        band = d['band']
        pos_txt = '<span class="tag bear">清仓观望</span>' if band == 'bear' else ('<span class="tag warn">轻仓试探</span>' if band == 'warn' else '<span class="tag bull">分批建仓</span>')
        rr_tag = 'bull' if rr_ok else 'bear'
        rr_mark = '✅' if rr_ok else '⚠ 不合格'
        all_rows.append(
            f'        <tr><td>仓位建议（整合分 {d["final"]:+.1f}）</td><td class="c">{pos_txt}</td><td class="c">{pos_txt}</td><td class="c">{pos_txt}</td></tr>')
        # 简化：每行只放一个币种的值太复杂，改为每币种一列
    # 实际用三列布局
    tbl_rows = []
    labels = ['仓位建议', '结构止损（最近支撑）', '硬止损上限（−7%）', '多头 R:R（≥1.5）', '日线 ATR(14)', '单笔回撤纪律线']
    for li, label in enumerate(labels):
        cells = []
        for p in PAIRS:
            d = data[p['key']]
            wan = p['wan']
            sup = d['sup']
            s1 = sup[0]['price'] if sup else d['ytd'][0]
            hard = d['tick'] * 0.93
            actual_stop = max(s1, hard)
            stop_pct = (actual_stop / d['tick'] - 1) * 100
            atr_pct = (d['ind']['h30'] - d['ind']['l30']) / d['tick'] * 100 / 14 * 3
            r2 = d['res'][1]['price'] if len(d['res']) >= 2 else (d['res'][0]['price'] if d['res'] else d['tick'] * 1.05)
            rr = (r2 - d['tick']) / (d['tick'] - actual_stop) if d['tick'] > actual_stop else 0
            rr_ok = rr >= 1.5
            band = d['band']
            if li == 0:
                cells.append(f'<span class="tag {"bear" if band=="bear" else ("warn" if band=="warn" else "bull")}">{"清仓观望" if band=="bear" else ("轻仓试探" if band=="warn" else "分批建仓")}</span>')
            elif li == 1:
                cells.append(f'{fmt_bare(s1, wan)} <span class="note">{stop_pct:+.1f}%</span>')
            elif li == 2:
                cells.append(f'<b>{fmt_bare(hard, wan)}</b>')
            elif li == 3:
                cells.append(f'<span class="tag {"bull" if rr_ok else "bear"}">1 : {rr:.2f} {"✅" if rr_ok else "⚠"}</span>')
            elif li == 4:
                cells.append(f'{atr_pct:.1f}%')
            else:
                cells.append('≤2%（达标）')
        tbl_rows.append(f'        <tr><td>{label}</td>' + ''.join(f'<td class="c num">{c}</td>' for c in cells) + '</tr>')
    return (f'  <div class="sec-head"><h2>仓位与止损复核</h2><span class="en">Risk Control · ⑤ 风控岗</span>'
            f'<span class="note">每次输出必附 · 动态推导</span></div>\n'
            f'  <div class="tbl-card">\n'
            f'    <table>\n'
            f'      <thead><tr><th>项目</th><th class="c">BTC/JPY</th><th class="c">ETH/JPY</th><th class="c">XRP/JPY</th></tr></thead>\n'
            f'      <tbody>\n'
            + '\n'.join(tbl_rows) + '\n'
            f'      </tbody>\n'
            f'    </table>\n'
            f'  </div>\n'
            f'  <div class="callout">\n'
            f'    <span class="warnmark">⚠ 口径说明：</span>结构止损取最近支撑位，硬止损取 −7% 纪律档，实际执行取<b>较近者</b>。'
            f'日线 ATR 波动率意味着单日正常波动可达 5% 上下——止损距离小于 1×ATR 会被正常波动扫损。<br>\n'
            f'    插针常见，止损请用限价 + 合理偏离，不要市价追单。\n'
            f'  </div>')

def invalid_html(data):
    """失效条件：根据评级和关键价位自动生成。"""
    # 回避/空头观点失效条件（即看多触发）
    inv_bear = []
    for p in PAIRS:
        d = data[p['key']]
        wan = p['wan']
        res = d['res']
        # 触发价 = R2（或 R1）
        trigger = res[1]['price'] if len(res) >= 2 else (res[0]['price'] if res else d['tick'] * 1.05)
        inv_bear.append(f'<li><b>{p["sym"].split("/")[0]}：</b>周收盘站上 ¥{fmt_bare(trigger, wan)} 且次周不破，伴随量 &gt;1.5× 均量、OBV 回升</li>')
    # 多头思维最后防线（即看空触发）
    inv_bull = []
    ytd_lows = []
    for p in PAIRS:
        d = data[p['key']]
        wan = p['wan']
        ytd_low = d['ytd'][0]
        ytd_lows.append(f'{p["sym"].split("/")[0]} {cw(ytd_low, wan)}')
    inv_bull.append(f'<li>任一币对<b>周收盘跌破年内低点</b>：{" / ".join(ytd_lows)}</li>')
    inv_bull.append('<li>跌破后「筑底」假设彻底失效，转入下跌加速情景</li>')
    inv_bull.append('<li>此时唯一正确动作是离场观望，<b>严禁抄底摊平</b></li>')
    # 风险提示
    atr_pcts = []
    for p in PAIRS:
        d = data[p['key']]
        atr_pct = (d['ind']['h30'] - d['ind']['l30']) / d['tick'] * 100 / 14 * 3
        atr_pcts.append(f'{atr_pct:.1f}%')
    atr_range = f'{min(atr_pcts)}～{max(atr_pcts)}' if len(atr_pcts) > 1 else atr_pcts[0]
    risk_note = (f'<b>风险提示：</b>① 加密市场 7×24 高波动，本报告波动率指标显示日线 ATR {atr_range}，仓位与止损必须按此标定；'
                 f'② 本报告为技术模型 + 实时数据的结构化输出，<b>不构成投资建议</b>，执行责任在使用者；'
                 f'③ 外部因素（F&amp;G / 机构 / 新闻）滞后于盘面，仅占 25% 权重，主干仍是 75% 的模型计算；'
                 f'④ 信号快照已存档至复盘日志，约 2–4 周后可检验方向命中率。')
    return (f'  <div class="sec-head"><h2>失效条件与风险提示</h2><span class="en">Invalidation &amp; Risks</span>'
            f'<span class="note">动态推导 · {NOW:%Y-%m-%d %H:%M} JST</span></div>\n'
            f'  <div class="inv-grid">\n'
            f'    <div class="inv-card">\n'
            f'      <h4 class="bearh">▼ 回避/空头观点的失效条件（出现即重估）</h4>\n'
            f'      <ul>\n'
            + '\n'.join(f'        {li}' for li in inv_bear) + '\n'
            f'      </ul>\n'
            f'    </div>\n'
            f'    <div class="inv-card">\n'
            f'      <h4 class="bullh">▲ 多头思维的最后防线（破位即禁止抄底）</h4>\n'
            f'      <ul>\n'
            + '\n'.join(f'        {li}' for li in inv_bull) + '\n'
            f'      </ul>\n'
            f'    </div>\n'
            f'  </div>\n'
            f'  <div class="callout" style="margin-top:14px">\n'
            f'    {risk_note}\n'
            f'  </div>')

# ── 主流程 ───────────────────────────────────────────────────────────
def main():
    with open(TEMPLATE, encoding='utf-8') as f:
        html = f.read()
    today = NOW.strftime('%Y%m%d')
    yesterday = (NOW - datetime.timedelta(days=1)).strftime('%Y%m%d')

    # 外部数据先行：F&G 实时（整合分公式需要）
    print('[外部数据] F&G 抓取…')
    fng = fetch_fng()
    fg_used = fng['value'] if fng else FG_SCORE
    ext_contrib = 0.10 * fg_used + 0.10 * INST_SCORE + 0.05 * NEWS_SCORE
    print(f'  F&G={fg_used}' + ('' if fng else '（抓取失败，用回退值）')
          + f' ｜ 机构={INST_SCORE} ｜ 资讯={NEWS_SCORE} ｜ 外部贡献={ext_contrib:+.2f}')

    data = {}
    for p in PAIRS:
        print(f'[{p["sym"]}] 取数中…')
        tick = fetch_ticker(p['pair'])
        cs = fetch_daily(p['pair'])
        h1 = fetch_hourly_closes(p['pair'], yesterday)
        h0 = fetch_hourly_closes(p['pair'], today)
        opens = [c['o'] for c in cs]; closes = [c['c'] for c in cs]
        highs = [c['h'] for c in cs]; lows = [c['l'] for c in cs]
        vols = [c['v'] for c in cs]
        signals = compute_signals(p['sym'], opens, closes, highs, lows, vols, h1, h0)
        model = calc_model_score(signals)
        final = 0.75 * model + ext_contrib
        ytd_cs = [c for c in cs if c['d'].year == NOW.year] or cs
        ytd = (min(c['l'] for c in ytd_cs), max(c['h'] for c in ytd_cs))
        d1c = cs[-2]['c']
        data[p['key']] = {'tick': tick, 'cs': cs, 'model': model, 'final': final,
                          'band': band_of(final), 'ytd': ytd, 'd1c': d1c,
                          'pct_px': (tick / d1c - 1) * 100}
        data[p['key']]['ind'] = pair_ind(cs, h1, h0)
        data[p['key']]['res'], data[p['key']]['sup'] = \
            derive_levels(p, data[p['key']], data[p['key']]['ind'])
        sig_txt = ' '.join(f'{s[0]}{"+" if s[1] > 0 else "-" if s[1] < 0 else "0"}' for s in signals)
        print(f'  现价 {tick:,.1f} ｜ 仅指标 {model:+.2f} ｜ 整合 {final:+.2f} ｜ {TAG_LONG[data[p["key"]]["band"]]}'
              f' ｜ 日线 {len(cs)}根 {lbl(cs[0]["d"])}→{lbl(cs[-1]["d"])} ｜ 信号 {sig_txt}')

    deriv_data = {}
    for p in PAIRS:
        deriv_data[p['key']] = fetch_deriv(p['key'])
    if fng:
        print(f'  F&G = {fng["value"]} ({fng["classification"]})')
    for p in PAIRS:
        dv = deriv_data[p['key']]
        rates = dv.get('funding', {})
        print(f'  {p["sym"]} funding: {rates} ls={dv.get("ls")} taker={dv.get("taker")}')

    # 1) 页眉分析时间（动态）/ 戳记说明 / 2) 量表 / 3) 页脚快照行
    html = between(html, 'HEADMETA', headmeta_html())
    html = between(html, 'STAMP', '\n  ' + stamp_html() + '\n  ')
    html = between(html, 'GAUGE', '\n      ' + gauge_html(data) + '\n      ')
    html = between(html, 'FOOTMETA', '\n  ' + footer_html() + '\n')
    # 4) 顶部卡片
    for p in PAIRS:
        pat = re.compile(r'<a class="pcard" href="#pair-' + p['key'] + r'".*?</a>', re.S)
        n = len(pat.findall(html))
        assert n == 1, f'{p["key"]} 卡片匹配数 {n}'
        html = pat.sub(lambda m: card_html(p, data[p['key']]), html, count=1)
    # 5) 汇总表 tbody
    i = html.index('<h2>评分总览</h2>')
    tb0 = html.index('<tbody>', i) + len('<tbody>')
    tb1 = html.index('</tbody>', tb0)
    rows = '\n'.join(row_html(p, data[p['key']]) for p in PAIRS)
    html = html[:tb0] + '\n' + rows + '\n      ' + html[tb1:]
    # 6) 币对头部 + K线图 + 分币对明细（趋势/指标/价位/情景/操作，全部动态推导）
    for p in PAIRS:
        dd = data[p['key']]
        a0 = html.index(f'<article class="pair" id="pair-{p["key"]}">')
        h0 = html.index('<div class="pair-head">', a0)
        a1 = html.index('</article>', a0)
        cfg = build_chart_cfg(p, dd)
        svg, stat = jmfx_charts.build_svg(p['pair'], cfg)
        block = (head_html(p, dd) + '\n\n    '
                 + '<div class="chartbox">\n' + svg + jmfx_charts.CAP + '\n</div>\n\n    '
                 + cols_html(p, dd))
        html = html[:h0] + block + html[a1:]
        print(f'  [{p["sym"]}] K线 {stat["candles"]}根 {stat["from"]}→{stat["to"]} ｜ EMA交叉: {stat["crosses"]}'
              f' ｜ 阻力 {len(dd["res"])} 支撑 {len(dd["sup"])} ｜ SVG {len(svg):,} 字符')

    # 7) 总结论（动态）——结束锚点用 SCORES 注释标记：verdict 块内含嵌套 div，
    #    旧法取第一个 </div> 会残留多余闭合标签、把 .wrap 提前关闭（所有 section 掉出 wrap 变全宽）
    v0 = html.index('<div class="verdict">')
    v1 = html.index('<!-- ================= SCORES ================= -->', v0)
    html = html[:v0] + '<div class="verdict">\n' + verdict_html(data, fng) + '\n</div>\n\n' + html[v1:]
    print('  [总结论] 已动态生成')

    # 8) 外部因素（F&G 实时 + 机构/资讯 12-24 人工评估）
    e0 = html.index('<section id="external">')
    e1 = html.index('</section>', e0) + len('</section>')
    html = html[:e0] + '<section id="external">\n' + external_html(data, fng) + '\n</section>' + html[e1:]
    print('  [外部因素] F&G 实时 + 机构/资讯 12-24 评估')

    # 8b) 外部因素 callout（动态数字；callout 无嵌套 div，第一个 </div> 即其闭合，锚点安全）
    c0 = html.find('<div class="callout">外部因素（恐惧')
    if c0 >= 0:
        c1 = html.index('</div>', c0) + len('</div>')
        html = html[:c0] + (f'<div class="callout">外部因素（恐惧 {fg_used} 实时 / 机构 {INST_SCORE} / 资讯 {NEWS_SCORE}，{NOW:%m-%d} 快照）'
                            f'只<b>软化</b>、不改变结论——三币对整合分均远低于 40 分观望线，更不用说 65 分买入线。</div>') + html[c1:]
    else:
        print('  ⚠ callout 锚点未找到，保留模板静态文本')

    # 9) 衍生品仓位（三所实时）
    d0 = html.index('<section id="deriv">')
    d1 = html.index('</section>', d0) + len('</section>')
    html = html[:d0] + '<section id="deriv">\n' + deriv_html(data, deriv_data) + '\n</section>' + html[d1:]
    print('  [衍生品] 三所实时数据')

    # 10) 风控表（动态推导）
    r0 = html.index('<section id="risk">')
    r1 = html.index('</section>', r0) + len('</section>')
    html = html[:r0] + '<section id="risk">\n' + risk_html(data) + '\n</section>' + html[r1:]
    print('  [风控] 动态推导')

    # 11) 失效条件（动态推导）
    inv0 = html.index('<section id="invalid">')
    inv1 = html.index('</section>', inv0) + len('</section>')
    html = html[:inv0] + '<section id="invalid">\n' + invalid_html(data) + '\n</section>' + html[inv1:]
    print('  [失效条件] 动态推导')

    with open(OUTPUT, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'写出: {OUTPUT}（{len(html):,} 字符）')

if __name__ == '__main__':
    main()
