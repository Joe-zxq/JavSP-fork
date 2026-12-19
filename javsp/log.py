"""日志初始化

- 文件 handler：`JavSP.log`（默认 INFO，与控制台同一级别开关；打包后在 exe 同级目录）
  启动时把上一轮的日志归档到 `logs/`，只保留最近 LOG_KEEP_RUNS 轮
- 控制台 handler：通过 `TqdmOut` 写出，与 tqdm 进度条互不干扰
- 只记录 JavSP 自身的日志，排除 requests/urllib3 等依赖库的噪音

环境变量：
  JAVSP_LOG_LEVEL  控制台与文件的日志级别（默认 INFO；设为 DEBUG 看抓取细节）
  JAVSP_LOG_FILE   日志文件路径；设为 off/none/0/false 可关闭文件日志
  JAVSP_SHARD      分片序号；设置后每行日志前加 [#N]，多进程共用一个文件也能归因
  NO_COLOR         设置后控制台不再输出 ANSI 颜色
"""
import getpass
import logging
import os
import re
import sys
import time

from javsp.lib import re_escape
from javsp.print import TqdmOut

__all__ = ['setup_logging', 'log_file_path', 'filemove_log_path', 'MSG',
           'archive_previous_run']

# 日志文案的唯一来源在 javsp/messages.py（零依赖，面板也要用）
from javsp.messages import MSG


def _base_dir() -> str:
    """日志文件的基准目录：打包后是 exe 所在目录，源码运行时是仓库根目录"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def log_file_path() -> str:
    return os.path.join(_base_dir(), 'JavSP.log')


def filemove_log_path() -> str:
    return os.path.join(_base_dir(), 'FileMove.log')


def log_filter(record: logging.LogRecord) -> bool:
    """只接受 JavSP 自身的日志，排除所依赖的库的日志"""
    name = record.name
    return name in ('main', '__main__') or name.startswith(('javsp.', 'web.', 'core.'))


class ColoredFormatter(logging.Formatter):
    """为不同 level 的日志着色"""
    NO_STYLE = '\033[0m'
    COLOR_MAP = {
        logging.DEBUG: '\033[1;30m',     # grey
        logging.WARNING: '\033[1;33m',   # light yellow
        logging.ERROR: '\033[1;31m',     # light red
        logging.CRITICAL: '\033[0;31m',  # red
    }

    def __init__(self, fmt='%(levelname)-8s:%(message)s',
                 datefmt='%Y-%m-%d %H:%M:%S', *args, **kwargs) -> None:
        super().__init__(fmt, datefmt, *args, **kwargs)

    def format(self, record: logging.LogRecord) -> str:
        # 清除异常信息，保持终端输出的整洁（异常堆栈会完整写入 JavSP.log）
        record.exc_info = None
        record.exc_text = None
        raw = super().format(record)
        color = self.COLOR_MAP.get(record.levelno, self.NO_STYLE)
        return color + raw + self.NO_STYLE


class DetailedFormatter(logging.Formatter):
    """如果日志记录包含异常信息，则将传递给异常的参数一起记录下来"""
    def __init__(self, fmt='%(asctime)s %(name)s:%(lineno)d %(levelname)s: %(message)s',
                 datefmt='%Y-%m-%d %H:%M:%S', *args, **kwargs) -> None:
        super().__init__(fmt, datefmt, *args, **kwargs)
        username = getpass.getuser()
        self.anonymize = re.compile(r'([\\/]*)' + re_escape(username) + r'([\\/]*)', flags=re.I)

    def format(self, record: logging.LogRecord) -> str:
        raw = super().format(record)
        # 多进程运行时加上分片标记，共用一个日志文件也能看出是哪一路写的
        shard = os.environ.get('JAVSP_SHARD')
        if shard:
            raw = '[#%s] %s' % (shard, raw)
        return self.anonymize.sub(r'\1javsp\2', raw)

    def formatException(self, ei) -> str:
        s = super().formatException(ei)
        # ei[1] 是异常的实例，从中提取除了异常的 message 外的其他参数
        if len(ei[1].args) > 1:
            args = ei[1].args[1:]
            s += '\nArguments: \n  ' + str(args).strip('(),')
        return s


def _console_formatter() -> logging.Formatter:
    use_color = sys.stdout.isatty() and not os.environ.get('NO_COLOR')
    if use_color:
        return ColoredFormatter(fmt='%(message)s')
    return logging.Formatter(fmt='%(levelname)-8s:%(message)s')


_FILE_LOG_DISABLED = ('off', 'none', '0', 'false', 'no')


LOG_ROTATE_BYTES = 20 * 1024 * 1024
LOG_KEEP_BACKUPS = 3
# 历史日志：每轮一个文件，放在 logs/ 下，只保留最近这么多轮
LOG_HISTORY_DIR = 'logs'
LOG_KEEP_RUNS = 20


def _rotate_if_large(path: str, limit: int = LOG_ROTATE_BYTES,
                     keep: int = LOG_KEEP_BACKUPS) -> None:
    """启动时轮转：超过阈值就把旧日志改名，保留 keep 份

    只在打开文件前做一次，不做运行时轮转——多个分片进程同时启动时
    最多有一个改名成功，其余抛 OSError，忽略即可。
    """
    try:
        if os.path.getsize(path) <= limit:
            return
        folder = os.path.dirname(path) or '.'
        prefix = os.path.basename(path) + '.'
        # 先把超出 keep 份的旧备份删掉（比如 keep=3 时删 .3、.4 ...）
        for name in os.listdir(folder):
            if not name.startswith(prefix):
                continue
            tail = name[len(prefix):]
            if tail.isdigit() and int(tail) >= keep:
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass
        # 再依次后移 .2→.3、.1→.2（从大到小，避免覆盖），最后当前→.1。
        # 只留一份的话，跑两批就把更早的现场冲掉了。
        for i in range(keep - 1, 0, -1):
            newer = '%s.%d' % (path, i)
            if os.path.exists(newer):
                os.replace(newer, '%s.%d' % (path, i + 1))
        os.replace(path, path + '.1')
    except OSError:
        pass


def archive_previous_run(path: str) -> str | None:
    """把上一轮的日志归档到 logs/，返回归档后的路径

    启动时调用：上一轮的 JavSP.log 挪进 logs/JavSP-YYYYmmdd-HHMMSS.log，
    当前这轮从空文件开始写。这样"最近一次运行"始终在 JavSP.log，
    历史按轮次分开、能按时间找回，且不会无限堆积。

    多个分片进程会同时调用：只有第一个改名成功，其余拿到 OSError 后
    直接返回 None（它们的日志追加到新的 JavSP.log 上）。
    """
    try:
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            return None
        folder = os.path.join(_base_dir(), LOG_HISTORY_DIR)
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(os.path.getmtime(path)))
        dst = os.path.join(folder, '%s-%s.log' % (os.path.splitext(os.path.basename(path))[0], stamp))
        # 同一秒内重复启动时避免撞名
        n = 2
        while os.path.exists(dst):
            dst = os.path.join(folder, '%s-%s-%d.log'
                               % (os.path.splitext(os.path.basename(path))[0], stamp, n))
            n += 1
        os.replace(path, dst)
        _prune_history(folder)
        return dst
    except OSError:
        return None


def _prune_history(folder: str, keep: int = LOG_KEEP_RUNS) -> None:
    """只保留最近 keep 轮的归档日志，更早的删掉"""
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith('.log'))
    except OSError:
        return
    for name in names[:-keep]:
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


def setup_logging(force: bool = False) -> None:
    """初始化日志，重复调用只生效一次"""
    if getattr(setup_logging, '_done', False) and not force:
        return
    setup_logging._done = True

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # 控制台：默认 INFO，写 stdout，经 TqdmOut 与 tqdm 协同
    level_name = os.environ.get('JAVSP_LOG_LEVEL', 'INFO').upper()
    console_level = getattr(logging, level_name, logging.INFO)
    if not isinstance(console_level, int):
        console_level = logging.INFO
    console = logging.StreamHandler(stream=TqdmOut)
    console.setLevel(console_level)
    console.addFilter(log_filter)
    console.setFormatter(_console_formatter())
    root.addHandler(console)

    # 文件：默认 INFO（DEBUG 里 22% 是各站点"未找到影片"，平时没有排查价值），
    # 需要细看时用 JAVSP_LOG_LEVEL=DEBUG 打开。
    target = os.environ.get('JAVSP_LOG_FILE', '').strip()
    if target.lower() in _FILE_LOG_DISABLED:
        return
    target = target or log_file_path()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        # 只在写默认日志文件时归档历史；调用方显式指定的路径（如 verify.py 的临时日志）
        # 由调用方自己管，不要往 logs/ 里塞。
        if target == log_file_path():
            archive_previous_run(target)
        _rotate_if_large(target)
        file_handler = logging.FileHandler(filename=target, mode='a', encoding='utf-8')
    except OSError as e:
        logging.getLogger('main').warning(f'日志文件 {target} 不可用，仅输出到控制台: {e}')
        return
    # 文件与控制台同一个级别开关；想看 DEBUG 时设 JAVSP_LOG_LEVEL=DEBUG
    file_handler.setLevel(console_level)
    file_handler.addFilter(log_filter)
    file_handler.setFormatter(DetailedFormatter())
    root.addHandler(file_handler)

    # 文件整理记录单独一个文件，便于事后核对哪些文件被移动/重命名
    filemove_logger = logging.getLogger('filemove')
    try:
        filemove_handler = logging.FileHandler(
            filename=filemove_log_path(), mode='a', encoding='utf-8')
    except OSError:
        return
    filemove_handler.addFilter(lambda r: r.name == 'filemove')
    filemove_handler.setFormatter(logging.Formatter(
        fmt='%(asctime)s\t%(message)s', datefmt='%Y-%m-%d %H:%M:%S'))
    filemove_logger.addHandler(filemove_handler)
