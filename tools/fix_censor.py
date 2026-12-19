"""修正库里 nfo 的 {censor} 反向问题

背景：`get_info_dic()` 早期把 {censor} 的索引写反了（`[1 if info.uncensored else 0]`），
无码片被写成「有码」、中字片被写成「无码」。代码已修（`censor_text()`），但旧 nfo 不会自己变。

判定规则（与 javsp 的 censor_text 一致）：
    番号带 -U / -UC  →  无码
    番号带 -C        →  有码
    其它             →  不改（可能是站点判断的，不猜）

只改 tag/genre 里的这三个词，不联网、不动视频、不动其它字段。
默认预览，加 --apply 才写回。

用法：
    python tools/fix_censor.py "D:\\JAV"
    python tools/fix_censor.py "D:\\JAV" --apply
"""
import argparse
import os
import re
import sys

import lxml.etree as ET

# nfo 里表示打码情况的三个词（来自 summarizer.censor_options_representation）
CENSOR_WORDS = ('无码', '有码', '打码情况未知')
UNCENSORED = '无码'
CENSORED = '有码'

_NUM_IN_DIR = re.compile(r'\[([^\]]+)\]')


def expected_censor(dirname: str):
    """根据目录名里的番号后缀判断应有的打码标记，判断不出则返回 None"""
    m = _NUM_IN_DIR.search(dirname)
    if not m:
        return None
    num = m.group(1).upper()
    if num.endswith('-UC') or num.endswith('-U'):
        return UNCENSORED
    if num.endswith('-C'):
        return CENSORED
    return None


def plan_fix(nfo_path: str, dirname: str):
    """算出这个 nfo 需要怎么改，返回 (是否需改, 修改说明)"""
    want = expected_censor(dirname)
    if want is None:
        return False, None

    try:
        root = ET.parse(nfo_path).getroot()
    except ET.XMLSyntaxError:
        return False, None

    # 只修"明确写反"的情况：
    #   -U/-UC 目录写着「有码」→ 改「无码」
    #   -C     目录写着「无码」→ 改「有码」
    # 「打码情况未知」不动：它表示站点没给出判断，与 -C（中字）、-U（无码流出）
    # 是两回事，强行改成具体值等于编造数据。
    wrong = CENSORED if want == UNCENSORED else UNCENSORED
    changes = []
    for tag_name in ('tag', 'genre'):
        for el in root.findall(tag_name):
            if (el.text or '').strip() == wrong:
                changes.append((tag_name, wrong, want))
    return bool(changes), changes


def collect(root_dir: str):
    """遍历库，返回 [(nfo路径, 修改列表)]"""
    hits = []
    for actress in sorted(os.listdir(root_dir)):
        apath = os.path.join(root_dir, actress)
        if not os.path.isdir(apath):
            continue
        for movie in sorted(os.listdir(apath)):
            spath = os.path.join(apath, movie)
            if not os.path.isdir(spath):
                continue
            nfo = os.path.join(spath, 'movie.nfo')
            if not os.path.isfile(nfo):
                continue
            need, changes = plan_fix(nfo, movie)
            if need:
                hits.append((nfo, changes, movie))
    return hits


def apply_fix(nfo_path: str, changes):
    """把修改写回文件，写前留 .bak"""
    tree = ET.parse(nfo_path)
    root = tree.getroot()
    want = changes[0][2]

    for tag_name, _old, _new in changes:
        for el in root.findall(tag_name):
            text = (el.text or '').strip()
            if text in CENSOR_WORDS and text != want:
                el.text = want

    backup = nfo_path + '.bak'
    if not os.path.exists(backup):
        with open(nfo_path, 'rb') as src, open(backup, 'wb') as dst:
            dst.write(src.read())

    tmp = nfo_path + '.tmp'
    tree.write(tmp, encoding='utf-8', xml_declaration=True, pretty_print=True)
    os.replace(tmp, nfo_path)


def main():
    ap = argparse.ArgumentParser(description='修正 nfo 里打码标记写反的问题')
    ap.add_argument('root', help='库根目录，例如 D:\\JAV')
    ap.add_argument('--apply', action='store_true', help='真正写回（默认只预览）')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1

    hits = collect(args.root)
    print('库: %s' % args.root)
    print('需要修正的 nfo: %d 个\n' % len(hits))
    if not hits:
        print('没有需要处理的文件。')
        return 0

    from collections import Counter
    kind = Counter()
    for _nfo, changes, _name in hits:
        for tag_name, _old, _new in changes:
            kind['%s: %s→%s' % (tag_name, _old, _new)] += 1
    for k, v in kind.most_common():
        print('  %-24s %d 处' % (k, v))

    print('\n样例（前 5 个）:')
    for nfo, changes, name in hits[:5]:
        print('  %s' % name[:56])
        print('     %s' % ', '.join('%s:%s→%s' % c for c in changes))

    if not args.apply:
        print('\n这是预览。确认后加 --apply 执行。')
        return 0

    print('\n开始写回...')
    done = 0
    for nfo, changes, _name in hits:
        try:
            apply_fix(nfo, changes)
            done += 1
        except OSError as e:
            print('  跳过 %s: %s' % (nfo, e))
    print('已修改 %d 个 nfo（原文件备份为 movie.nfo.bak）' % done)
    return 0


if __name__ == '__main__':
    sys.exit(main())
