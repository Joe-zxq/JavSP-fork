"""清理被 Jellyfin 用 TMDB/OMDb 错误匹配后写回的 nfo

背景：Jellyfin 的 JAV 库曾经开着「实时监控 + Nfo 元数据保存器 + TheMovieDb/OMDb
元数据下载器」，扫到新影片后拿 AV 番号去查电影数据库，匹配到同名/同数字的好莱坞
电影，然后把结果写回 movie.nfo。结果是日文 AV 的 nfo 里出现 Iron Man 的演员、
IMDb id、英文 tagline 等。

本工具只处理**确定来自错误匹配**的字段，不动 JavSP 自己写的字段。

默认预览，加 --apply 才真正写回。

用法：
    python tools/cleanup_foreign_metadata.py "D:\\JAV"
    python tools/cleanup_foreign_metadata.py "D:\\JAV" --apply
"""
import argparse
import os
import sys

import lxml.etree as ET

from _library import iter_nfo_files

# 这些字段只可能由外部元数据提供者写入，JavSP 不会生成 —— 删除是纯收益
FOREIGN_FIELDS = (
    'imdbid', 'tmdbid', 'id', 'criticrating', 'tagline',
    'collectionnumber', 'writer', 'credits', 'set',
)

# 这些字段 JavSP 自己也会写，被覆盖后原值已丢失，删除后只能靠重刮恢复。
# 默认不动，需要时用 --purge-overwritten 显式开启。
OVERWRITTEN_FIELDS = ('originaltitle', 'rating', 'director', 'runtime', 'actor', 'trailer')


def analyze(nfo):
    """返回 (要删的外来字段列表, 要删的被覆盖字段列表)"""
    try:
        root = ET.parse(nfo).getroot()
    except ET.XMLSyntaxError:
        return None, None

    # 判定"被污染"的信号：出现 imdbid / tmdbid / id 之一
    imdb = root.findtext('imdbid') or ''
    tmdb = root.findtext('tmdbid') or ''
    ext_id = root.findtext('id') or ''
    contaminated = bool(imdb.startswith('tt') or (tmdb and tmdb.isdigit()) or ext_id.startswith('tt'))
    if not contaminated:
        return [], []

    foreign = [t for t in FOREIGN_FIELDS if root.find(t) is not None]
    overwritten = [t for t in OVERWRITTEN_FIELDS if root.find(t) is not None]
    return foreign, overwritten


def collect(root_dir):
    """遍历库，返回 [(nfo路径, 外来字段, 被覆盖字段)]"""
    hits = []
    for nfo in iter_nfo_files(root_dir):
        foreign, overwritten = analyze(nfo)
        if foreign is None:
            print('  [跳过] XML 解析失败: %s' % nfo)
            continue
        if foreign or overwritten:
            hits.append((nfo, foreign, overwritten))
    return hits


def apply_cleanup(nfo, fields):
    """删除指定字段并原子写回；写前留一份 .bak"""
    tree = ET.parse(nfo)
    root = tree.getroot()
    removed = []
    for tag in fields:
        for el in root.findall(tag):
            root.remove(el)
            removed.append(tag)
    if not removed:
        return 0

    backup = nfo + '.bak'
    if not os.path.exists(backup):
        with open(nfo, 'rb') as src, open(backup, 'wb') as dst:
            dst.write(src.read())

    tmp = nfo + '.tmp'
    tree.write(tmp, encoding='utf-8', xml_declaration=True, pretty_print=True)
    os.replace(tmp, nfo)
    return len(removed)


def main():
    ap = argparse.ArgumentParser(description='清理 nfo 里的外来元数据')
    ap.add_argument('root', help='库根目录，例如 D:\\JAV')
    ap.add_argument('--apply', action='store_true', help='真正写回（默认只统计）')
    ap.add_argument('--purge-overwritten', action='store_true',
                    help='同时删除被覆盖的字段(actor/director/rating/runtime/originaltitle/trailer)，'
                         '删掉后需要重新刮削才能恢复')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1

    hits = collect(args.root)
    print('库: %s' % args.root)
    print('被外来元数据污染的 nfo: %d 个\n' % len(hits))

    if not hits:
        print('没有需要处理的文件。')
        return 0

    # 统计各字段
    from collections import Counter
    fcnt, ocnt = Counter(), Counter()
    for _, foreign, overwritten in hits:
        for f in foreign:
            fcnt[f] += 1
        for f in overwritten:
            ocnt[f] += 1

    print('将删除的外来字段（纯收益）:')
    for f, c in fcnt.most_common():
        print('  %-18s %d 个 nfo' % (f, c))
    print('  合计 %d 处\n' % sum(fcnt.values()))

    if ocnt:
        print('被覆盖的字段（原值已丢失，删掉需要重刮）:')
        for f, c in ocnt.most_common():
            print('  %-18s %d 个 nfo' % (f, c))
        print('  %s\n' % ('本轮会一并删除' if args.purge_overwritten else
                         '本轮保留，加 --purge-overwritten 可一并删除'))

    print('样例（前 3 个）:')
    for nfo, foreign, _ in hits[:3]:
        print('  %s' % os.path.relpath(nfo, args.root))
        print('     删除: %s' % ', '.join(foreign))

    if not args.apply:
        print('\n这是预览。确认后加 --apply 执行。')
        return 0

    print('\n开始写回...')
    total_files = total_fields = 0
    for nfo, foreign, overwritten in hits:
        fields = list(foreign)
        if args.purge_overwritten:
            fields += overwritten
        try:
            n = apply_cleanup(nfo, fields)
            if n:
                total_files += 1
                total_fields += n
        except OSError as e:
            print('  跳过 %s: %s' % (nfo, e))
    print('已处理 %d 个 nfo，删除 %d 处字段' % (total_files, total_fields))
    print('原文件已备份为 movie.nfo.bak')
    return 0


if __name__ == '__main__':
    sys.exit(main())
