"""定义数据类型和一些通用性的对数据类型的操作"""
import os
import csv
import json
import shutil
import logging
from functools import cached_property

from javsp.config import Cfg
from javsp.lib import resource_path, detect_special_attr


logger = logging.getLogger(__name__)
filemove_logger = logging.getLogger('filemove')


# 多版本影片的落盘名格式：`影片名 - 版本名.mp4`（Jellyfin 靠这个识别可切换版本）。
# 生成（rename_files）和识别（_has_same_movie）必须用同一份定义，
# 否则改一端就会让重跑认不出已有版本，重新堆出 -2、-3 的重复文件。
VERSION_SEPARATOR = ' - '


def version_filename(basename: str, tag: str, ext: str) -> str:
    return f'{basename}{VERSION_SEPARATOR}{tag}{ext}'


def version_label(filepath: str, dvdid: str = '') -> str:
    """给多版本文件起一个可读的版本名

    Jellyfin 的多版本识别基于 `影片名 - 版本名.mp4`，版本名会显示在详情页里，
    所以这里用"无码/中字/无码+中字"，没有标记的那份叫"原版"。
    """
    attr = detect_special_attr(filepath, dvdid)
    if not attr:
        return '原版'
    names = []
    if 'U' in attr:
        names.append('无码')
    if 'C' in attr:
        names.append('中字')
    return '+'.join(names) or '原版'


def censor_text(info, attr_str: str = '') -> str:
    """返回 {censor} 对应的文本：无码 / 有码 / 不确定

    文件名里的 -U 比站点数据更可信：无码流出片在站点上通常仍被标成"有码"，
    所以只要文件名带 -U，就一律按无码处理，避免 NFO 里同时出现"无码"和"有码"两个标签。
    """
    opts = Cfg().summarizer.censor_options_representation
    if 'U' in (attr_str or ''):
        index = 0
    elif info.uncensored is True:
        index = 0
    elif info.uncensored is False:
        index = 1
    else:
        index = 2
    if index >= len(opts):
        index = 0
    return opts[index]

class MovieInfo:
    def __init__(self, dvdid: str = None, /, *, cid: str = None, from_file=None):
        """
        Args:
            dvdid ([str], optional): 番号，要通过其他方式创建实例时此参数应留空
            from_file: 从指定的文件(json格式)中加载数据来创建实例
        """
        arg_count = len([i for i in [dvdid, cid, from_file] if i])
        if arg_count != 1:
            raise TypeError(f'Require 1 parameter but {arg_count} given')
        if isinstance(dvdid, Movie):
            self.dvdid = dvdid.dvdid
            self.cid = dvdid.cid
        else:
            self.dvdid = dvdid      # DVD ID，即通常的番号
            self.cid = cid          # DMM Content ID
        # 创建类的默认属性
        self.url = None             # 影片页面的URL
        self.plot = None            # 故事情节
        self.cover = None           # 封面图片（URL）
        self.big_cover = None       # 高清封面图片（URL）
        self.genre = None           # 影片分类的标签
        self.genre_id = None        # 影片分类的标签的ID，用于解决部分站点多个genre同名的问题，也便于管理多语言的genre
        self.genre_norm = None      # 统一后的影片分类的标签
        self.score = None           # 评分（10分制，为方便提取写入和保持统一，应以字符串类型表示）
        self.title = None           # 影片标题（不含番号）
        self.ori_title = None       # 原始影片标题，仅在标题被处理过时才对此字段赋值
        self.magnet = None          # 磁力链接
        self.serial = None          # 系列
        self.actress = None         # 出演女优
        self.actress_pics = None    # 出演女优的头像。单列一个字段，便于满足不同的使用需要
        self.director = None        # 导演
        self.duration = None        # 影片时长
        self.producer = None        # 制作商
        self.publisher = None       # 发行商
        self.uncensored = None      # 是否为无码影片
        self.publish_date = None    # 发布日期
        self.preview_pics = None    # 预览图片（URL）
        self.preview_video = None   # 预览视频（URL）

        if from_file:
            if os.path.isfile(from_file):
                self.load(from_file)
            else:
                raise TypeError(f"Invalid file path: '{from_file}'")

    def __str__(self) -> str:
        d = vars(self)
        return json.dumps(d, indent=2, ensure_ascii=False)

    def __repr__(self) -> str:
        if self.dvdid:
            expression = f"('{self.dvdid}')"
        else:
            expression = f"('cid={self.cid}')"
        return __class__.__name__ + expression

    def __eq__(self, other) -> bool:
        if isinstance(other, self.__class__):
            return self.__dict__ == other.__dict__
        else:
            return False

    def dump(self, filepath=None, crawler=None) -> None:
        if not filepath:
            id = self.dvdid if self.dvdid else self.cid
            if crawler:
                filepath = f'../unittest/data/{id} ({crawler}).json'
                filepath = os.path.join(os.path.dirname(__file__), filepath)
            else:
                filepath = id + '.json'
        with open(filepath, 'wt', encoding='utf-8') as f:
            f.write(str(self))

    def load(self, filepath) -> None:
        with open(filepath, 'rt', encoding='utf-8') as f:
            d = json.load(f)
        # 更新对象属性
        attrs = vars(self).keys()
        for k, v in d.items():
            if k in attrs:
                self.__setattr__(k, v)

    def get_info_dic(self):
        """生成用来填充模板的字典"""
        info = self
        d = {}
        d['num'] = info.dvdid or info.cid
        d['title'] = info.title or Cfg().summarizer.default.title
        d['rawtitle'] = info.ori_title or d['title']
        d['actress'] = ','.join(info.actress) if info.actress else Cfg().summarizer.default.actress
        d['score'] = info.score or '0'
        # {censor} 文本：依次对应 已知无码 / 已知有码 / 不确定
        d['censor'] = censor_text(info)
        d['serial'] = info.serial or Cfg().summarizer.default.series
        d['director'] = info.director or Cfg().summarizer.default.director
        d['producer'] = info.producer or Cfg().summarizer.default.producer
        d['publisher'] = info.publisher or Cfg().summarizer.default.publisher
        d['date'] = info.publish_date or '0000-00-00'
        d['year'] = d['date'].split('-')[0]
        # cid中不会出现'-'，可以直接从d['num']拆分出label
        num_items = d['num'].split('-')
        d['label'] = num_items[0] if len(num_items) > 1 else '---'
        d['genre'] = ','.join(info.genre_norm if info.genre_norm else info.genre if info.genre else [])

        return d


class Movie:
    """用于关联影片文件的类"""
    def __init__(self, dvdid=None, /, *, cid=None) -> None:
        arg_count = len([i for i in (dvdid, cid) if i])
        if arg_count != 1:
            raise TypeError(f'Require 1 parameter but {arg_count} given')
        # 创建类的默认属性
        self.dvdid = dvdid              # DVD ID，即通常的番号
        self.cid = cid                  # DMM Content ID
        self.files = []                 # 关联到此番号的所有影片文件的列表（用于管理带有多个分片的影片）
        self.data_src = 'normal'        # 数据源：不同的数据源将使用不同的爬虫
        self.info: MovieInfo = None     # 抓取到的影片信息
        self.save_dir = None            # 存放影片、封面、NFO的文件夹路径
        self.basename = None            # 按照命名模板生成的不包含路径和扩展名的basename
        self.nfo_file = None            # nfo文件的路径
        self.fanart_file = None         # fanart文件的路径
        self.poster_file = None         # poster文件的路径
        self.guid = None                # GUI使用的唯一标识，通过dvdid和files做md5生成
        self.multi_version = False      # 同一部片存在多个版本(-U/-C)，整理到同一目录供 Jellyfin 切换

    @cached_property
    def hard_sub(self) -> bool:
        """影片文件带有内嵌字幕"""
        return 'C' in self.attr_str

    @cached_property
    def uncensored(self) -> bool:
        """影片文件是无码流出/无码破解版本（很多种子并不严格区分这两种，故这里也不进一步细分）"""
        return 'U' in self.attr_str

    @cached_property
    def attr_str(self) -> str:
        """用来标示影片文件的额外属性的字符串(空字符串/-U/-C/-UC)"""
        # 暂不支持多分片的影片
        if len(self.files) != 1:
            return ''
        r = detect_special_attr(self.files[0], self.dvdid)
        if r:
            r = '-' + r
        return r

    def __repr__(self) -> str:
        if self.cid and self.data_src == 'cid':
            expression = f"('cid={self.cid}')"
        else:
            expression = f"('{self.dvdid}')"
        return __class__.__name__ + expression

    def cleanup_failed(self, created_dir: bool, output_root: str = '') -> None:
        """整理失败时清掉本次留下的残留，让库里不出现空壳目录

        失败的影片往往已经建了目录、下好了封面、写了一半 nfo，但视频没搬过去。
        这些残留会让 Jellyfin 里多出一个没有视频的空条目，也让下次运行难以判断
        该复用还是新建。

        只删本次产生的东西：本次新建的目录整个删掉；复用的已有目录只删文件名
        属于本次的无视频文件。
        """
        if not self.save_dir:
            return
        video_exts = set(Cfg().scanner.filename_extensions)

        def is_video(name: str) -> bool:
            return os.path.splitext(name)[1].lower() in video_exts

        if created_dir:
            # 本次新建的目录：只要里面没有视频，整个删掉
            try:
                names = os.listdir(self.save_dir)
            except OSError:
                return
            if any(is_video(n) for n in names):
                return      # 视频已落盘，属于有效产物，保留
            try:
                shutil.rmtree(self.save_dir)
                logger.debug(f'已清理失败残留的目录: {self.save_dir}')
            except OSError as e:
                logger.debug(f'清理失败残留目录时出错（忽略）: {self.save_dir}: {e}')
                return
            # 连同因此变空的上层目录（如 actress 目录）一起清掉，但不越过输出根目录
            self._prune_empty_parents(self.save_dir, output_root)
            return

        # 复用的已有目录：目录里已经有同部影片的视频（含多版本的一组），
        # 说明这是之前成功整理过的成品，里面的 nfo/封面属于那次结果，
        # 本次失败不能删——否则会毁掉已经整理好的资料
        if self.multi_version or self._has_same_movie(self.save_dir):
            return

        # 否则只删本次写入的图片/nfo，视频不动
        for path in (self.fanart_file, self.poster_file, self.nfo_file):
            if not path or not os.path.isfile(path):
                continue
            if os.path.dirname(os.path.abspath(path)) != os.path.abspath(self.save_dir):
                continue
            try:
                os.remove(path)
                logger.debug(f'已清理失败残留的文件: {path}')
            except OSError:
                pass
        # 目录空了就一并删掉
        try:
            if not os.listdir(self.save_dir):
                os.rmdir(self.save_dir)
        except OSError:
            pass

    def resolve_collision(self) -> bool:
        """目标文件夹里已经有别的影片时，给文件夹加 -2、-3 后缀

        nfo/封面/海报用的是固定文件名（movie.nfo、poster.jpg），
        只给视频加后缀会让后整理的那部覆盖前一部已写好的 nfo，
        结果就是视频和元数据对不上。所以这里整目录改名，保持"一个文件夹一部影片"。

        返回 True 表示换了目录，False 表示可以直接用。
        """
        if not self.save_dir:
            return False
        # 多版本影片的目录里本来就有"同名但不同版本"的文件，那是它自己的一组版本，
        # 原地复用即可；再另起 -2 目录会把同一部片拆成两个条目
        if self.multi_version:
            return False
        if not self._has_same_movie(self.save_dir):
            return False    # 空目录，或里面放的是别的片子（合辑/花絮）：复用
        i = 2
        while self._has_same_movie(f'{self.save_dir}-{i}'):
            i += 1
        new_dir = f'{self.save_dir}-{i}'
        # 同一目录下的 nfo/封面/海报跟着一起搬
        for attr in ('nfo_file', 'fanart_file', 'poster_file'):
            p = getattr(self, attr, None)
            if p:
                setattr(self, attr, os.path.join(new_dir, os.path.basename(p)))
        self.save_dir = new_dir
        return True

    @staticmethod
    def _prune_empty_parents(path: str, stop_at: str = '') -> None:
        """从 path 的父目录开始向上删空目录

        命名模板通常是 `{actress}/[番号] 标题`，删掉影片目录后 actress 目录会留下来，
        库里就多一个空文件夹。这里一路向上清，但**不会越过 stop_at**（输出根目录），
        避免误删用户自己建的上层目录。
        """
        stop_at = os.path.abspath(stop_at) if stop_at else ''
        parent = os.path.dirname(os.path.abspath(path))
        while True:
            if stop_at and os.path.abspath(parent) == stop_at:
                return
            try:
                if os.listdir(parent):
                    return
                grand = os.path.dirname(parent)
                if grand == parent:     # 已到盘符根
                    return
                os.rmdir(parent)
                parent = grand
            except OSError:
                return

    def _has_same_movie(self, path: str) -> bool:
        """该目录里是否已经有"同一部影片"（同 basename 的视频）

        只看"有没有视频"会把用户手工放进目录的合辑、花絮误判成冲突，
        于是无谓地另起一个 -2 目录；按 basename 判断才对应真正的覆盖风险。
        """
        if not os.path.isdir(path):
            return False
        exts = set(Cfg().scanner.filename_extensions)
        try:
            names = os.listdir(path)
        except OSError:
            return False
        # 影片实际的落盘名有三种形态，都要认：
        #   单文件:  basename
        #   多分片:  basename-CD1、basename-CD2
        #   多版本:  basename - 原版 / basename - 无码 / basename - 无码+中字
        stems = {self.basename}
        if len(self.files) > 1:
            stems |= {f'{self.basename}-CD{i}' for i in range(1, len(self.files) + 1)}
        prefix = self.basename + VERSION_SEPARATOR
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext.lower() not in exts:
                continue
            if stem in stems or stem.startswith(prefix):
                return True
        return False

    def rename_files(self, use_hardlink: bool = False) -> None:
        """根据命名规则移动（重命名）影片文件"""
        def unique_path(dst: str) -> str:
            """目标文件已存在时，在文件名后追加 -2、-3 等序号，避免覆盖已有文件"""
            if not os.path.exists(dst):
                return dst
            base, ext = os.path.splitext(dst)
            i = 2
            while os.path.exists(f'{base}-{i}{ext}'):
                i += 1
            return f'{base}-{i}{ext}'

        def move_file(src:str, dst:str, overwrite: bool = False) -> str:
            """移动（重命名）文件并记录信息到日志，返回实际的目标路径

            overwrite: 多版本影片重跑时，同名版本就是同一个文件的新副本，
            直接覆盖而不是堆出 -2、-3 的重复文件。
            """
            if not overwrite:
                dst = unique_path(dst)
            abs_dst = os.path.abspath(dst)
            if overwrite and os.path.exists(abs_dst):
                # 先搬到同目录的临时名，成功后再替换旧文件。
                # 直接"删旧→移动"的话，移动失败会让旧版本和源文件同时没了。
                tmp = abs_dst + '.replacing'
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                    if use_hardlink:
                        os.link(src, tmp)
                    else:
                        shutil.move(src, tmp)
                    os.replace(tmp, abs_dst)
                except OSError:
                    # 替换失败（跨盘、目标被占用等）：清掉临时文件后按普通逻辑处理，
                    # 宁可生成 -2 也不留下半截临时文件
                    try:
                        if os.path.exists(tmp):
                            os.remove(tmp)
                    except OSError:
                        pass
                    dst = unique_path(dst)
                    abs_dst = os.path.abspath(dst)
                    if use_hardlink:
                        os.link(src, abs_dst)
                    else:
                        shutil.move(src, abs_dst)
                else:
                    logger.debug(f'多版本重跑，覆盖同名版本文件: {abs_dst}')
            else:
                # shutil.move might overwrite dst file
                if os.path.exists(abs_dst):
                    raise FileExistsError(f'File exists: {abs_dst}')
                if (use_hardlink):
                    os.link(src, abs_dst)
                else:
                    shutil.move(src, abs_dst)
            try:
                src_rel = os.path.relpath(src)
            except ValueError:
                # src 与当前工作目录不在同一个盘符时 relpath 会抛 ValueError（如扫描目录是跨盘的联接）
                src_rel = src
            dst_name = os.path.basename(dst)
            logger.info(f"重命名文件: '{src_rel}' -> '...{os.sep}{dst_name}'")
            # 目前StreamHandler并未设置filter，为了避免显示中出现重复的日志，这里暂时只能用debug级别
            filemove_logger.debug(f'移动（重命名）文件: \n  原路径: "{src}"\n  新路径: "{abs_dst}"')
            return abs_dst

        new_paths = []
        dir = os.path.dirname(self.files[0])
        if len(self.files) == 1:
            fullpath = self.files[0]
            ext = os.path.splitext(fullpath)[1]
            newpath = os.path.join(self.save_dir, self.basename + ext)
            new_paths.append(move_file(fullpath, newpath))
        elif self.multi_version:
            # 同一部片的多个版本：`影片名 - 版本名.mp4`，Jellyfin 会把它们当作可切换的版本。
            # 覆盖只在"同名版本已存在"时启用；若两个源文件的版本名算出同一个名字，
            # 就让 unique_path 加序号，避免后一个把前一个覆盖掉、白白丢一个文件。
            produced = set()
            for fullpath in self.files:
                ext = os.path.splitext(fullpath)[1]
                tag = version_label(fullpath, self.dvdid)
                newpath = os.path.join(self.save_dir, version_filename(self.basename, tag, ext))
                overwrite = newpath not in produced
                produced.add(newpath)
                new_paths.append(move_file(fullpath, newpath, overwrite=overwrite))
        else:
            for i, fullpath in enumerate(self.files, start=1):
                ext = os.path.splitext(fullpath)[1]
                newpath = os.path.join(self.save_dir, self.basename + f'-CD{i}' + ext)
                new_paths.append(move_file(fullpath, newpath))
        self.new_paths = new_paths
        if len(os.listdir(dir)) == 0:
            # 如果移动文件后目录为空则删除该目录。
            # 删除失败（例如扫描目录本身就是当前工作目录，Windows 不允许删除）
            # 只当作清理失败记日志，不能让整部影片被标记成"整理失败"——文件其实已经移动好了
            try:
                os.rmdir(dir)
            except OSError as e:
                logger.debug(f'清理空目录失败（不影响整理结果）: {dir}: {e}')


class GenreMap(dict):
    """genre的映射表"""
    def __init__(self, file):
        genres = {}
        with open(resource_path(file), newline='', encoding='utf-8-sig') as csvfile:
            reader = csv.DictReader(csvfile)
            try:
                for row in reader:
                    genres[row['id']] = row['translate']
            except UnicodeDecodeError:
                logger.error('CSV file must be saved as UTF-8-BOM to edit is in Excel')
            except KeyError:
                logger.error("The columns 'id' and 'translate' must exist in the csv file")
        self.update(genres)

    def map(self, ls):
        """将列表ls按照内置的映射进行替换：保留映射表中不存在的键，删除值为空的键"""
        mapped = [self.get(i, i) for i in ls]
        cleaned = [i for i in mapped if i]  # 译文为空表示此genre应当被删除
        return cleaned
