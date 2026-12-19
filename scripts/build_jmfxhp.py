# -*- coding: utf-8 -*-
"""
jmfxhp 报告数据层自动刷新（GitHub Actions 入口）
=================================================
读取 jmfxhp/_template.html → 抓取 bitbank 公开行情 → 按 jmfxhp 框架计算指标/评分
→ 渲染数据区（顶部卡片 / 量表圆点 / 汇总表 / 币对头部 / K线图 / 时间戳 / 页脚快照行）
→ 写出 jmfxhp/index.html。

自动刷新：价格、顶部三卡、前两日收盘及涨跌色、最近3日方向箭头、模型分/整合分、
建议标签、量表圆点、币对头部（价格/年内区间/评分盒）、K线图（蜡烛+量+情景路线）。
保留快照（2026-12-19 人工分析）：总结论、外部因素、衍生品仓位、指标矩阵、
关键价位、情景推演、操作建议、风控表、失效条件。

外部因子分（贪婪恐惧 26 / 机构 56 / 资讯 49）冻结为 12-19 人工评估值；
整合分 = 0.75 × 模型分 + 10.65。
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

# ── 外部因子快照（2026-12-19 人工评估，冻结不自动更新）──────────────
FG_SCORE, INST_SCORE, NEWS_SCORE = 26, 56, 49
EXT_CONTRIB = 0.10 * FG_SCORE + 0.10 * INST_SCORE + 0.05 * NEWS_SCORE  # = 10.65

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
            f'｜ 叙事分析快照 <b>2026-12-19 13:30 JST</b>')

def stamp_html():
    return ('  <div class="meta" style="margin-top:8px;font-size:11.5px">🔄 价格 / 顶部卡片 / K线 / 评分 / 方向箭头为每 2 小时自动刷新的数据；'
            '指标矩阵 / 关键价位 / 情景推演 / 操作建议为 <b>2026-12-19</b> 人工分析快照，不随刷新变动</div>')

def footer_html():
    return (f'  <b>数据快照：</b>叙事分析 2026-12-19 13:28–13:30 JST ｜ 数据层（价格 / K线 / 评分 / 方向）'
            f'自动刷新至 {NOW:%Y-%m-%d %H:%M} JST ｜ 价格以 bitbank.cc 官方价为唯一准绳<br>')

def between(html, name, new_body):
    s = f'<!-- DATA:{name} -->'
    e = f'<!-- /DATA:{name} -->'
    i = html.index(s) + len(s)
    j = html.index(e)
    assert j > i, f'{name} 标记顺序异常'
    return html[:i] + new_body + html[j:]

# ── 主流程 ───────────────────────────────────────────────────────────
def main():
    with open(TEMPLATE, encoding='utf-8') as f:
        html = f.read()
    today = NOW.strftime('%Y%m%d')
    yesterday = (NOW - datetime.timedelta(days=1)).strftime('%Y%m%d')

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
        final = 0.75 * model + EXT_CONTRIB
        ytd_cs = [c for c in cs if c['d'].year == NOW.year] or cs
        ytd = (min(c['l'] for c in ytd_cs), max(c['h'] for c in ytd_cs))
        d1c = cs[-2]['c']
        data[p['key']] = {'tick': tick, 'cs': cs, 'model': model, 'final': final,
                          'band': band_of(final), 'ytd': ytd, 'd1c': d1c,
                          'pct_px': (tick / d1c - 1) * 100}
        sig_txt = ' '.join(f'{s[0]}{"+" if s[1] > 0 else "-" if s[1] < 0 else "0"}' for s in signals)
        print(f'  现价 {tick:,.1f} ｜ 仅指标 {model:+.2f} ｜ 整合 {final:+.2f} ｜ {TAG_LONG[data[p["key"]]["band"]]}'
              f' ｜ 日线 {len(cs)}根 {lbl(cs[0]["d"])}→{lbl(cs[-1]["d"])} ｜ 信号 {sig_txt}')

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
    # 6) 币对头部 + K线图
    for p in PAIRS:
        a0 = html.index(f'<article class="pair" id="pair-{p["key"]}">')
        h0 = html.index('<div class="pair-head">', a0)
        c0 = html.index('<div class="chartbox">', h0)
        l0 = html.index('<div class="cols">', c0)
        svg, stat = jmfx_charts.build_svg(p['pair'], jmfx_charts.PAIRS[p['pair']])
        block = (head_html(p, data[p['key']]) + '\n\n    '
                 + '<div class="chartbox">\n' + svg + jmfx_charts.CAP + '\n</div>\n\n    ')
        html = html[:h0] + block + html[l0:]
        print(f'  [{p["sym"]}] K线 {stat["candles"]}根 {stat["from"]}→{stat["to"]} ｜ EMA交叉: {stat["crosses"]} ｜ SVG {len(svg):,} 字符')

    with open(OUTPUT, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'写出: {OUTPUT}（{len(html):,} 字符）')

if __name__ == '__main__':
    main()
