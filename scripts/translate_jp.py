# -*- coding: utf-8 -*-
"""jmfxhp 日文版页面生成器（jmfchp-jp）。

读取中文构建产物 jmfxhp/index.html，应用 jp_map.py 的翻译映射，
输出 jmfchp-jp/index.html。日文版是中文版的派生产物——同一数据管线、
同一构建流程，保证内容始终同步。

流程：
  1. 应用 REGEX_RULES（数字相邻的语序重排，如「841万遇阻」→「841万で失速」）
  2. 应用 MAP（最长优先替换）
  3. 结构修正（lang 属性、字体栈）
  4. 泄漏扫描：检测简体中文字符残留；有残留则不写出、exit 1
     （Actions 失败 → 线上保留上一版日文页，不会泄漏中文）
  5. 全部通过才原子写出 jmfchp-jp/index.html

用法：
  python scripts/build_jmfxhp.py      # 先构建中文版
  python scripts/translate_jp.py      # 再生成日文版
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

SRC = os.path.join(REPO, 'jmfxhp', 'index.html')
DST = os.path.join(REPO, 'jmfchp-jp', 'index.html')

# 简体中文字符检测集（日文不使用这些码位；误报人工复核）
SIMPLIFIED = set(
    '报评论风险测试验复业绩则规场块势价观时关说调证门头东车马鱼语错钟银铁软转轮边达远连进运还这过卖买仓单线缓紧张弹发对结'
    '际陆陈难设识诉读谈谢议护卫变亿阴阳积离顶踩压递冲购续异币种类态缠绕荡敛缩撑标准确认识绪样图范围经历史盘选择组机强减后较'
    '够两据无旧间题个挤为户绿涨红圆陷叉'
)
# 注：据/无/旧/间/题/显 等与日文共用或常见字仅作弱检测，命中时人工复核（示/表示 为日文标准汉字，不入检测集）


def main():
    try:
        from jp_map import MAP, REGEX_RULES
    except ImportError:
        print('ERROR: 找不到 scripts/jp_map.py')
        return 1

    if not os.path.exists(SRC):
        print(f'ERROR: 源文件不存在: {SRC}（先运行 build_jmfxhp.py）')
        return 1

    with open(SRC, encoding='utf-8') as f:
        html = f.read()
    orig_len = len(html)

    # 1) 语序重排
    n_regex = 0
    for pat, repl in REGEX_RULES:
        html, n = re.subn(pat, repl, html)
        n_regex += n

    # 2) 文本映射（最长优先）
    hits = 0
    zero = []
    for zh, ja in sorted(MAP, key=lambda p: -len(p[0])):
        if zh in html:
            hits += html.count(zh)
            html = html.replace(zh, ja)
        else:
            zero.append(zh)

    # 2.5) 语言切换块：中文页块 → 日文页块（整块置换，链接互换）
    LANGSW_RE = re.compile(r'<!-- LANGSW-START -->.*?<!-- LANGSW-END -->', re.S)
    JP_LANGSW = ('<!-- LANGSW-START -->\n'
                 '  <div class="langsw">\n'
                 '    <a href="../jmfxhp/" hreflang="zh-CN" lang="zh-CN">中文</a>\n'
                 '    <span class="on" lang="ja">日本語</span>\n'
                 '  </div>\n'
                 '<!-- LANGSW-END -->')
    html, n_sw = LANGSW_RE.subn(JP_LANGSW, html)
    if n_sw != 1:
        print(f'ERROR: LANGSW 块置换数异常: {n_sw}（应为 1）')
        return 1

    # 3) 结构修正确保（映射未覆盖时兜底）
    html = html.replace('<html lang="zh-CN">', '<html lang="ja">')
    html = html.replace('Microsoft YaHei', 'Yu Gothic')
    html = html.replace('PingFang SC', 'Hiragino Kaku Gothic ProN')

    # 4) 泄漏扫描
    leaks = {}
    for i, ch in enumerate(html):
        if ch in SIMPLIFIED:
            ctx = html[max(0, i - 30):i + 30].replace('\n', ' ')
            leaks.setdefault(ch, []).append(ctx)

    print(f'源文件: {orig_len:,} 字符')
    print(f'REGEX 重排: {n_regex} 处')
    print(f'MAP 命中: {hits} 处（{len(MAP) - len(zero)}/{len(MAP)} 条目）')
    if zero:
        print(f'未命中条目（{len(zero)}，可能已过时）:')
        for z in zero[:20]:
            print(f'  - {z[:60]}')
        if len(zero) > 20:
            print(f'  ... 其余 {len(zero) - 20} 条')

    if '<html lang="zh-CN">' in html:
        print('ERROR: <html> lang 属性仍为 zh-CN')
        return 1

    if leaks:
        print(f'\nERROR: 检测到简体中文字符残留（{sum(len(v) for v in leaks.values())} 处，{len(leaks)} 种）:')
        for ch, ctxs in sorted(leaks.items(), key=lambda kv: -len(kv[1])):
            print(f'  「{ch}」×{len(ctxs)}:')
            for c in ctxs[:5]:
                print(f'    …{c}…')
        print('\n不写出文件。请补充 jp_map.py 映射后重试。')
        return 1

    # 5) 原子写出
    os.makedirs(os.path.dirname(DST), exist_ok=True)
    tmp = DST + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(html)
    os.replace(tmp, DST)
    print(f'\nOK: 写出 {DST}（{len(html):,} 字符），无中文泄漏。')
    return 0


if __name__ == '__main__':
    sys.exit(main())