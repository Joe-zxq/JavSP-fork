"""清理输出库里的失败残留

用途：javsp 在 2026-12-12 之前的版本，整理失败时会把已经下载的封面/剧照
留在新建的目录里，于是库里出现"只有图片、没有视频"的空壳目录。
这些目录会让 Jellyfin 里多出没有视频可播放的空条目。

本脚本只做两件事：
  1. 删掉空壳目录（目录里没有任何视频文件）——连同变空的上层目录
  2. 删掉 <1KB 的 fanart/poster（站点 403 错误页被当成图片存下来了）

默认是预览模式，不加 --apply 不会改动任何文件。

用法：
    python tools/cleanup_stale_dirs.py "D:\\JAV"
    python tools/cleanup_stale_dirs.py "D:\\JAV" --apply
"""
import argparse

from _library import iter_movie_dirs
import os
import sys

VIDEO_EXTS = {'.3gp', '.avi', '.f4v', '.flv', '.iso', '.m2ts', '.m4v', '.mkv',
              '.mov', '.mp4', '.mpeg', '.mpg', '.rm', '.rmvb', '.ts', '.vob',
              '.webm', '.wmv', '.strm'}
IMAGE_PREFIXES = ('fanart', 'poster')
TINY_BYTES = 1024


def looks_like_error_page(path):
    """是不是站点错误页被存成了图片

    站点 403/404 时会把 XML/HTML 错误页写进 .jpg。按大小粗筛不够准
    （有些 WebP 本来就只有几百字节），所以先看文件头，再用 PIL 实际解码。
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(64)
    except OSError:
        return False
    if head.startswith(b'<?xml') or head.startswith(b'<html') or head.startswith(b'<!DOC'):
        return True
    if os.path.getsize(path) >= TINY_BYTES:
        return False
    try:
        from PIL import Image
        with Image.open(path) as img:
            img.load()
        return False    # 能正常解码，是张真实的小图
    except Exception:
        return True     # 解不开，当坏文件处理


def scan(root):
    """返回 (空壳目录列表, 可疑小图列表)"""
    shells, tiny = [], []
    for mpath, files in iter_movie_dirs(root):
        if not any(os.path.splitext(f)[1].lower() in VIDEO_EXTS for f in files):
            shells.append(mpath)
            continue    # 空壳目录整个删掉，不必再单独处理其中的小图
        for f in files:
            fp = os.path.join(mpath, f)
            if f.lower().startswith(IMAGE_PREFIXES) and looks_like_error_page(fp):
                tiny.append(fp)
    return shells, tiny


def apply(shells, tiny):
    import shutil
    removed_dirs = removed_files = 0
    for path in shells:
        try:
            shutil.rmtree(path)
            removed_dirs += 1
        except OSError as e:
            print('  跳过 %s: %s' % (path, e))
            continue
        # 变空的上层目录一并删掉（不会越过 root）
        parent = os.path.dirname(path)
        try:
            if not os.listdir(parent):
                os.rmdir(parent)
        except OSError:
            pass
    for path in tiny:
        try:
            os.remove(path)
            removed_files += 1
        except OSError as e:
            print('  跳过 %s: %s' % (path, e))
    return removed_dirs, removed_files


def main():
    ap = argparse.ArgumentParser(description='清理 JavSP 输出库里的失败残留')
    ap.add_argument('root', help='输出库根目录，例如 D:\\JAV')
    ap.add_argument('--apply', action='store_true', help='真正执行删除（默认只预览）')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1

    shells, tiny = scan(args.root)
    print('输出库: %s' % args.root)
    print('空壳目录（没有视频）: %d 个' % len(shells))
    for p in shells:
        print('   - %s' % os.path.relpath(p, args.root))
    print('损坏的图片（错误页/无法解码）: %d 个' % len(tiny))
    for p in tiny:
        print('   - %s' % os.path.relpath(p, args.root))

    if not args.apply:
        print('\n这是预览。确认无误后加 --apply 执行删除。')
        return 0

    print('\n开始删除...')
    dirs, files = apply(shells, tiny)
    print('已删除 %d 个目录、%d 个文件' % (dirs, files))
    return 0


if __name__ == '__main__':
    sys.exit(main())
