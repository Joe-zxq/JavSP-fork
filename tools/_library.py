"""库目录遍历（tools 下的清理脚本共用）

JavSP 的库结构固定为 `{输出根}/{女优}/[{番号}] 标题/`，所有清理脚本都要
按这个结构找影片目录。这段遍历逻辑只在这里写一次，避免各脚本各自实现后
目录约定变化时漏改。
"""
import os

__all__ = ['iter_movie_dirs', 'iter_nfo_files']


def iter_movie_dirs(root_dir):
    """按库结构遍历影片目录，产出 (影片目录路径, 目录内文件名列表)

    只走两层：`{root}/{actress}/{movie}`。第一层不是目录的跳过，
    这样库根下散落的文件（封面、说明）不会干扰。
    """
    try:
        actresses = sorted(os.listdir(root_dir))
    except OSError as e:
        print('无法读取目录 %s: %s' % (root_dir, e))
        return
    for actress in actresses:
        apath = os.path.join(root_dir, actress)
        if not os.path.isdir(apath):
            continue
        try:
            movies = sorted(os.listdir(apath))
        except OSError:
            continue
        for movie in movies:
            mpath = os.path.join(apath, movie)
            if not os.path.isdir(mpath):
                continue
            try:
                files = [f for f in os.listdir(mpath)
                         if os.path.isfile(os.path.join(mpath, f))]
            except OSError:
                continue
            yield mpath, files


def iter_nfo_files(root_dir):
    """按库结构遍历每个影片目录里的 movie.nfo，产出路径"""
    for mpath, files in iter_movie_dirs(root_dir):
        if 'movie.nfo' in files:
            yield os.path.join(mpath, 'movie.nfo')
