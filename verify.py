#!/usr/bin/env python3
"""JavSP 改动验证工具

分三层验证，越往下越接近"真的有用"：

  quick   静态 + 日志链路 + 非交互流程冒烟     （不联网，几秒）
  e2e     真实抓取一部影片，校验产物与源清理    （需能访问站点，约 30~60 秒）
  audit   扫描输出目录，统计影片目录完整度，并按原因归类日志里的失败

用法（在仓库根目录执行）：
  .venv\\Scripts\\python.exe verify.py
  .venv\\Scripts\\python.exe verify.py e2e
  .venv\\Scripts\\python.exe verify.py e2e --keep
  .venv\\Scripts\\python.exe verify.py audit "D:\\JAV"
"""
import argparse
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

REPO = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(REPO, '.venv', 'Scripts', 'python.exe')
PY = VENV_PY if os.path.isfile(VENV_PY) else sys.executable
LOG = os.path.join(REPO, 'JavSP.log')
VIDEO_EXT = {'.mp4', '.mkv', '.avi', '.wmv', '.mov', '.m4v', '.ts', '.iso', '.rmvb',
             '.flv', '.webm', '.mpg', '.mpeg', '.3gp', '.f4v', '.vob', '.m2ts', '.strm'}

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass


class Report:
    def __init__(self):
        self.items = []

    def check(self, name, ok, detail=''):
        self.items.append((name, bool(ok), detail))
        print(('  [PASS] ' if ok else '  [FAIL] ') + name + (('  -> ' + str(detail)) if detail else ''))
        return bool(ok)

    def info(self, text):
        print('  [info] ' + text)

    def summary(self):
        bad = [i for i in self.items if not i[1]]
        print('\n=== %d 项检查，%d 通过，%d 失败 ===' % (len(self.items), len(self.items) - len(bad), len(bad)))
        for name, _, detail in bad:
            print('    失败: %s  %s' % (name, detail))
        return 0 if not bad else 1


def run_javsp(args, timeout=300, env_extra=None):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
    if env_extra:
        env.update(env_extra)
    tmp_log = None
    if 'JAVSP_LOG_FILE' not in env:
        # 验证跑的日志写到一次性临时文件，不要去污染你自己的 JavSP.log；
        # 子进程无论正常结束还是超时都删除它
        fd, tmp_log = tempfile.mkstemp(prefix='javsp-verify-', suffix='.log')
        os.close(fd)
        env['JAVSP_LOG_FILE'] = tmp_log
    try:
        return subprocess.run([PY, '-m', 'javsp'] + args, cwd=REPO, env=env,
                              capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=timeout)
    finally:
        if tmp_log:
            try:
                os.remove(tmp_log)
            except OSError:
                pass


def find_movie_dirs(root):
    """含 movie.nfo 的目录视为一个影片目录"""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        if 'movie.nfo' in filenames:
            found.append(dirpath)
    return sorted(found)


def read_text(path, limit=200000):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read(limit)
    except OSError:
        return ''


# ---------------------------------------------------------------- quick

def quick():
    # 所有临时产物都放在这一个临时目录下，退出（正常返回或异常）时统一清理
    with tempfile.TemporaryDirectory(prefix='javsp-verify-') as work:
        return _quick(work)


def _quick(work):
    r = Report()
    os.chdir(REPO)

    print('== 1. 运行环境 ==')
    r.info('python %s' % sys.version.split()[0])
    for mod in ('requests', 'cloudscraper', 'PIL', 'lxml', 'pydantic', 'tqdm', 'confz', 'colorama'):
        try:
            m = __import__(mod)
            r.check('依赖可导入: %s' % mod, True, getattr(m, '__version__', ''))
        except Exception as e:
            r.check('依赖可导入: %s' % mod, False, e)

    print('\n== 2. 配置 ==')
    try:
        from javsp.config import Cfg
        cfg = Cfg()
        r.check('config.yml 能加载', True)
        pat = cfg.summarizer.path.output_folder_pattern
        r.check('输出模板不含 #整理完成', '#整理完成' not in pat, pat)
        r.check('代理已配置', cfg.network.proxy_server is not None, str(cfg.network.proxy_server))
        r.check('非交互开关存在', hasattr(cfg.other, 'interactive'), 'interactive=%s' % cfg.other.interactive)
        r.check('手动确认番号开关存在', hasattr(cfg.scanner, 'manual'), 'manual=%s' % cfg.scanner.manual)
    except Exception as e:
        r.check('config.yml 能加载', False, repr(e)[:200])

    print('\n== 2.5 特殊标记（-U/-C/-UC）==')
    try:
        from javsp.config import Cfg as _Cfg
        from javsp.datatype import Movie
        nfo_cfg = _Cfg().summarizer.nfo
        m = Movie('ABF-213')
        m.files = ['D:/jav/ABF-213-UC.mp4']
        r.check('能识别 -UC 标记', m.attr_str == '-UC', m.attr_str)
        r.check('nfo.attr_tags 开关存在', hasattr(nfo_cfg, 'attr_tags'), str(nfo_cfg.attr_tags))
        r.check('标记文本已配置', bool(nfo_cfg.attr_tag_names), str(dict(nfo_cfg.attr_tag_names)))
        from javsp.datatype import MovieInfo, censor_text
        opts = _Cfg().summarizer.censor_options_representation
        for val, attr, idx in ((True, '', 0), (False, '', 1), (None, '', 2),
                               (False, '-U', 0), (False, '-C', 1)):
            mi = MovieInfo('ABC-123')
            mi.uncensored = val
            got = censor_text(mi, attr)
            r.check('{censor} 映射 uncensored=%s attr=%s' % (val, attr or '-'),
                    idx < len(opts) and got == opts[idx], got)
    except Exception as e:
        r.check('特殊标记自检', False, repr(e)[:160])

    print('\n== 2.6 优雅停止 ==')
    try:
        import os as _os
        from javsp.func import stop_requested
        _os.environ.pop('JAVSP_STOP_FILE', None)
        r.check('没有停止标记时返回 False', stop_requested() is False)
    except Exception as e:
        r.check('优雅停止自检', False, repr(e)[:160])

    print('\n== 3. 改动的文件能编译 ==')
    targets = ['javsp/log.py', 'javsp/__main__.py', 'javsp/datatype.py',
               'javsp/web/base.py', 'javsp/func.py', 'javsp/config.py', 'panel/panel.py']
    for rel in targets:
        path = os.path.join(REPO, rel)
        try:
            py_compile.compile(path, doraise=True)
            r.check('编译: %s' % rel, True)
        except Exception as e:
            r.check('编译: %s' % rel, False, str(e)[:200])

    print('\n== 4. 日志链路（文件 + 过滤 + 级别）==')
    tmp = os.path.join(work, 'tmp')
    os.makedirs(tmp)
    logfile = os.path.join(tmp, 'JavSP.log')
    code = (
        "import logging, sys\n"
        "from javsp.log import setup_logging\n"
        "setup_logging()\n"
        "logging.getLogger('javsp.verify').info('MARKER-INFO')\n"
        "logging.getLogger('javsp.verify').debug('MARKER-DEBUG')\n"
        "logging.getLogger('urllib3').info('NOISE-SHOULD-BE-FILTERED')\n"
    )
    res = subprocess.run([PY, '-c', code], cwd=REPO, capture_output=True, text=True,
                         encoding='utf-8', errors='replace',
                         env=dict(os.environ, JAVSP_LOG_FILE=logfile, JAVSP_LOG_LEVEL='INFO'))
    console = (res.stdout or '') + (res.stderr or '')
    body = read_text(logfile)
    r.check('控制台出现 INFO', 'MARKER-INFO' in console)
    r.check('控制台不输出 DEBUG（级别 INFO）', 'MARKER-DEBUG' not in console)
    r.check('日志文件已生成', os.path.isfile(logfile), logfile)
    # 文件与控制台同一级别开关：默认 INFO，DEBUG 要靠 JAVSP_LOG_LEVEL 打开
    r.check('文件默认不写 DEBUG', 'MARKER-DEBUG' not in body)
    r.check('文件里有 INFO', 'MARKER-INFO' in body)
    r.check('依赖库噪音被过滤', 'NOISE-SHOULD-BE-FILTERED' not in console + body)

    # JAVSP_LOG_LEVEL=DEBUG 时文件要能记下 DEBUG
    logfile_dbg = os.path.join(tmp, 'JavSP-debug.log')
    subprocess.run([PY, '-c', code], cwd=REPO, capture_output=True, text=True,
                   encoding='utf-8', errors='replace',
                   env=dict(os.environ, JAVSP_LOG_FILE=logfile_dbg, JAVSP_LOG_LEVEL='DEBUG'))
    r.check('JAVSP_LOG_LEVEL=DEBUG 时文件有 DEBUG',
            'MARKER-DEBUG' in read_text(logfile_dbg))

    # 历史日志：每轮一个文件，超出保留上限的自动清理
    import javsp.log as _log
    _tmp_base = _log._base_dir
    _hist_root = os.path.join(work, 'history')
    os.makedirs(_hist_root)
    try:
        _log._base_dir = lambda: _hist_root
        _lp = os.path.join(_hist_root, 'JavSP.log')
        _hd = os.path.join(_hist_root, 'logs')
        open(_lp, 'w', encoding='utf-8').write('RUN-ONE\n')
        _a = _log.archive_previous_run(_lp)
        r.check('上一轮日志已归档到 logs/',
                bool(_a) and os.path.isdir(_hd) and os.path.basename(_a).startswith('JavSP-'),
                _a)
        r.check('归档后当前日志被清空', not os.path.exists(_lp))
        r.check('空日志不归档', _log.archive_previous_run(_lp) is None)
        for _i in range(_log.LOG_KEEP_RUNS + 3):
            open(_lp, 'w', encoding='utf-8').write('R%d\n' % _i)
            _log.archive_previous_run(_lp)
        r.check('历史日志只保留最近 %d 轮' % _log.LOG_KEEP_RUNS,
                len([n for n in os.listdir(_hd) if n.endswith('.log')]) == _log.LOG_KEEP_RUNS,
                len(os.listdir(_hd)))
    finally:
        _log._base_dir = _tmp_base

    print('\n== 5. 面板的 \\r 语义 ==')
    sys.path.insert(0, os.path.join(REPO, 'panel'))
    import panel
    panel.LOG_FILE = os.path.join(tmp, 'panel.log')
    r.check('面板有优雅停止', callable(getattr(panel, 'stop_job', None)))
    # 面板是"出问题时用来排查的工具"，不能因为拿几条日志文案就被 tqdm 之类的绑死
    import javsp.messages as _msgs
    r.check('日志文案来自零依赖模块', panel.MSG is _msgs.MSG)
    r.check('messages 模块无第三方依赖',
            set(_msgs.__dict__) - {'__name__', '__doc__', '__package__', '__loader__',
                                   '__spec__', '__file__', '__cached__', '__builtins__',
                                   'MSG'} == set(), sorted(_msgs.__dict__.keys())[:5])
    r.check('面板有强制结束', callable(getattr(panel, 'force_stop', None)))

    # 前端拆成独立文件后，资源都要在、且 index.html 引用它们
    _pdir = os.path.join(REPO, 'panel')
    for _name in ('index.html', 'style.css', 'js/main.js'):
        r.check('前端文件存在: %s' % _name,
                os.path.isfile(os.path.join(_pdir, _name)))
    try:
        _idx = open(os.path.join(_pdir, 'index.html'), encoding='utf-8').read()
        r.check('index.html 以 ES Module 引用 main.js',
                'type="module" src="/js/main.js"' in _idx)
        r.check('index.html 引用 style.css', 'href="/style.css"' in _idx)
        r.check('index.html 不再内联样式', '<style>' not in _idx)
        r.check('index.html 不再有内联 onclick（改用事件委托）',
                'onclick=' not in _idx)
        _js = open(os.path.join(_pdir, 'js', 'main.js'), encoding='utf-8').read()
        r.check('main.js 有轮询逻辑', 'async function tick' in _js)
        # 静态文件服务只放行 js/ 下的纯文件名，防止把面板自己的状态/日志读出去
        _re = panel.Handler.JS_PATH
        r.check('静态服务放行 /js/main.js', bool(_re.match('/js/main.js')))
        r.check('静态服务拒绝路径穿越',
                not _re.match('/js/../panel-state.json')
                and not _re.match('/js/sub/x.js')
                and not _re.match('/js/panel.log'))
    except OSError as e:
        r.check('前端文件可读', False, repr(e)[:100])

    cases = [
        ('CRLF 换行', ['a\r\nb\r\n'], 'a\nb\n'),
        ('进度条覆盖只留最后一帧', ['x  1%\r', 'x 50%\r', 'x100%\n'], 'x100%\n'),
        ('跨块的 \\r + \\n', ['p\r', '\nq\r\n'], 'p\nq\n'),
        ('末尾无换行', ['tail'], 'tail\n'),
        ('混合信息与进度条', ['INFO:start\r\nb.jpg 1%\r', 'b.jpg 99%\r\n', 'INFO:done\r\n'],
         'INFO:start\nb.jpg 99%\nINFO:done\n'),
    ]
    for name, chunks, expect in cases:
        lf = panel.LineFeed()
        panel.state['logs'] = []
        panel.state['chars'] = 0
        for c in chunks:
            lf.feed(c)
        lf.done()
        got = ''.join(panel.state['logs'])
        r.check('面板输出: %s' % name, got == expect, repr(got))

    # 多进程并行时，每一路要保留自己的前缀和半行状态
    a = panel.LineFeed('[#1] ')
    b = panel.LineFeed('[#2] ')
    panel.state['logs'] = []
    panel.state['chars'] = 0
    a.feed('A-第一行\r\nA-第二')
    b.feed('B-第一行\r\n')
    a.feed('行\r\n')
    a.done()
    b.done()
    got = ''.join(panel.state['logs'])
    r.check('多进程日志不串行',
            got == '[#1] A-第一行\n[#2] B-第一行\n[#1] A-第二行\n', repr(got))

    # 运行报告的解析器：面板靠它出进度和失败清单，文案契约变了要立刻暴露
    rec = panel.RunRecorder({'workers': 3, 'started_at': 0})
    for shard, line in (
            (0, '2026-12-12 04:16:09,100 INFO    : 扫描影片文件：共找到 118 部影片'),
            (0, '2026-12-12 04:16:09,200 INFO    : 分片 1/3: 本进程负责 51/118 部'),
            (1, '2026-12-12 04:16:09,300 INFO    : 分片 2/3: 本进程负责 28/118 部'),
            (0, '2026-12-12 04:16:10,000 INFO    : 正在整理: a.mp4'),
            (0, '2026-12-12 04:16:20,000 INFO    : 整理完成，相关文件已保存到: D:/x/a'),
            (1, '2026-12-12 04:16:21,000 INFO    : 正在整理: b.mp4'),
            (1, '2026-12-12 04:16:22,000 ERROR   : 整理失败: 下载封面图片失败')):
        rec.feed(shard, line)
    snap = rec.snapshot()
    r.check('报告统计成功数', snap['ok'] == 1, snap)
    r.check('报告统计失败数', snap['failed'] == 1, snap)
    r.check('分片负责数累加', snap['total'] == 79, snap)
    r.check('失败项归属正确分片',
            rec.failures and rec.failures[0]['shard'] == 2
            and rec.failures[0]['file'] == 'b.mp4'
            and rec.failures[0]['reason'] == '下载封面图片失败', rec.failures)

    # 日志措辞一旦与 javsp/log.py 的 MSG 脱节，解析会静默归零。
    # 这里模拟"javsp 改了措辞但面板没跟上"，确认结果可被识别而不是假装成功。
    from javsp.log import MSG
    broken = panel.RunRecorder({'workers': 1, 'started_at': 0})
    broken.feed(0, MSG['movie_start'].format(files='a.mp4'))
    drifted = MSG['movie_ok'].format(path='D:/x').replace('整理完成', '整理完毕')
    broken.feed(0, drifted)
    snap_broken = broken.snapshot()
    r.check('措辞漂移时统计会归零（可被 parse_suspect 捕获）',
            snap_broken['started'] == 1 and snap_broken['ok'] == 0, snap_broken)

    # 目标目录冲突：整目录去重，保证"一个文件夹一部影片"，nfo 不会被覆盖
    from javsp.datatype import Movie as _Movie
    d = os.path.join(work, 'collision')
    os.makedirs(d)

    def _mk(name):
        m = _Movie('ABC-123')
        m.files = [os.path.join(d, name)]
        m.save_dir = d
        m.basename = 'ABC-123'
        m.nfo_file = os.path.join(d, 'movie.nfo')
        m.fanart_file = os.path.join(d, 'fanart.jpg')
        m.poster_file = os.path.join(d, 'poster.jpg')
        return m

    open(os.path.join(d, 'OTHER-999.mp4'), 'wb').write(b'x')
    r.check('目录里是别的影片时复用', _mk('a.mp4').resolve_collision() is False)
    open(os.path.join(d, 'ABC-123.mp4'), 'wb').write(b'x')
    m2 = _mk('b.mp4')
    moved = m2.resolve_collision()
    r.check('同名影片已存在时另起目录', moved is True and m2.save_dir.endswith('-2'), m2.save_dir)
    r.check('改名后 nfo 跟着搬', m2.nfo_file.startswith(m2.save_dir), m2.nfo_file)

    # 失败的整理不能在库里留下空壳目录（只有封面/nfo、没有视频）
    root = os.path.join(work, 'cleanup')
    os.makedirs(root)
    sub = os.path.join(root, '女优A', '[X-1] 标题')
    os.makedirs(sub)
    open(os.path.join(sub, 'fanart.jpg'), 'wb').write(b'x')
    mf = _Movie('X-1')
    mf.files = [os.path.join(root, 'a.mp4')]
    mf.save_dir = sub
    mf.basename = 'X-1'
    mf.fanart_file = os.path.join(sub, 'fanart.jpg')
    mf.cleanup_failed(created_dir=True, output_root=root)
    r.check('失败时删掉新建的空壳目录', not os.path.exists(sub))
    r.check('顺带清空的上层目录', not os.path.exists(os.path.join(root, '女优A')))
    r.check('不越过输出根目录', os.path.isdir(root))

    keep = os.path.join(root, '有视频')
    os.makedirs(keep)
    open(os.path.join(keep, 'X-1.mp4'), 'wb').write(b'x')
    mk = _Movie('X-1')
    mk.files = [os.path.join(root, 'b.mp4')]
    mk.save_dir = keep
    mk.basename = 'X-1'
    mk.cleanup_failed(created_dir=True, output_root=root)
    r.check('视频已落盘时保留目录', os.path.isdir(keep), os.listdir(keep))

    # 多版本（同番号的 -U/-C 不同版本）整理到同一目录，供 Jellyfin 切换。
    # 版本名的映射关系已在上面的分片段覆盖，这里只验证落盘与重跑行为。
    dv = os.path.join(work, 'multi')
    os.makedirs(dv)
    ov = os.path.join(dv, 'out')
    os.makedirs(ov)
    srcs = []
    for n in ('A-1.mp4', 'A-1-U.mp4', 'A-1-C.mp4'):
        p_ = os.path.join(dv, n)
        open(p_, 'wb').write(b'x' * 10)
        srcs.append(p_)
    mv = _Movie('A-1')
    mv.files = srcs
    mv.multi_version = True
    mv.save_dir = ov
    mv.basename = 'A-1'
    mv.rename_files()
    r.check('三个版本落同一目录',
            sorted(os.listdir(ov)) == ['A-1 - 中字.mp4', 'A-1 - 原版.mp4', 'A-1 - 无码.mp4'],
            sorted(os.listdir(ov)))

    # 多版本重跑：源文件仍是带版本标记的那一组，应原地覆盖而不是堆出 -2、-3
    mvr = _Movie('A-1')
    mvr.files = [os.path.join(dv, 'n1.mp4'), os.path.join(dv, 'n2.mp4')]
    for f_, tag_ in zip(mvr.files, ('', '-U')):
        open(f_, 'wb').write(b'y')
        # 版本名按文件名算，这里要让它们对应上已有的"原版"和"无码"
        os.rename(f_, os.path.join(dv, 'A-1%s.mp4' % tag_))
    mvr.files = [os.path.join(dv, 'A-1.mp4'), os.path.join(dv, 'A-1-U.mp4')]
    mvr.multi_version = True
    mvr.save_dir = ov
    mvr.basename = 'A-1'
    r.check('多版本重跑不另起目录', mvr.resolve_collision() is False)
    mvr.rename_files()
    r.check('多版本重跑不堆重复文件',
            len(os.listdir(ov)) == 3, sorted(os.listdir(ov)))

    # 版本名算出同一个名字时不能互相覆盖（宁可加 -2 也不能丢文件）
    ov3 = os.path.join(dv, 'out3')
    os.makedirs(ov3)
    same = []
    for n in ('s1.mp4', 's2.mp4'):
        p_ = os.path.join(dv, n)
        open(p_, 'wb').write(n.encode())
        same.append(p_)
    mvs = _Movie('A-1')
    mvs.files = same
    mvs.multi_version = True
    mvs.save_dir = ov3
    mvs.basename = 'A-1'
    mvs.rename_files()
    got = sorted(os.listdir(ov3))
    r.check('同版本名不互相覆盖', len(got) == 2, got)
    r.check('两个源文件内容都在',
            sorted(open(os.path.join(ov3, f), 'rb').read() for f in got)
            == [b's1.mp4', b's2.mp4'], got)

    # 覆盖同名版本时，中途失败不能把旧文件弄丢（先临时名再替换）
    ov4 = os.path.join(dv, 'out4')
    os.makedirs(ov4)
    for tag_ in ('原版', '无码'):
        open(os.path.join(ov4, 'A-1 - ' + tag_ + '.mp4'), 'wb').write(b'OLD')
    src4 = []
    for n in ('A-1.mp4', 'A-1-U.mp4'):
        p_ = os.path.join(dv, n)
        open(p_, 'wb').write(b'NEW')
        src4.append(p_)
    mv4 = _Movie('A-1')
    mv4.files = src4
    mv4.multi_version = True
    mv4.save_dir = ov4
    mv4.basename = 'A-1'
    import shutil as _sh4
    _orig_move = _sh4.move
    _state = {'n': 0}

    def _flaky(a, b, *args, **kw):
        _state['n'] += 1
        if _state['n'] == 2:
            raise OSError('模拟磁盘满')
        return _orig_move(a, b, *args, **kw)

    _sh4.move = _flaky
    try:
        mv4.rename_files()
    except Exception:
        pass
    finally:
        _sh4.move = _orig_move
    survived = [f for f in os.listdir(ov4) if open(os.path.join(ov4, f), 'rb').read() == b'OLD']
    r.check('覆盖中途失败仍保住旧文件', len(survived) == 1, sorted(os.listdir(ov4)))

    # 多版本目录失败清理：已有版本文件属于成品，nfo 不能删
    ov2 = os.path.join(dv, 'out2')
    os.makedirs(ov2)
    open(os.path.join(ov2, 'A-1 - 原版.mp4'), 'wb').write(b'v')
    open(os.path.join(ov2, 'movie.nfo'), 'wb').write(b'GOOD')
    mvf = _Movie('A-1')
    mvf.files = [os.path.join(dv, 'z.mp4')]
    mvf.multi_version = True
    mvf.save_dir = ov2
    mvf.basename = 'A-1'
    mvf.nfo_file = os.path.join(ov2, 'movie.nfo')
    mvf.cleanup_failed(created_dir=False)
    r.check('多版本目录失败时保留 nfo',
            os.path.exists(os.path.join(ov2, 'movie.nfo')), sorted(os.listdir(ov2)))

    # 库修复类脚本直接改写已有 nfo，出错不可逆：验证"备份存在 + 无临时文件残留"
    try:
        import subprocess as _sp
        _td = os.path.join(work, 'fix_tool')
        os.makedirs(_td)
        # 目录名要带 -U 标记：fix_censor 是按目录名判断该片应为无码还是中字的
        _mv = os.path.join(_td, '某女优', '[X-1-U] 测试')
        os.makedirs(_mv)
        _nfo = os.path.join(_mv, 'movie.nfo')
        _orig = ('<movie><title>t</title><genre>无码</genre>'
                 '<tag>无码</tag><tag>有码</tag></movie>')
        open(_nfo, 'w', encoding='utf-8').write(_orig)
        _tool = os.path.join(REPO, 'tools', 'fix_censor.py')
        _r = _sp.run([sys.executable, _tool, _td, '--apply'],
                     capture_output=True, cwd=REPO, timeout=120)
        _bak = _nfo + '.bak'
        r.check('修复脚本生成备份文件', os.path.isfile(_bak))
        r.check('备份内容与原文一致',
                os.path.isfile(_bak)
                and open(_bak, encoding='utf-8').read().strip() == _orig,
                open(_bak, encoding='utf-8').read()[:60] if os.path.isfile(_bak) else '无备份')
        r.check('修复后无临时文件残留',
                not os.path.exists(_nfo + '.tmp'), os.listdir(_mv))
    except Exception as e:
        r.check('库修复脚本安全性', False, repr(e)[:160])

    print('\n== 6. 非交互冒烟（空目录，不联网）==')
    scan = os.path.join(tmp, 'scan')
    out = os.path.join(tmp, 'out')
    os.makedirs(scan, exist_ok=True)
    try:
        res = run_javsp(['--oscanner.input_directory', scan,
                         '--osummarizer.path.output_root', out,
                         '--oother.interactive', 'false',
                         '--oother.check_update', 'false'], timeout=180)
        text = (res.stdout or '') + (res.stderr or '')
        r.check('退出码为 1（空目录）', res.returncode == 1, res.returncode)
        r.check('输出含"未找到影片文件"', '未找到影片文件' in text)
        r.check('输出含"输出文件夹"', '输出文件夹' in text)
    except subprocess.TimeoutExpired:
        r.check('非交互冒烟', False, '超时（可能卡在交互确认或目录选择框）')

    print('\n== 7. 分片（并行）==')
    try:
        from javsp.func import shard_movies

        class _M:
            def __init__(self, name):
                self.files = [name]

        ms = [_M('m%02d.mp4' % i) for i in range(10)]
        parts = [shard_movies(ms, i, 3) for i in range(3)]
        names = [f.files[0] for p in parts for f in p]
        r.check('分片不重不漏', len(names) == 10 and len(set(names)) == 10,
                '各片 %s' % [len(p) for p in parts])
        r.check('分片结果可重复',
                [f.files[0] for f in shard_movies(ms, 1, 3)] == [f.files[0] for f in parts[1]])
        late = [f.files[0] for f in shard_movies(ms[:6], 1, 3)]
        r.check('晚启动也不漏片', set(late) <= set(names), late)
        r.check('count=1 时原样返回', len(shard_movies(ms, 0, 1)) == 10)

        # 同一部片的不同版本（-U/-C）应合并成一部，整理到同一个影片目录
        from javsp.datatype import version_label
        r.check('原版版本名', version_label('ABF-213.mp4', 'ABF-213') == '原版')
        r.check('中字版本名', version_label('ABF-213-C.mp4', 'ABF-213') == '中字')
        r.check('无码+中字版本名', version_label('ABF-213-UC.mp4', 'ABF-213') == '无码+中字')
        # 版本文件名格式只有一处定义，改名与识别共用，避免改一端后重跑认不出已有版本
        from javsp.datatype import version_filename, VERSION_SEPARATOR
        r.check('版本文件名格式统一',
                version_filename('A-1', '无码', '.mp4') == 'A-1' + VERSION_SEPARATOR + '无码.mp4',
                version_filename('A-1', '无码', '.mp4'))
    except Exception as e:
        r.check('分片自检', False, repr(e)[:160])

    return r.summary()


# ---------------------------------------------------------------- e2e

def e2e(code='CAWD-764', keep=False, twice=False):
    tmp = tempfile.mkdtemp(prefix='javsp-e2e-')
    try:
        result = _e2e(tmp, code, twice)
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)
    if keep:
        print('\n产物保留在: %s' % tmp)
    return result


def _e2e(tmp, code, twice):
    r = Report()
    os.chdir(REPO)
    scan = os.path.join(tmp, 'scan')
    out = os.path.join(tmp, 'out')
    os.makedirs(scan)
    src = os.path.join(scan, code + '.mp4')
    with open(src, 'wb') as f:
        f.write(b'x')

    print('== 真实抓取 %s（扫描目录 %s）==' % (code, scan))
    try:
        res = run_javsp(['--oscanner.input_directory', scan,
                         '--oscanner.minimum_size', '0B',
                         '--oscanner.manual', 'true',
                         '--osummarizer.path.output_root', out,
                         '--osummarizer.path.output_folder_pattern', '{actress}/[{num}] {title}',
                         '--oother.interactive', 'false',
                         '--oother.check_update', 'false'], timeout=600)
    except subprocess.TimeoutExpired:
        r.check('抓取在 10 分钟内结束', False, '超时')
        return r.summary()

    text = (res.stdout or '') + (res.stderr or '')
    r.check('退出码 0', res.returncode == 0, res.returncode)
    r.check('跳过人工确认（非交互）', '非交互模式' in text)
    r.check('日志出现"整理完成"', '整理完成' in text)
    r.check('没有"整理失败"', '整理失败' not in text)
    r.check('源文件已移走', not os.path.exists(src))

    dirs = find_movie_dirs(out)
    r.check('生成 1 个影片目录', len(dirs) == 1, dirs[0] if dirs else '无')
    if dirs:
        d = dirs[0]
        names = os.listdir(d)
        r.check('目录名含番号', code in os.path.basename(d), os.path.basename(d))
        r.check('有视频文件', any(os.path.splitext(n)[1].lower() in VIDEO_EXT for n in names))
        r.check('有 movie.nfo', 'movie.nfo' in names)
        r.check('有 poster.jpg', 'poster.jpg' in names)
        r.check('有 fanart.jpg', 'fanart.jpg' in names)
        ef = os.path.join(d, 'extrafanart')
        pics = [n for n in os.listdir(ef)] if os.path.isdir(ef) else []
        r.check('有剧照', len(pics) >= 1, '%d 张' % len(pics))
        nfo = read_text(os.path.join(d, 'movie.nfo'))
        r.check('nfo 内番号正确', code in nfo)
        r.check('nfo 有唯一编号字段', 'type="num"' in nfo, 'uniqueid type=num')
        r.check('nfo 有标题', '<title>' in nfo)
        # 视频不为 0 字节（用临时目录里的 3 字节源文件，这里只验证已搬过来）
        vids = [n for n in names if os.path.splitext(n)[1].lower() in VIDEO_EXT]
        if vids:
            r.check('视频已落盘', os.path.getsize(os.path.join(d, vids[0])) > 0)

    print('\n-- 对这次产物做一次完整度审计 --')
    audit_dir(out, r)

    if twice and dirs:
        print('\n== 重跑同一部片：应生成 -2 而不是覆盖 ==')
        with open(src, 'wb') as f:
            f.write(b'y')
        try:
            res2 = run_javsp(['--oscanner.input_directory', scan,
                              '--oscanner.minimum_size', '0B',
                              '--oscanner.manual', 'true',
                              '--osummarizer.path.output_root', out,
                              '--osummarizer.path.output_folder_pattern', '{actress}/[{num}] {title}',
                              '--oother.interactive', 'false',
                              '--oother.check_update', 'false'], timeout=600)
        except subprocess.TimeoutExpired:
            r.check('重跑在 10 分钟内结束', False, '超时')
            return r.summary()
        r.check('重跑退出码 0', res2.returncode == 0, res2.returncode)
        dirs2 = find_movie_dirs(out)
        r.check('仍然只有 1 个影片目录（复用同一个）', len(dirs2) == 1, len(dirs2))
        vids = sorted(n for n in os.listdir(dirs2[0])
                      if os.path.splitext(n)[1].lower() in VIDEO_EXT)
        r.check('生成了 -2 副本', any('-2' in v for v in vids), vids)
        r.check('原文件仍在（没被覆盖）', any(v == code + '.mp4' for v in vids), vids)

    return r.summary()


# ---------------------------------------------------------------- netcheck

def netcheck(as_json=False):
    """开工前自检：代理是否通、出口是不是日本、关键站点是否可达

    判定"通过"的条件：出口 IP 能拿到、国家是 JP、mgstage 能 200。
    其它站点（javlib/javdb/javbus）本身有反爬，只作参考不判失败。
    """
    import json as _json
    import requests

    result = {'ok': False, 'proxy': None, 'ip': None, 'country': None,
              'city': None, 'sites': [], 'errors': []}

    try:
        from javsp.config import Cfg
        p = Cfg().network.proxy_server
        result['proxy'] = str(p) if p else None
    except Exception as e:
        result['errors'].append('读取配置失败: %s' % repr(e)[:120])

    proxies = None
    if result['proxy']:
        proxies = {'http': result['proxy'], 'https': result['proxy']}
        # 先看代理端口本身通不通，用来区分"Clash 没开"和"Clash 开着但出不去"
        try:
            from urllib.parse import urlparse as _urlparse
            import socket as _socket
            pu = _urlparse(result['proxy'])
            host = pu.hostname or '127.0.0.1'
            port = pu.port or 7890
            with _socket.create_connection((host, port), timeout=3):
                result['proxy_reachable'] = True
        except Exception as e:
            result['proxy_reachable'] = False
            result['errors'].append('代理端口不可达: %s' % repr(e)[:100])
    ua = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                        '(KHTML, like Gecko) Chrome/126.0 Safari/537.36'}

    # 1) 出口 IP / 国家
    # 优先用 ipify + ipinfo：它们跟随默认路由，和多数刮削站点一致。
    # cloudflare 的 trace 在规则模式下常被单独分流（比如走香港），只作兜底。
    try:
        r = requests.get('https://api.ipify.org', headers=ua, proxies=proxies, timeout=10)
        result['ip'] = r.text.strip()
        d = requests.get('https://ipinfo.io/%s/json' % result['ip'],
                         headers=ua, proxies=proxies, timeout=10).json()
        result['country'] = d.get('country')
        result['city'] = d.get('city')
    except Exception as e:
        result['errors'].append('出口 IP 查询失败: %s' % repr(e)[:120])
        try:
            r = requests.get('https://www.cloudflare.com/cdn-cgi/trace',
                             headers=ua, proxies=proxies, timeout=10)
            info = dict(line.split('=', 1) for line in r.text.splitlines() if '=' in line)
            result['ip'] = info.get('ip')
            result['country'] = info.get('loc')
        except Exception as e2:
            result['errors'].append('备用 IP 查询也失败: %s' % repr(e2)[:120])

    # 2) 关键站点
    for name, url in (('mgstage', 'https://www.mgstage.com/'),
                      ('prestige', 'https://www.prestige-av.com/'),
                      ('javdb', 'https://javdb.com/'),
                      ('javbus', 'https://www.javbus.com/')):
        row = {'name': name, 'url': url, 'status': None, 'ok': False, 'error': None}
        try:
            r = requests.get(url, headers=ua, proxies=proxies, timeout=12,
                             allow_redirects=False)
            row['status'] = r.status_code
            row['ok'] = r.status_code in (200, 301, 302)
        except Exception as e:
            row['error'] = repr(e)[:110]
        result['sites'].append(row)

    mg = next((s for s in result['sites'] if s['name'] == 'mgstage'), None)
    result['ok'] = bool(result['ip'] and result['country'] == 'JP'
                        and mg and mg['ok'])

    # 给失败补一句人话，面板直接展示
    if not result['ok'] and not result.get('error'):
        if result.get('proxy_reachable') is False:
            result['error'] = '代理端口不可达，Clash 没在运行？'
        elif not result['ip']:
            result['error'] = ('代理在监听但出不去：多半是 Clash 节点/DNS 失效'
                               '（Clash 日志里会有 dns resolve failed）')
        elif result['country'] != 'JP':
            result['error'] = '出口是 %s，需要日本节点' % result['country']
        else:
            result['error'] = 'mgstage 不可达（%s）' % (
                (mg or {}).get('status') or (mg or {}).get('error') or '未知')

    if as_json:
        print(_json.dumps(result, ensure_ascii=False))
        return 0 if result['ok'] else 1

    print('代理: %s' % (result['proxy'] or '(未配置，直连)'))
    print('出口: %s %s %s' % (result['ip'] or '?', result['country'] or '?',
                             result['city'] or ''))
    for s in result['sites']:
        print('  %-9s %s' % (s['name'], s['status'] if s['ok'] else (s['error'] or s['status'])))
    for e in result['errors']:
        print('  错误: %s' % e)
    if result['ok']:
        print('网络检查通过（日本出口，mgstage 可达）')
    else:
        print('网络检查失败：%s' % result.get('error', '未知原因'))
    return 0 if result['ok'] else 1


# ---------------------------------------------------------------- audit

FAIL_PATTERNS = [
    ('地区限制（需要日本 IP）', re.compile(r'不允许从当前IP所在地区访问')),
    ('Cloudflare 拦截', re.compile(r'Just a moment|CloudFlare|Cloudflare|挑战')),
    ('Cookies 过期', re.compile(r'[Cc]ookies?.*(过期|expired|expire)')),
    ('番号/影片匹配失败', re.compile(r'未获取到影片信息|无法提取影片番号|未找到影片')),
    ('网络/代理错误', re.compile(r'Max retries|timed out|SSLError|ProxyError|Connection|WinError')),
    ('文件系统错误', re.compile(r'FileExistsError|PermissionError|No space')),
]


def audit_dir(root, r=None):
    """统计一个输出根目录下影片目录的完整度"""
    own = r is None
    if own:
        r = Report()
    if not os.path.isdir(root):
        r.check('输出目录存在', False, root)
        return r.summary()

    dirs = find_movie_dirs(root)
    r.info('影片目录数: %d' % len(dirs))
    counts = Counter()
    broken = []
    for d in dirs:
        names = os.listdir(d)
        has_video = any(os.path.splitext(n)[1].lower() in VIDEO_EXT for n in names)
        nfo_body = read_text(os.path.join(d, 'movie.nfo')) if 'movie.nfo' in names else ''
        has_nfo = 'movie.nfo' in names and '<movie' in nfo_body
        has_poster = 'poster.jpg' in names
        has_fanart = 'fanart.jpg' in names
        ef = os.path.join(d, 'extrafanart')
        has_pics = os.path.isdir(ef) and bool(os.listdir(ef))
        counts['视频'] += has_video
        counts['nfo'] += has_nfo
        counts['poster'] += has_poster
        counts['fanart'] += has_fanart
        counts['剧照'] += has_pics
        missing = [k for k, v in (('视频', has_video), ('nfo', has_nfo),
                                  ('poster', has_poster), ('fanart', has_fanart)) if not v]
        if missing:
            broken.append((d, missing))

    total = max(len(dirs), 1)
    for key in ('视频', 'nfo', 'poster', 'fanart'):
        r.check('%s 齐全: %d/%d' % (key, counts[key], len(dirs)), counts[key] == len(dirs),
                '%d%%' % (100 * counts[key] // total))
    # 剧照属于加分项，只报告不判失败
    r.info('剧照 覆盖: %d/%d（可选）' % (counts['剧照'], len(dirs)))
    if broken:
        print('  [info] 不完整目录（最多列 10 个）:')
        for d, missing in broken[:10]:
            print('         %s  缺: %s' % (os.path.relpath(d, root), ','.join(missing)))

    return r.summary() if own else 0


def audit(root, r=None):
    own = r is None
    if own:
        r = Report()
    print('== 输出目录审计: %s ==' % root)
    audit_dir(root, r)

    print('\n== 最近一次运行的失败原因（来自 JavSP.log）==')
    body = read_text(LOG, limit=8_000_000)
    if not body:
        r.info('没有找到 JavSP.log')
        return r.summary() if own else 0
    lines = body.splitlines()
    starts = [i for i, x in enumerate(lines) if re.search(r'=+\s*JavSP', x)] or [0]
    recent = starts[-8:]
    print('  [info] 最近 %d 次运行:' % len(recent))
    for idx, s in enumerate(recent):
        end = recent[idx + 1] if idx + 1 < len(recent) else len(lines)
        run = lines[s:end]
        done = sum(1 for x in run if '整理完成，相关文件' in x)
        fails = [x for x in run if '整理失败:' in x]
        print('         %s  完成 %d 部，失败 %d 部' % (run[0][:19], done, len(fails)))

    last_failed = None
    for idx, s in enumerate(recent):
        end = recent[idx + 1] if idx + 1 < len(recent) else len(lines)
        run = lines[s:end]
        fails = [x for x in run if '整理失败:' in x]
        if fails:
            last_failed = (run[0][:19], fails)

    if last_failed:
        print('  [info] 最近一次有失败的运行: %s' % last_failed[0])
        for line in last_failed[1]:
            label = '其他'
            for name, pat in FAIL_PATTERNS:
                if pat.search(line):
                    label = name
                    break
            print('         - %s: %s' % (label, line.split('整理失败:')[-1].strip()[:110]))
    else:
        print('  [info] 最近几次运行都没有失败记录')
    return r.summary() if own else 0


def main():
    ap = argparse.ArgumentParser(description='JavSP 改动验证工具')
    ap.add_argument('cmd', nargs='?', default='quick',
                    choices=['quick', 'e2e', 'audit', 'netcheck'])
    ap.add_argument('root', nargs='?', help='audit 的输出目录')
    ap.add_argument('--code', default='CAWD-764', help='e2e 使用的番号')
    ap.add_argument('--keep', action='store_true', help='e2e 结束后保留临时目录')
    ap.add_argument('--twice', action='store_true', help='e2e 再跑一遍，验证 -2 后缀语义')
    ap.add_argument('--json', action='store_true', help='netcheck 输出 JSON')
    args = ap.parse_args()

    if args.cmd == 'quick':
        return quick()
    if args.cmd == 'e2e':
        return e2e(args.code, args.keep, args.twice)
    if args.cmd == 'netcheck':
        return netcheck(args.json)
    if not args.root:
        print('audit 需要指定输出目录，例如: python verify.py audit "D:\\JAV"')
        return 2
    return audit(args.root)


if __name__ == '__main__':
    sys.exit(main())
