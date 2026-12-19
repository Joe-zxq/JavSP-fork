"""补刮削工具：给已经整理好的影片目录补齐缺失的元数据

设计要点
--------
1. **独立工具，不是 javsp 的一个模式**
   javsp 的 `skip_nfo_dir` 会把已有 nfo 的目录整个跳过，而补刮削恰恰要处理这些目录；
   改 javsp 会牵动主流程，独立脚本只读库、只写 nfo。

2. **只补不覆盖**
   已有值的字段一律不动（可能来自更可靠的源或用户手工修正），只填空字段。

3. **番号来源优先级**
   目录名 `[ABF-213]` > 视频文件名 > nfo 的 uniqueid

4. **复用 javsp 的抓取能力**
   直接调用 `parallel_crawler()`，所以 metatube / mgstage / prestige 等所有源自动可用。

5. **只走两层目录**
   `{女优}/{影片}`，不用 os.walk，避免误伤更深层的目录。

用法
----
    python tools/backfill_nfo.py "D:\\JAV"                # 只扫描统计（默认）
    python tools/backfill_nfo.py "D:\\JAV" --list         # 列出待补目录
    python tools/backfill_nfo.py "D:\\JAV" --apply --limit 10   # 先试 10 个
    python tools/backfill_nfo.py "D:\\JAV" --apply        # 全量补刮
"""
import argparse
import os
import re
import sys
from collections import Counter

import lxml.etree as ET

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# 需要补的文本字段（对应 nfo 里的标签名）
TEXT_FIELDS = {
    'plot': '简介',
    'rating': '评分',
    'runtime': '时长',
    'premiered': '发行日期',
    'studio': '厂牌',
}
IMAGES = ('poster.jpg', 'fanart.jpg')
UNKNOWN_CENSOR = '打码情况未知'
VIDEO_EXTS = {'.3gp', '.avi', '.f4v', '.flv', '.iso', '.m2ts', '.m4v', '.mkv',
              '.mov', '.mp4', '.mpeg', '.mpg', '.rm', '.rmvb', '.ts', '.vob',
              '.webm', '.wmv', '.strm'}

_NUM_IN_DIR = re.compile(r'\[([^\]]+)\]')
# 目录名里常见的噪声后缀：
#   " - 1080p" / " - 1080p-2"   空格+连字符+分辨率
#   ".1080p"                    点+分辨率
# 注意不能把 "ABF-213" 里的 "213" 当噪声，所以要求分辨率后面还有内容或是结尾，
# 且必须带空格或点分隔。
_ID_NOISE = re.compile(r'(?:\s+-\s*|\s*\.\s*)(?:\d{3,4}p|x\d{3,4})(?:[-\s].*)?$', re.I)


def extract_id(movie_dir_name: str, files, nfo_root=None):
    """按优先级取番号：目录名 > 视频文件名 > nfo 的 uniqueid"""
    m = _NUM_IN_DIR.search(movie_dir_name)
    if m:
        return _ID_NOISE.sub('', m.group(1)).strip()
    if files:
        stem = os.path.splitext(os.path.basename(files[0]))[0]
        stem = re.sub(r'^[^[]*@', '', stem)       # 去掉 "hhd800.com@" 前缀
        stem = _ID_NOISE.sub('', stem).strip()    # 去掉 " - 1080p" 这类分辨率后缀
        if stem:
            return stem
    if nfo_root is not None:
        for u in nfo_root.findall('uniqueid'):
            if u.get('type') == 'num' and u.text:
                return u.text
    return ''


def inspect_movie(spath: str, dir_name: str):
    """检查一个影片目录，返回缺口信息"""
    files = [f for f in os.listdir(spath) if os.path.isfile(os.path.join(spath, f))]
    videos = [f for f in files if os.path.splitext(f)[1].lower() in VIDEO_EXTS]
    if not videos:
        return None        # 空壳目录，不是补刮的对象

    nfo_path = os.path.join(spath, 'movie.nfo')
    missing = []
    censors_unknown = False

    if os.path.exists(nfo_path):
        try:
            root = ET.parse(nfo_path).getroot()
        except ET.XMLSyntaxError:
            return {'id': extract_id(dir_name, videos), 'dir': spath,
                    'reason': 'nfo 损坏', 'missing': ['nfo']}
        for tag, label in TEXT_FIELDS.items():
            if not (root.findtext(tag) or '').strip():
                missing.append(label)
        if not root.findall('actor'):
            missing.append('演员')
        tags = [(t.text or '').strip() for t in root.findall('tag')]
        if UNKNOWN_CENSOR in tags:
            censors_unknown = True
        num_id = extract_id(dir_name, videos, root)
    else:
        missing.append('nfo')
        num_id = extract_id(dir_name, videos)

    for img in IMAGES:
        if not os.path.exists(os.path.join(spath, img)):
            missing.append(img)

    if not missing and not censors_unknown:
        return None

    return {'id': num_id, 'dir': spath, 'missing': missing,
            'censor_unknown': censors_unknown,
            'has_nfo': os.path.exists(nfo_path), 'videos': videos}


def scan(root_dir: str):
    """只走两层：{女优}/{影片}"""
    results = []
    skipped_no_video = 0
    for actress in sorted(os.listdir(root_dir)):
        apath = os.path.join(root_dir, actress)
        if not os.path.isdir(apath):
            continue
        for movie in sorted(os.listdir(apath)):
            spath = os.path.join(apath, movie)
            if not os.path.isdir(spath):
                continue
            info = inspect_movie(spath, movie)
            if info is None:
                skipped_no_video += 1
                continue
            info['actress'] = actress
            results.append(info)
    return results, skipped_no_video



# ---------------------------------------------------------------- 补刮实现

def _fill_text(root, tag, value):
    """在 nfo 里补一个文本字段（已存在则不动）"""
    if root.find(tag) is not None or not value:
        return False
    el = ET.SubElement(root, tag)
    el.text = str(value)
    return True


def _fill_actors(root, actresses):
    """补演员节点（已有 actor 就不动）"""
    if root.findall('actor') or not actresses:
        return 0
    added = 0
    for name in actresses:
        name = (name or '').strip()
        if not name:
            continue
        actor = ET.SubElement(root, 'actor')
        ET.SubElement(actor, 'name').text = name
        added += 1
    return added


def _upgrade_censor(root, uncensored):
    """把「打码情况未知」升级成具体值

    只改「未知」：已有的「无码/有码」可能来自文件名 -U/-C 标记，比站点判断更可靠。
    """
    if uncensored is None:
        return False
    tags = root.findall('tag')
    changed = False
    for el in tags:
        if (el.text or '').strip() == UNKNOWN_CENSOR:
            el.text = '无码' if uncensored else '有码'
            changed = True
    return changed


def _save(root, nfo_path):
    """原子写回，首次修改前留 .bak"""
    backup = nfo_path + '.bak'
    if not os.path.exists(backup):
        with open(nfo_path, 'rb') as src, open(backup, 'wb') as dst:
            dst.write(src.read())
    tmp = nfo_path + '.tmp'
    ET.ElementTree(root).write(tmp, encoding='utf-8',
                               xml_declaration=True, pretty_print=True)
    os.replace(tmp, nfo_path)


_crawlers_imported = False


def _ensure_crawlers():
    """导入爬虫模块

    parallel_crawler() 依赖 `javsp.web.xxx` 已经被 import，
    这个初始化原本在 javsp 的 entry() 里做。直接用这个工具时得自己补上。
    """
    global _crawlers_imported
    if _crawlers_imported:
        return
    from javsp.__main__ import import_crawlers
    import_crawlers()
    _crawlers_imported = True


def _process_one(item, with_cover=True):
    """补一个目录，返回 (补了哪些字段, 错误信息)"""
    from javsp.__main__ import parallel_crawler, info_summary
    from javsp.datatype import Movie
    _ensure_crawlers()

    spath = item['dir']
    videos = item['videos']
    num_id = item['id']
    if not num_id:
        return [], '无法提取番号'

    movie = Movie(num_id)
    movie.files = [os.path.join(spath, v) for v in videos]

    # 复用 javsp 的并发抓取 + 汇总：所有源（含 metatube）自动可用
    try:
        all_info = parallel_crawler(movie, None)
    except Exception as e:
        return [], '抓取异常: %s: %s' % (type(e).__name__, e)

    if not all_info:
        return [], '所有源都没抓到数据'

    # parallel_crawler 只负责收集，拼装成最终数据由 info_summary 做
    try:
        info_summary(movie, all_info)
    except Exception as e:
        return [], '汇总异常: %s: %s' % (type(e).__name__, e)

    info = movie.info
    if info is None:
        return [], '汇总后仍无数据'

    nfo_path = os.path.join(spath, 'movie.nfo')
    if os.path.exists(nfo_path):
        try:
            root = ET.parse(nfo_path).getroot()
        except ET.XMLSyntaxError:
            return [], '原 nfo 损坏，跳过（避免破坏）'
    else:
        root = ET.Element('movie')
        ET.SubElement(root, 'title').text = info.nfo_title or info.title or num_id

    filled = []
    if _fill_text(root, 'plot', info.plot):
        filled.append('简介')
    if _fill_text(root, 'rating', info.score):
        filled.append('评分')
    if _fill_text(root, 'runtime', info.duration):
        filled.append('时长')
    if _fill_text(root, 'premiered', info.publish_date):
        filled.append('发行日期')
    if _fill_text(root, 'studio', info.producer):
        filled.append('厂牌')
    n_actor = _fill_actors(root, info.actress)
    if n_actor:
        filled.append('演员×%d' % n_actor)
    if _upgrade_censor(root, info.uncensored):
        filled.append('打码升级')

    # 封面：只在缺图时下载
    if with_cover:
        fanart = os.path.join(spath, 'fanart.jpg')
        if not os.path.exists(os.path.join(spath, 'poster.jpg')):
            covers = getattr(info, 'covers', None) or ([info.cover] if info.cover else [])
            big = getattr(info, 'big_covers', None) or ([info.big_cover] if info.big_cover else [])
            if covers or big:
                try:
                    from javsp.__main__ import download_cover
                    got = download_cover(covers, fanart, big)
                    if got:
                        filled.append('封面')
                    # 生成 poster：从 fanart 缩出竖版
                    if got and os.path.exists(fanart):
                        try:
                            from PIL import Image
                            img = Image.open(fanart)
                            w, h = img.size
                            # Jellyfin 竖版海报比例约 2:3
                            target_w = int(h * 2 / 3)
                            left = max(0, (w - target_w) // 2)
                            box = (left, 0, min(w, left + target_w), h)
                            img.crop(box).save(os.path.join(spath, 'poster.jpg'))
                            filled.append('poster')
                        except Exception:
                            pass
                except Exception:
                    pass

    if filled:
        _save(root, nfo_path)
    return filled, None


def run_apply(args, todos):
    """批量补刮"""
    targets = todos[:args.limit] if args.limit else todos
    print('开始补刮: %d 个目录%s\n' % (len(targets),
          '（限 %d 个，试跑）' % args.limit if args.limit else ''))
    import time
    t0 = time.time()
    ok = same = fail = 0
    failures = []
    for i, item in enumerate(targets, 1):
        filled, err = _process_one(item, with_cover=not args.no_cover)
        if err:
            fail += 1
            failures.append((item['id'], err))
            print('  [%d/%d] %-12s ❌ %s' % (i, len(targets), item['id'], err))
        elif filled:
            ok += 1
            print('  [%d/%d] %-12s ✅ %s' % (i, len(targets), item['id'], ', '.join(filled)))
        else:
            same += 1
            print('  [%d/%d] %-12s ─ 源里也没有' % (i, len(targets), item['id'])),
            print()
    dt = time.time() - t0
    print('\n=== 结果 ===')
    print('  补齐: %d' % ok)
    print('  没补到: %d' % same)
    print('  失败: %d' % fail)
    print('  耗时: %.1f 分钟' % (dt / 60))
    if failures:
        print('\n失败清单:')
        for num, err in failures[:20]:
            print('  %-14s %s' % (num, err))
    return 0


def main():
    ap = argparse.ArgumentParser(description='统计库里需要补刮的影片（只读，不联网）')
    ap.add_argument('root', help='库根目录，例如 D:\\JAV')
    ap.add_argument('--list', action='store_true', help='列出每个待补目录及其缺口')
    ap.add_argument('--apply', action='store_true', help='真正补刮（联网抓取并写回 nfo）')
    ap.add_argument('--limit', type=int, default=0, help='只处理前 N 个（试跑用）')
    ap.add_argument('--no-cover', action='store_true', help='不补封面，只补 nfo 字段')
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        print('目录不存在: %s' % args.root)
        return 1
    todos, skipped = scan(args.root)
    if args.apply:
        return run_apply(args, todos)
    print('库: %s\n' % args.root)

    # 总量
    total_dirs = len(todos) + skipped
    print('影片目录总数: %d' % total_dirs)
    print('  信息完整，无需处理: %d' % skipped)
    print('  需要补刮:           %d\n' % len(todos))

    if not todos:
        print('无需处理。')
        return 0

    # 缺口分布
    gaps = Counter()
    for t in todos:
        for m in t['missing']:
            gaps[m] += 1
        if t['censor_unknown']:
            gaps['打码情况未知（可尝试升级）'] += 1
    print('缺口分布（一个目录可能缺多项）:')
    for k, v in gaps.most_common():
        print('  %-24s %4d 个 (%.0f%%)' % (k, v, 100 * v / len(todos)))

    # 番号提取情况
    no_id = [t for t in todos if not t['id']]
    print('\n番号提取:')
    print('  能提取: %d' % (len(todos) - len(no_id)))
    print('  提取不到: %d' % len(no_id))
    for t in no_id[:5]:
        print('      %s' % t['dir'][-56:])

    # 分层：缺得少的 / 缺得多的
    light = [t for t in todos if len(t['missing']) <= 2]
    heavy = [t for t in todos if len(t['missing']) > 2]
    print('\n按缺口数量:')
    print('  只缺 1-2 项: %d' % len(light))
    print('  缺 3 项以上: %d' % len(heavy))

    if args.list:
        print('\n待补目录清单:')
        for t in todos:
            print('  %-52s %s' % (os.path.dirname(t['dir'])[-24:] + '/' + os.path.basename(t['dir'])[:26],
                                  ', '.join(t['missing'])))
    else:
        print('\n想看完整清单加 --list')

    print('\n预估: 每部约 1.5 秒（并发抓取），共约 %d 分钟' % max(1, len(todos) * 3 // 2 // 60))
    return 0


if __name__ == '__main__':
    sys.exit(main())
