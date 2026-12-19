"""清理 nfo 里被污染和重复的 tag

两个独立问题：

1. tag 与 <genre> 完全相同（18525 处）
   成因：custom_tags_fields 曾经包含 '{genre}'，把整串 genre 复制进了 tag。
   处理：删掉与 genre 重复的那部分——genre 本身保留在 <genre> 里，信息不丢。

2. 纯英文 tag（8389 处，如 sequel / dystopia / malibu）
   成因：Jellyfin 用 TMDB/OMDb 错误匹配好莱坞电影后写入的。
   处理：删掉纯 ASCII 的 tag；只保留白名单里的少量真实属性。

默认预览，加 --apply 才写回。

用法：
    python tools/cleanup_tags.py "D:\\JAV"
    python tools/cleanup_tags.py "D:\\JAV" --apply
"""
import argparse
import os
import re
import sys

import lxml.etree as ET

from _library import iter_nfo_files

# 这些 tag 是我们真正想要的（来自 -U/-C 文件名标记与无码判断），一律保留
KEEP_TAGS = {'无码', '有码', '打码情况未知', '中字', '无码流出/破解', '无码流出'}

_ASCII_TAG = re.compile(r'[a-zA-Z0-9 ()\.\-\'&/!?,]+$')


def plan_tags(root_el):
    """算出这个 nfo 应该保留哪些 tag，返回 (保留列表, 删除列表, 原因统计)"""
    genres = {g.text for g in root_el.findall('genre') if g.text}
    tags = [t.text for t in root_el.findall('tag') if t.text]
    keep, drop = [], {'genre重复': 0, '英文污染': 0, '逗号串': 0}
    for tag in tags:
        if tag in KEEP_TAGS:
            keep.append(tag)
        elif tag in genres:
            # genre 里已经有了，tag 里重复一份没有意义
            drop['genre重复'] += 1
        elif _ASCII_TAG.match(tag):
            # 纯英文/数字：来自 TMDB 错误匹配
            drop['英文污染'] += 1
        elif ',' in tag and (set(tag.split(',')) & genres):
            # 早期 bug 把整个 genre 列表当成了一个 tag
            drop['逗号串'] += 1
        else:
            keep.append(tag)
    # 去重但保持顺序
    seen, uniq = set(), []
    for t in keep:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq, tags, drop


def collect(root_dir):
    hits = []
    for nfo in iter_nfo_files(root_dir):
        try:
            root_el = ET.parse(nfo).getroot()
        except ET.XMLSyntaxError:
            print('  [跳过] XML 解析失败: %s' % nfo)
            continue
        keep, original, drop = plan_tags(root_el)
        if len(keep) != len(original) or set(keep) != set(original):
            hits.append((nfo, keep, original, drop))
    return hits


def apply_cleanup(nfo, keep):
    tree = ET.parse(nfo)
    root_el = tree.getroot()
    for el in root_el.findall('tag'):
        root_el.remove(el)
    # 重新插到 <genre> 之后的位置附近；直接 append 也能被正确读取
    for tag in keep:
        root_el.append(ET.Element('tag'))
        root_el[-1].text = tag

    backup = nfo + '.bak'
    if not os.path.exists(backup):
        with open(nfo, 'rb') as src, open(backup, 'wb') as dst:
            dst.write(src.read())

    tmp = nfo + '.tmp'
    tree.write(tmp, encoding='utf-8', xml_declaration=True, pretty_print=True)
    os.replace(tmp, nfo)


def main():
    ap = argparse.ArgumentParser(description='清理 nfo 里重复和被污染的 tag')
    ap.add_argument('root', help='库根目录，例如 D:\\JAV')
    ap.add_argument('--apply', action='store_true', help='真正写回（默认只统计）')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1

    hits = collect(args.root)
    print('库: %s' % args.root)
    print('需要处理 tag 的 nfo: %d 个\n' % len(hits))
    if not hits:
        print('没有需要处理的文件。')
        return 0

    total_drop = {'genre重复': 0, '英文污染': 0, '逗号串': 0}
    before = after = 0
    for _, keep, original, drop in hits:
        before += len(original)
        after += len(keep)
        for k, v in drop.items():
            total_drop[k] += v

    print('tag 数量: %d → %d（删除 %d 个）' % (before, after, before - after))
    print('  与 genre 重复 : %d' % total_drop['genre重复'])
    print('  英文污染      : %d' % total_drop['英文污染'])
    print('  逗号串        : %d' % total_drop['逗号串'])
    print()
    print('样例（前 3 个）:')
    for nfo, keep, original, _ in hits[:3]:
        print('  %s' % os.path.relpath(nfo, args.root)[:70])
        print('     原: %s' % ', '.join(original[:8]))
        print('     新: %s' % ', '.join(keep[:8]))

    if not args.apply:
        print('\n这是预览。确认后加 --apply 执行。')
        return 0

    print('\n开始写回...')
    done = 0
    for nfo, keep, _, _ in hits:
        try:
            apply_cleanup(nfo, keep)
            done += 1
        except OSError as e:
            print('  跳过 %s: %s' % (nfo, e))
    print('已处理 %d 个 nfo' % done)
    print('原文件已备份为 movie.nfo.bak')
    return 0


if __name__ == '__main__':
    sys.exit(main())
