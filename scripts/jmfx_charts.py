# -*- coding: utf-8 -*-
"""为 jmfxhp 月度报告生成K线+多路线演进 SVG 图。
数据：bitbank 日线（当年，不足260根时并入上一年；取最近120根）。
路线：12-19 情景种子（绝对价），按现价等比平移，保持「路径起点=现价」。
零第三方依赖（仅标准库）；供 GitHub Actions 数据层刷新调用。"""
import datetime, math, io, sys, json, os, time, urllib.request

sys.stdout.reconfigure(encoding='utf-8')

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'jmfxhp', 'index.html')
N_HIST = 120          # 历史K线根数
N_PROJ = 26           # 推演跨度（交易日）
VW, VH = 1040, 470    # viewBox
X0, X1 = 12, 920      # 绘图区
Y0, Y1 = 16, 356      # 价格区
VY0, VY1 = 374, 430   # 成交量区
XLABEL_Y = 448

C_UP, C_DN = '#2ebd85', '#f0616d'          # 绿涨红跌（国际惯例）
C_BASE, C_BULL, C_BEAR = '#93a0b8', '#2ebd85', '#f0616d'
C_GRID, C_SOFT = '#1a2436', '#223047'
C_MUTED, C_FAINT, C_GOLD = '#93a0b8', '#7d8ca6', '#e8b339'
C_EMA9, C_EMA26 = '#6aa2ff', '#c77dff'   # EMA 快/慢线（蓝/紫，与现有色不冲突）
C_BG2 = '#0d1422'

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

def _parse_bars(d):
    rows = []
    for item in d['candlestick']:
        ohlcv = item['ohlcv'] if isinstance(item, dict) else item
        for c in ohlcv:
            o, h, l, cl, v, ts = (float(x) for x in c)
            rows.append((int(ts), {'o': o, 'h': h, 'l': l, 'c': cl, 'v': v,
                         'd': datetime.datetime.fromtimestamp(ts / 1000,
                                                   tz=datetime.timezone(datetime.timedelta(hours=9)))}))
    return rows

def fetch_daily(pair):
    """日线：当年为主，不足260根时并入上一年（跨年/MA200 安全）；按 ts 去重排序。"""
    year = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).year
    rows = {}
    try:
        rows.update(dict(_parse_bars(http_json(f'https://public.bitbank.cc/{pair}/candlestick/1day/{year}')['data'])))
    except Exception as e:
        raise RuntimeError(f'{pair}: 日线取数失败 ({e})')
    if len(rows) < 260:
        try:
            for ts, bar in _parse_bars(http_json(f'https://public.bitbank.cc/{pair}/candlestick/1day/{year - 1}')['data']):
                rows.setdefault(ts, bar)
        except Exception as e:
            print(f'  warn: 上一年日线取数失败 {pair}: {e}')
    if not rows:
        raise RuntimeError(f'{pair}: 无任何日线数据')
    return [rows[k] for k in sorted(rows)]

def fmt(v):
    if v >= 10000: return f'{v:,.0f}'
    if v >= 100:
        s = f'{v:,.1f}'
        return s[:-2] if s.endswith('.0') else s
    return f'{v:,.2f}'

def nice_step(rng, target=6):
    raw = rng / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw / mag <= m: return m * mag
    return 10 * mag

def ema_series(vals, period):
    """EMA：前 period 根用 SMA 种子；前 period-1 根为 None。"""
    out = [None] * len(vals)
    if len(vals) < period:
        return out
    k = 2.0 / (period + 1)
    out[period - 1] = sum(vals[:period]) / period
    for i in range(period, len(vals)):
        out[i] = vals[i] * k + out[i - 1] * (1 - k)
    return out

# ---------------- 每币对配置 ----------------
PAIRS = {
 'btc_jpy': {
  'name': 'BTC/JPY',
  'levels': [
    (7816250, 'R1 782万 云下沿', False),
    (8330000, 'R2 825–841万 ★多空分界', True),
    (6900000, 'S1 690万 本周低', False),
    (6585001, 'S2 658.5万 ★年内低', True)],
  'routes': [
    ('base', '基准', C_BASE, '6 4',
     [(0,7605278),(3,7880000),(6,8200000),(9,8380000),(12,7950000),(15,7350000),(18,6980000),(21,7200000),(26,7100000)],
     (9, 8380000, '841万遇阻', -9), '基准 ~710万'),
    ('bull', '利多', C_BULL, '2 4',
     [(0,7605278),(4,8050000),(8,8430000),(11,8560000),(15,8950000),(19,9300000),(26,9550000)],
     (15, 8950000, '放量站上841万', -9), '利多 ~955万'),
    ('bear', '利空', C_BEAR, '10 4',
     [(0,7605278),(4,7280000),(7,6980000),(10,6700000),(13,6585001),(16,6450000),(20,6260000),(26,6050000)],
     (16, 6450000, '658.5万破位', 17), '利空 ~605万')],
 },
 'eth_jpy': {
  'name': 'ETH/JPY',
  'levels': [
    (269263, 'R1 26.9万 布林上轨', False),
    (293900, 'R2 29.4万 ★云顶/30日高', True),
    (235400, 'S1 23.5–23.7万 云下沿', False),
    (229006, 'S2 22.9万', False),
    (200756, 'S3 20.1万 ★年内低', True)],
  'routes': [
    ('base', '基准', C_BASE, '6 4',
     [(0,251773),(4,261000),(7,267500),(10,269000),(13,258000),(16,245000),(19,237500),(22,246000),(26,252000)],
     (10, 269000, '26.9万遇阻', -9), '基准 ~25.2万'),
    ('bull', '利多', C_BULL, '2 4',
     [(0,251773),(5,264000),(9,280000),(12,294500),(15,305000),(19,318000),(26,335000)],
     (12, 294500, '突破云顶29.4万', -9), '利多 ~33.5万'),
    ('bear', '利空', C_BEAR, '10 4',
     [(0,251773),(4,244000),(7,237000),(10,233000),(13,229000),(16,221000),(20,209000),(26,201500)],
     (7, 237000, '云底失守', 15), '利空 ~20.2万')],
 },
 'xrp_jpy': {
  'name': 'XRP/JPY',
  'levels': [
    (134.5, 'R2 134–135 ★右侧触发', True),
    (121.5, 'S1 121–122', False),
    (110.0, 'S2 110 ★年内低', True),
    (104.0, 'S3 104 结构止损', False)],
  'routes': [
    ('base', '基准', C_BASE, '6 4',
     [(0,128.3),(3,132),(6,134.8),(9,131),(12,126.5),(15,122.5),(18,121.2),(21,125),(26,124)],
     (6, 134.8, '135受阻', -9), '基准 ~124'),
    ('bull', '利多', C_BULL, '2 4',
     [(0,128.3),(4,133),(7,136.5),(10,142),(14,149),(18,154),(26,158)],
     (10, 142, '站上135', -9), '利多 ~158'),
    ('bear', '利空', C_BEAR, '10 4',
     [(0,128.3),(3,124.5),(6,121.2),(9,118),(12,114),(15,110),(19,106.5),(26,104)],
     (9, 118, '110决战', -9), '利空 ~104')],
 },
}

def build_svg(pair_key, cfg):
    full = fetch_daily(pair_key)
    closes_full = [c['c'] for c in full]
    e9_full, e26_full = ema_series(closes_full, 9), ema_series(closes_full, 26)
    cs = full[-N_HIST:]
    e9, e26 = e9_full[-N_HIST:], e26_full[-N_HIST:]
    n = len(cs)
    last = cs[-1]
    # 情景路线=12-19种子（绝对价）；按 现价/种子锚点 等比平移，保持路径起点=现价
    import copy
    routes = []
    for r in copy.deepcopy(cfg['routes']):
        scale0 = last['c'] / r[4][0][1]
        pts = [(o, p * scale0) for o, p in r[4]]
        annot = (r[5][0], r[5][1] * scale0, r[5][2], r[5][3])
        routes.append((r[0], r[1], r[2], r[3], pts, annot, r[6]))
    total_slots = n + N_PROJ
    slot = (X1 - X0) / total_slots
    def xc(i): return X0 + i * slot + slot / 2
    # Y 范围：K线 + 路线 + 关键位
    allv = [c['l'] for c in cs] + [c['h'] for c in cs]
    for r in routes:
        allv += [p for _, p in r[4]]
    for lv, _, _ in cfg['levels']:
        allv.append(lv)
    ymin, ymax = min(allv) * 0.995, max(allv) * 1.005
    def yc(v): return Y1 - (v - ymin) * (Y1 - Y0) / (ymax - ymin)
    step = nice_step(ymax - ymin)
    s = io.StringIO()
    W = s.write
    W(f'<svg viewBox="0 0 {VW} {VH}" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif" role="img" aria-label="{cfg["name"]} 日K线、EMA9/26与演进路线">\n')
    # ---- 网格与价格标签 ----
    g0 = math.ceil(ymin / step) * step
    v = g0
    while v <= ymax:
        yy = yc(v)
        if Y0 <= yy <= Y1:
            W(f'<line x1="{X0}" y1="{yy:.1f}" x2="{X1}" y2="{yy:.1f}" stroke="{C_GRID}" stroke-width="1"/>\n')
            W(f'<text x="{X0+5}" y="{yy-3:.1f}" font-size="9.5" fill="{C_FAINT}" font-family="Cascadia Code, Consolas, monospace">{fmt(v)}</text>\n')
        v += step
    # ---- 月份网格 ----
    for i in range(1, n):
        if cs[i]['d'].month != cs[i-1]['d'].month:
            xx = xc(i)
            W(f'<line x1="{xx:.1f}" y1="{Y0}" x2="{xx:.1f}" y2="{VY1}" stroke="{C_GRID}" stroke-width="1" stroke-dasharray="2 4"/>\n')
            W(f'<text x="{xx:.1f}" y="{XLABEL_Y}" font-size="10" fill="{C_FAINT}" text-anchor="middle">{cs[i]["d"].month}月</text>\n')
    # ---- 推演区 ----
    px = xc(n - 1) + slot / 2
    W(f'<rect x="{px:.1f}" y="{Y0}" width="{X1-px:.1f}" height="{VY1-Y0}" fill="{C_GOLD}" opacity="0.035"/>\n')
    W(f'<line x1="{px:.1f}" y1="{Y0}" x2="{px:.1f}" y2="{VY1}" stroke="{C_SOFT}" stroke-width="1"/>\n')
    W(f'<text x="{px+5:.1f}" y="{Y0+12}" font-size="9.5" fill="{C_FAINT}">未来1个月 · 演进路径（情景推演）</text>\n')
    # ---- 关键价位线（标签并入路线后的统一防碰撞布局：垫背景、避让、z序居上）----
    lv_labels = []
    for lv, label, key in cfg['levels']:
        if not (ymin <= lv <= ymax): continue
        yy = yc(lv)
        col = 'rgba(232,179,57,.55)' if key else 'rgba(147,160,184,.30)'
        W(f'<line x1="{X0}" y1="{yy:.1f}" x2="{X1}" y2="{yy:.1f}" stroke="{col}" stroke-width="1" stroke-dasharray="5 4"/>\n')
        lv_labels.append([yy + 11, label, key])
    # ---- K线 ----
    bw = max(2.6, slot * 0.62)
    for i, c in enumerate(cs):
        xx = xc(i)
        up = c['c'] >= c['o']
        col = C_UP if up else C_DN
        W(f'<line x1="{xx:.1f}" y1="{yc(c["h"]):.1f}" x2="{xx:.1f}" y2="{yc(c["l"]):.1f}" stroke="{col}" stroke-width="1"/>\n')
        top, bot = yc(max(c['o'], c['c'])), yc(min(c['o'], c['c']))
        hgt = max(1.0, bot - top)
        W(f'<rect x="{xx-bw/2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{hgt:.1f}" fill="{col}"/>\n')
    # ---- EMA 9/26 双线 + 金叉/死叉标记 ----
    def ema_poly(vals, col):
        pts = [f'{xc(i):.1f},{yc(v):.1f}' for i, v in enumerate(vals) if v is not None]
        if len(pts) >= 2:
            W(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" '
              f'stroke-width="1.4" opacity="0.92" stroke-linejoin="round" stroke-linecap="round"/>')
    ema_poly(e9, C_EMA9)
    ema_poly(e26, C_EMA26)
    crosses = []
    for i in range(1, n):
        if e9[i - 1] is None or e26[i - 1] is None or e9[i] is None or e26[i] is None:
            continue
        d0, d1 = e9[i - 1] - e26[i - 1], e9[i] - e26[i]
        if d0 <= 0 < d1:
            crosses.append(('金叉', i))
            xx, yy = xc(i), yc(e26[i])
            W(f'<path d="M {xx-3.5:.1f} {yy+7.5:.1f} L {xx+3.5:.1f} {yy+7.5:.1f} L {xx:.1f} {yy+1.5:.1f} Z" '
              f'fill="{C_UP}" stroke="{C_BG2}" stroke-width="0.8"/>')
        elif d0 >= 0 > d1:
            crosses.append(('死叉', i))
            xx, yy = xc(i), yc(e26[i])
            W(f'<path d="M {xx-3.5:.1f} {yy-7.5:.1f} L {xx+3.5:.1f} {yy-7.5:.1f} L {xx:.1f} {yy-1.5:.1f} Z" '
              f'fill="{C_DN}" stroke="{C_BG2}" stroke-width="0.8"/>')
    # ---- 年内低点标注 ----
    li = min(range(n), key=lambda i: cs[i]['l'])
    d = cs[li]['d']
    lab = f"年内低 {fmt(cs[li]['l'])} · {d.month}/{d.day}"
    W(f'<text x="{xc(li):.1f}" y="{yc(cs[li]["l"])-7:.1f}" font-size="9.5" fill="{C_GOLD}" text-anchor="middle" font-weight="700">{lab}</text>\n')
    # ---- 现价虚线（延伸到推演区）----
    ylast = yc(last['c'])
    W(f'<line x1="{xc(n-1):.1f}" y1="{ylast:.1f}" x2="{X1}" y2="{ylast:.1f}" stroke="{C_FAINT}" stroke-width="1" stroke-dasharray="1 3"/>\n')
    # ---- 成交量 ----
    vmax = max(c['v'] for c in cs)
    for i, c in enumerate(cs):
        xx = xc(i)
        up = c['c'] >= c['o']
        col = C_UP if up else C_DN
        vh = max(0.8, (c['v'] / vmax) * (VY1 - VY0))
        W(f'<rect x="{xx-bw/2:.1f}" y="{VY1-vh:.1f}" width="{bw:.1f}" height="{vh:.1f}" fill="{col}" opacity="0.38"/>\n')
    # 20日均量线
    pts20 = []
    for i in range(n):
        j0 = max(0, i - 19)
        av = sum(c['v'] for c in cs[j0:i+1]) / (i - j0 + 1)
        pts20.append(f'{xc(i):.1f},{VY1 - (av/vmax)*(VY1-VY0):.1f}')
    W(f'<polyline points="{" ".join(pts20)}" fill="none" stroke="{C_MUTED}" stroke-width="1" opacity="0.55"/>\n')
    W(f'<text x="{X0+5}" y="{VY0+2}" font-size="9" fill="{C_FAINT}">成交量（灰线=20日均量）</text>\n')
    # ---- 演进路线（先画线；注释与价位标签进入统一布局避让后再绘制）----
    ann_raw = []
    for _, rname, col, dash, pts, annot, endlab in routes:
        pl = ' '.join(f'{xc(n-1+o):.1f},{yc(p):.1f}' for o, p in pts)
        W(f'<polyline points="{pl}" fill="none" stroke="{col}" stroke-width="2.2" stroke-dasharray="{dash}" stroke-linejoin="round" stroke-linecap="round"/>\n')
        xe, ye = xc(n-1+pts[-1][0]), yc(pts[-1][1])
        W(f'<circle cx="{xe:.1f}" cy="{ye:.1f}" r="3.2" fill="{col}" stroke="{C_BG2}" stroke-width="1.5"/>\n')
        ao, ap, atext, ady = annot
        ann_raw.append((xc(n-1+ao), yc(ap) + ady, atext, col))

    # ---- 右侧文字统一防碰撞：区标题(固定障碍) + 路线注释 + 关键价位标签 ----
    def txt_w(t, fs):
        return sum(fs if ord(ch) > 0x2E80 else fs * 0.6 for ch in t)
    title_txt = '未来1个月 · 演进路径（情景推演）'
    fixeds = [(Y0 + 12, px + 5, px + 5 + txt_w(title_txt, 9.5) + 4)]
    items = []
    for ax, ay, atext, acol in ann_raw:
        aw = txt_w(atext, 9.5)
        items.append([ay, ax - aw / 2, ax + aw / 2, atext, acol, 'ann'])
    for yy0, label, key in lv_labels:
        lw = txt_w(label, 9.5) + 10
        items.append([yy0, X1 - 4 - lw, X1 - 4, label, C_GOLD if key else C_MUTED, 'label'])
    items.sort(key=lambda it: it[0])
    placed = list(fixeds)
    for it in items:  # 贪心下推：x 重叠且 y 距 <13 → 推到其下方
        y = it[0]
        moved = True
        while moved:
            moved = False
            for py, px0, px1 in placed:
                if it[1] < px1 - 2 and px0 + 2 < it[2] and y - py < 13:
                    y = py + 13
                    moved = True
        it[0] = y
        placed.append((it[0], it[1], it[2]))
    # 防底部溢出：自底向上回压（x 重叠对保持 13px；不越过固定障碍下方 13px）
    finalized = []
    for it in sorted(items, key=lambda x: -x[0]):
        y = it[0]
        for fy, fx0, fx1 in finalized:
            if it[1] < fx1 - 2 and fx0 + 2 < it[2]:
                y = min(y, fy - 13)
        for fy, fx0, fx1 in fixeds:
            if it[1] < fx1 - 2 and fx0 + 2 < it[2]:
                y = max(y, fy + 13)
        it[0] = max(y, Y0 + 8)
        finalized.append((it[0], it[1], it[2]))
    # 绘制：注释在前（无垫），价位标签在后（垫背景、居上）
    for it in items:
        if it[5] == 'ann':
            W(f'<text x="{(it[1] + it[2]) / 2:.1f}" y="{it[0]:.1f}" font-size="9.5" fill="{it[4]}" text-anchor="middle" font-weight="700">{it[3]}</text>\n')
    for it in items:
        if it[5] == 'label':
            lw = it[2] - it[1]
            W(f'<rect x="{it[1]:.1f}" y="{it[0] - 9.5:.1f}" width="{lw:.0f}" height="14" rx="2.5" fill="{C_BG2}" opacity="0.88"/>\n')
            W(f'<text x="{it[2]:.1f}" y="{it[0] + 1.5:.1f}" font-size="9.5" fill="{it[4]}" text-anchor="end" font-weight="{"700" if it[4] == C_GOLD else "400"}">{it[3]}</text>\n')
    # ---- 右槽标签（现价 + 三路线终点），垂直分离 ----
    labels = [(ylast, f'现价 {fmt(last["c"])}', C_MUTED)]
    for _, rname, col, dash, pts, annot, endlab in routes:
        labels.append((yc(pts[-1][1]), endlab, col))
    labels.sort(key=lambda t: t[0])
    for i in range(1, len(labels)):
        if labels[i][0] - labels[i-1][0] < 15:
            labels[i] = (labels[i-1][0] + 15, labels[i][1], labels[i][2])
    for yy, text, col in labels:
        yy = min(max(yy, 14), VH - 26)
        wpx = sum(10 if ord(ch) > 0x2E80 else 5.9 for ch in text) + 12
        W(f'<rect x="924" y="{yy-9:.1f}" width="{wpx:.0f}" height="16" rx="3" fill="{C_BG2}" opacity="0.92"/>\n')
        W(f'<text x="930" y="{yy+3:.1f}" font-size="10" fill="{col}" font-weight="700">{text}</text>\n')
    W('</svg>\n')
    cross_txt = ','.join(f'{t}@{cs[i]["d"].month}/{cs[i]["d"].day}' for t, i in crosses)
    stat = {'pair': cfg['name'], 'candles': n, 'from': str(cs[0]['d'].date()), 'to': str(cs[-1]['d'].date()),
            'ymin': round(ymin), 'ymax': round(ymax), 'last': last['c'], 'crosses': cross_txt or '无'}
    return s.getvalue(), stat

CAP = ('<div class="chartcap">'
 '<span class="lg"><b>K线</b> 绿涨红跌 · 日线</span>'
 '<span class="lg"><span class="swl" style="border-color:#6aa2ff"></span>EMA9</span>'
 '<span class="lg"><span class="swl" style="border-color:#c77dff"></span>EMA26</span>'
 '<span class="lg"><span style="color:#2ebd85">▲</span>金叉 <span style="color:#f0616d">▼</span>死叉</span>'
 '<span class="lg"><span class="swl" style="border-color:#93a0b8"></span>基准路径</span>'
 '<span class="lg"><span class="swl" style="border-color:#2ebd85"></span>利多路径</span>'
 '<span class="lg"><span class="swl" style="border-color:#f0616d"></span>利空路径</span>'
 '<span class="lg">★=多空分界 / 年内低点</span>'
 '<span class="lg">路径起点=现价、跨度≈26个交易日；<b>情景推演，非预测</b></span>'
 '</div>')

def main():
    import re
    html = open(HTML_PATH, encoding='utf-8').read()
    # 幂等：先剥离旧图表块
    html, n_stripped = re.subn(r'<div class="chartbox">.*?\n</div>\n\n    ', '', html, flags=re.S)
    print(f'剥离旧图表块: {n_stripped}')
    marker = '<article class="pair">'
    parts = html.split(marker)
    assert len(parts) == 4, f'article 块数异常: {len(parts)-1}'
    out = parts[0]
    for i, key in enumerate(['btc_jpy', 'eth_jpy', 'xrp_jpy']):
        svg, stat = build_svg(key, PAIRS[key])
        bundle = '<div class="chartbox">\n' + svg + CAP + '\n</div>\n\n    '
        block = parts[i+1]
        assert '<div class="cols">' in block
        block = block.replace('<div class="cols">', bundle + '<div class="cols">', 1)
        out += marker + block
        print(f"[{stat['pair']}] {stat['candles']}根 {stat['from']}→{stat['to']} 现价{stat['last']:,} Y范围 {stat['ymin']:,}–{stat['ymax']:,} SVG {len(svg):,}字符")
    open(HTML_PATH, 'w', encoding='utf-8').write(out)
    print('注入完成:', HTML_PATH, f'{len(out):,} 字符')

if __name__ == '__main__':
    main()
