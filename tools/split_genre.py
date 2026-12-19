"""拆分 nfo 里未正确分隔的 genre

背景：早期版本有时把整串 genre 当成一个值写进 <genre>，例如
    <genre>アナル,デジモ,女子校生,浣腸,野外・露出</genre>
而同一份 nfo 里往往又有拆分好的单个 genre，于是重复。

本脚本把含逗号的 genre 拆成多个，与已有的去重合并，保持原有顺序。
纯本地操作，不联网、不动视频、不动 tag。

默认预览，加 --apply 才写回。

用法：
    python tools/split_genre.py "D:\\JAV"
    python tools/split_genre.py "D:\\JAV" --apply
"""
import argparse
import os
import re
import sys

import lxml.etree as ET

# Windows 控制台默认 GBK，日文/繁体分类名会触发 UnicodeEncodeError
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# genre 里常见的分隔符：半角/全角逗号、顿号、斜杠
_SEPARATORS = re.compile(r'[,，、/]')
# 超过这个长度且含分隔符才认为是"未拆分"，避免误伤本来就带标点的真实分类
_MIN_LEN = 12


def split_genres(genres):
    """返回拆分后的 genre 列表（去重保序）"""
    out, seen = [], set()
    for g in genres:
        text = (g or '').strip()
        if not text:
            continue
        if ',' in text or '，' in text or '、' in text or ('/' in text and len(text) > _MIN_LEN):
            if len(text) < _MIN_LEN:
                parts = [text]
            else:
                parts = [p.strip() for p in _SEPARATORS.split(text)]
        else:
            parts = [text]
        for p in parts:
            if p and p not in seen:
                seen.add(p)
                out.append(p)
    return out


def plan(nfo_path):
    """返回 (是否需要改, 新 genre 列表, 原 genre 列表)"""
    try:
        root = ET.parse(nfo_path).getroot()
    except ET.XMLSyntaxError:
        return False, [], []
    originals = [g.text for g in root.findall('genre') if g.text]
    if not originals:
        return False, [], []
    news = split_genres(originals)
    return news != originals, news, originals


def collect(root_dir):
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
            need, news, originals = plan(nfo)
            if need:
                hits.append((nfo, news, originals, movie))
    return hits


def apply_fix(nfo_path, new_genres):
    tree = ET.parse(nfo_path)
    root = tree.getroot()

    # 删掉所有 genre 节点，再按新列表重建（插回原位置之前不好定位，直接追加）
    for el in root.findall('genre'):
        root.remove(el)
    for g in new_genres:
        el = ET.SubElement(root, 'genre')
        el.text = g

    backup = nfo_path + '.bak'
    if not os.path.exists(backup):
        with open(nfo_path, 'rb') as src, open(backup, 'wb') as dst:
            dst.write(src.read())

    tmp = nfo_path + '.tmp'
    tree.write(tmp, encoding='utf-8', xml_declaration=True, pretty_print=True)
    os.replace(tmp, nfo_path)


def main():
    ap = argparse.ArgumentParser(description='拆分 nfo 里未正确分隔的 genre')
    ap.add_argument('root', help='库根目录，例如 D:\\JAV')
    ap.add_argument('--apply', action='store_true', help='真正写回（默认只预览）')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1

    hits = collect(args.root)
    print('库: %s' % args.root)
    print('需要拆分的 nfo: %d 个\n' % len(hits))
    if not hits:
        print('没有需要处理的文件。')
        return 0

    print('样例（前 5 个）:')
    for nfo, news, originals, name in hits[:5]:
        merged = [g for g in originals if ',' in g or '，' in g]
        print('  %s' % name[:52])
        for g in merged:
            print('     原: %s' % g[:66])
        print('     拆: %s' % ' | '.join(news[:8]))

    if not args.apply:
        print('\n这是预览。确认后加 --apply 执行。')
        return 0

    print('\n开始写回...')
    done = 0
    for nfo, news, _originals, _name in hits:
        try:
            apply_fix(nfo, news)
            done += 1
        except OSError as e:
            print('  跳过 %s: %s' % (nfo, e))
    print('已处理 %d 个 nfo（原文件备份为 movie.nfo.bak）' % done)
    return 0


if __name__ == '__main__':
    sys.exit(main())
