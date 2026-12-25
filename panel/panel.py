#!/usr/bin/env python3
"""JavSP 本地操作面板（只依赖 Python 标准库）

前端在 index.html / style.css / js/*.js 里（拆出来是为了编辑器高亮、
改完刷新浏览器即可生效，无需重启面板）；本文件只负责 HTTP 服务与进程调度。

启动后浏览器打开 http://127.0.0.1:8765 即可：
  - 选扫描目录 / 输出根目录（服务端弹 Windows 目录框）
  - 选并发数（1=串行，3/4/5=多个进程分片跑）
  - 开工前点一下"网络检测"：代理通不通、出口是不是日本、站点能不能上
  - 一键开始整理，实时看日志；一键停止（会结束所有分片进程）

用法: <venv>\\Scripts\\python.exe panel.py [--port 8765]
"""
import argparse
import codecs
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
# 默认仓库根目录 = panel/ 的上一级，克隆到任意路径都能直接用；
# 需要覆盖时设环境变量 JAVSP_REPO
REPO = os.environ.get('JAVSP_REPO') or os.path.dirname(BASE)
VENV_PY = os.path.join(REPO, '.venv', 'Scripts', 'python.exe')
FALLBACK_PY = sys.executable
VERIFY_PY = os.path.join(REPO, 'verify.py')
STATE_FILE = os.path.join(BASE, 'panel-state.json')
LOG_FILE = os.path.join(BASE, 'panel.log')
# “优雅停止”的标记文件：javsp 只在一部影片处理完之后检查它
STOP_FILE = os.path.join(BASE, 'stop.flag')

# 面板上可选的并发数。1 是串行（排查问题用），3~5 是并行分片
WORKER_CHOICES = (1, 3, 4, 5)
DEFAULT_WORKERS = 3


def log(msg):
    """同时写控制台和 panel.log，方便窗口被关掉后排查"""
    line = '[%s] %s' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


state = {
    'procs': [],        # [{'idx': 0, 'proc': Popen, 'lf': LineFeed, 'code': None}]
    'logs': [],
    'chars': 0,
    'exit': None,       # None=运行中/未开始；0=全部成功；1=有进程非 0
    'workers': 1,
    'started_at': None,
    'finished_at': None,
    'cmd': [],
    'net': None,        # 最近一次网络检测结果
    'net_running': False,
    'stopping': False,  # 已请求优雅停止，等当前影片处理完

    # 验证工具（verify.py）单独一个槽位，输出单独一块，不跟整理日志混在一起
    'tool': {'name': None, 'proc': None, 'code': None, 'logs': [], 'chars': 0},

    # metatube-server（可选数据源）：只有面板自己拉起来的才会记在这里，
    # 用来区分"我启动的"和"用户双击 bat 启动的"——后者面板不负责杀
    'metatube': {'proc': None, 'started_at': None},
}
lock = threading.Lock()

DEFAULT_PATTERN = '{actress}/[{num}] {title}'


def load_state():
    try:
        with open(STATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(d):
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


saved = load_state()


def python_exe():
    return VENV_PY if os.path.isfile(VENV_PY) else FALLBACK_PY


def append_log(text):
    global state
    cleaned = text.replace('\r\n', '\n').replace('\r', '\n')
    with lock:
        state['logs'].append(cleaned)
        state['chars'] += len(cleaned)
        if len(state['logs']) > 4000:
            dropped = state['logs'][:1000]
            state['logs'] = state['logs'][1000:]
            state['chars'] -= sum(len(i) for i in dropped)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(cleaned)
    except Exception:
        pass


# ---------------------------------------------------------------- metatube

# 可选数据源。面板可以直接把它拉起来，不用再手动双击
# tools\metatube\start-metatube.bat（那个脚本保留给"不想开面板"的场合）。
METATUBE_DIR = os.path.join(REPO, 'tools', 'metatube')
METATUBE_EXE = os.path.join(METATUBE_DIR, 'metatube-server.exe')
METATUBE_LOG = os.path.join(METATUBE_DIR, 'server.log')
METATUBE_DSN = 'metatube.db'
METATUBE_PROXY = 'http://127.0.0.1:7897'


def _mt_server():
    """面板和爬虫必须读同一个地址，否则改了端口后显示和实际对不上"""
    server = 'http://127.0.0.1:8080'
    if Cfg is not None:
        try:
            server = str(Cfg().crawler.metatube.server).rstrip('/')
        except Exception:
            pass    # 配置读不到时退回默认地址，只是显示不准，不影响整理
    return server


def _mt_host_port(server):
    u = urlparse(server)
    return (u.hostname or '127.0.0.1'), (u.port or 8080)


def _tcp_open(host, port, timeout=0.5):
    """连得上就说明有程序在监听

    比 bind 探测可靠：bind 受 SO_REUSEADDR 等影响，可能"绑得上但其实有人听"。
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _listening_pid(port):
    """从 netstat 取监听该端口的 PID；只为显示，拿不到就返回 None

    用 netstat 而不是 psutil（面板要保持零依赖）；判据是"外部地址为
    0.0.0.0:0 / [::]:0"，这样既排除了已建立连接的行，也不用去看
    会被本地化成中文的状态列。
    """
    try:
        out = subprocess.run(['netstat', '-ano'], capture_output=True,
                             timeout=5, shell=False)
        text = (out.stdout or b'').decode('ascii', 'replace')
    except Exception:
        return None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(':%d' % port) \
                and parts[2] in ('0.0.0.0:0', '[::]:0') and parts[-1].isdigit():
            return int(parts[-1])
    return None


def _mt_alive(server):
    try:
        with urllib.request.urlopen(server + '/v1/providers', timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _mt_log_path():
    """挑一个能写的日志文件

    优先用跟 bat 一致的 tools\\metatube\\server.log；仓库放在只读目录、
    或那个文件被别的实例独占时，依次退回面板目录和 %TEMP%，免得因为
    日志写不了就把整个服务启动搞失败。
    """
    candidates = [
        METATUBE_LOG,
        os.path.join(BASE, 'metatube.log'),
        os.path.join(tempfile.gettempdir(), 'metatube-server.log'),
    ]
    for p in candidates:
        try:
            # 'a' 不截断已有内容，只用来验证"能不能写"
            with open(p, 'a', encoding='utf-8'):
                pass
            return p
        except OSError:
            continue
    return None


def metatube_status():
    """metatube-server 是否在跑、PID 多少、是不是面板拉起来的

    地址必须跟爬虫读同一份配置（config.yml 的 crawler.metatube.server），
    否则用户改了端口之后，面板显示"可用"而爬虫连不上，看起来像抓取坏了。
    """
    server = _mt_server()
    alive = _mt_alive(server) if server else False
    with lock:
        rec = dict(state.get('metatube') or {})
    proc = rec.get('proc')
    mine = proc is not None and proc.poll() is None
    if mine:
        pid = proc.pid
    elif alive:
        pid = _listening_pid(_mt_host_port(server)[1])
    else:
        pid = None
    return {
        'alive': alive,
        'server': server,
        'pid': pid,
        'managed': bool(mine),          # True = 面板启动的，面板可以停
        'exe': os.path.isfile(METATUBE_EXE),
        'dir': METATUBE_DIR,
        'log': _mt_log_path() or METATUBE_LOG,
        'startedAt': rec.get('started_at') if mine else None,
    }


def start_metatube():
    """从面板拉起 metatube-server

    行为对齐 tools\metatube\start-metatube.bat：只监听本机、用同一个
    metatube.db、Clash 在就设代理。区别是没有控制台窗口，输出追加到
    tools\metatube\server.log。
    """
    if not os.path.isfile(METATUBE_EXE):
        return False, '找不到 metatube-server.exe: %s' % METATUBE_EXE

    st = metatube_status()
    server = st['server']
    host, port = _mt_host_port(server)
    if host not in ('127.0.0.1', 'localhost', '::1'):
        return False, 'config.yml 里 crawler.metatube.server 指向 %s，不是本机；' \
                      '面板只负责启动本机实例' % server
    if st['alive']:
        return False, '已经在运行（PID %s），无需重复启动' % (st['pid'] or '?')
    if _tcp_open(host, port):
        return False, '端口 %d 已被别的程序占用（PID %s），不是 metatube-server；' \
                      '先结束它，或改 config.yml 里的端口' % (port, _listening_pid(port) or '?')

    env = dict(os.environ)
    if _tcp_open('127.0.0.1', 7897, 0.3):
        env['HTTP_PROXY'] = METATUBE_PROXY
        env['HTTPS_PROXY'] = METATUBE_PROXY
        log('[metatube] 检测到 Clash，已设置代理 %s' % METATUBE_PROXY)
    else:
        log('[metatube] 未检测到 Clash(127.0.0.1:7897)，不设代理（境外站点可能超时）')

    # 没有控制台窗口，出问题只能看这个文件，所以启动前先写一行分隔，方便定位
    log_path = _mt_log_path()
    if not log_path:
        return False, '找不到可写的日志文件（%s 或 %%TEMP%%）' % METATUBE_LOG
    try:
        logf = open(log_path, 'a', encoding='utf-8', errors='replace')
        logf.write('\n[%s] === 面板启动 metatube-server ===\n'
                   % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        logf.flush()
    except OSError as e:
        return False, '无法写日志 %s: %s' % (log_path, e)

    flags = 0
    if os.name == 'nt':
        # 不弹黑窗口；单独进程组，停止时 taskkill /T 能把整棵树收掉
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | \
            getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    cmd = [METATUBE_EXE, '-bind', host, '-port', str(port), '-dsn', METATUBE_DSN]
    try:
        proc = subprocess.Popen(cmd, cwd=METATUBE_DIR, env=env,
                                stdout=logf, stderr=subprocess.STDOUT,
                                creationflags=flags, close_fds=True)
    except OSError as e:
        logf.close()
        return False, '启动失败: %s' % e
    # 句柄已经继承给子进程，父进程这份要关掉，否则面板一直占着 server.log
    logf.close()
    log('[metatube] 启动: %s' % subprocess.list2cmdline(cmd))

    # 等就绪（首次启动要建表，通常 1-2 秒），顺便确认它不是一启动就崩
    alive = False
    deadline = time.time() + 15
    while time.time() < deadline:
        if proc.poll() is not None:
            return False, 'metatube-server 启动后立即退出（代码 %s），详见 %s' % (
                proc.returncode, log_path)
        if _mt_alive(server):
            alive = True
            break
        time.sleep(0.4)

    with lock:
        state['metatube'] = {'proc': proc, 'started_at': time.time()}
    if alive:
        log('[metatube] 已启动 PID %s（%s）' % (proc.pid, server))
        return True, '已启动（PID %s）' % proc.pid
    return True, '进程已启动（PID %s），但 15 秒内 API 还没响应，看 %s' % (
        proc.pid, log_path)


def stop_metatube():
    """只停面板自己拉起来的实例；bat 或服务启动的不动"""
    with lock:
        rec = dict(state.get('metatube') or {})
    proc = rec.get('proc')
    if proc is None or proc.poll() is not None:
        st = metatube_status()
        if st['alive']:
            return False, '这个实例不是面板启动的（PID %s），面板不会去结束别的窗口拉起的进程' \
                          % (st['pid'] or '?')
        return False, 'metatube-server 没在运行'

    # 面板是父进程，TerminateProcess 最直接；taskkill 在受限账号/安全软件下
    # 可能被拒绝，所以两样都试，并且以"端口真的没人听了"为准来判断成功
    killed = False
    try:
        proc.kill()
        proc.wait(timeout=5)
        killed = True
    except Exception:
        killed = False
    if not killed:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                       capture_output=True, shell=False)
        try:
            proc.wait(timeout=5)
            killed = True
        except Exception:
            killed = False
    if not killed:
        return False, '停止失败（PID %s 还在运行），可能有权限限制，请用任务管理器结束' % proc.pid

    server = _mt_server()
    host, port = _mt_host_port(server)
    for _ in range(10):
        if not _mt_alive(server) and not _tcp_open(host, port, 0.3):
            break
        time.sleep(0.3)
    with lock:
        state['metatube'] = {'proc': None, 'started_at': None}
    log('[metatube] 已停止（PID %s）' % proc.pid)
    return True, '已停止'


REPORT_DIR = os.path.join(BASE, 'reports')
REPORT_KEEP = 20

# 日志文本的唯一来源在 javsp/messages.py——它不 import 任何东西，
# 所以面板仍然保持"只依赖标准库"，不会因为拿几条文案而被 tqdm 之类绑死。
# 用 append 而不是 insert(0)：仓库根目录里有 setup.py / verify.py，
# 放到 sys.path 最前面会让它盖过标准库同名模块（比如将来出现 types.py），
# 而面板本身是排查工具，不该有这种隐患。"javsp" 不是标准库名，放末尾同样能找到。
sys.path.append(REPO)
try:
    from javsp.messages import MSG
except ImportError:
    # 仓库路径不对时给出可读的提示，而不是裸 ModuleNotFoundError
    raise SystemExit('找不到 %s\javsp\messages.py，请检查 JAVSP_REPO 或 panel 目录的位置' % REPO)

# 读 config.yml 需要 pydantic/confz。面板本身要保持零依赖运行，
# 所以这里只做"尽力而为"的导入：拿不到配置时相关功能退回默认值，不影响面板启动。
try:
    from javsp.config import Cfg
except Exception:
    Cfg = None


# 数字字段收窄成 \d+，其余吃满整行。用惰性的 (.+?) 会让行尾字段只捕获到一个字符。
# 没在这里登记的一律按 (.+) 处理——MSG 里加新占位符时不用同步改这张表。
_NUMERIC = {'count', 'mine'}


def _msg_pattern(key, group):
    """把 '{x} 部影片' 这样的模板转成只捕获 x 的正则"""
    parts = re.split(r'(\{\w+\})', MSG[key])
    names = [p[1:-1] for p in parts if p.startswith('{') and p.endswith('}')]
    if group not in names:
        raise ValueError('MSG[%r] 里没有占位符 {%s}，实际有: %s' % (key, group, names))
    out = ''
    for part in parts:
        if not (part.startswith('{') and part.endswith('}')):
            out += re.escape(part)
        elif part == '{%s}' % group:
            out += r'(\d+)' if group in _NUMERIC else r'(.+)'
        else:
            out += '.+?'
    return re.compile(out)


RE_SCAN = _msg_pattern('scan_done', 'count')
RE_SHARD = _msg_pattern('shard_assigned', 'mine')
RE_START = _msg_pattern('movie_start', 'files')
RE_OK = _msg_pattern('movie_ok', 'path')
RE_FAIL = _msg_pattern('movie_fail', 'reason')


class RunRecorder:
    """从 javsp 的日志行里统计本次运行，结束后落一份 JSON 报告

    不需要 javsp 额外输出：「共找到 / 正在整理 / 整理完成 / 整理失败」这几类行
    足以还原每部影片的结果；三个分片的行用 shard 序号区分。
    """

    def __init__(self, meta):
        self.meta = meta
        self.lock = threading.Lock()
        self.total = 0        # 扫描到的总片数
        self.assigned = 0     # 各分片负责数之和（分片模式下更准）
        self.started = 0
        self.ok = 0
        self.failed = 0
        self.current = {}     # shard -> 当前影片
        self.failures = []
        self.finished = False
        self.run_id = None

    def feed(self, shard, line):
        with self.lock:
            m = RE_SCAN.search(line)
            if m:
                self.total = max(self.total, int(m.group(1)))
                return
            m = RE_SHARD.search(line)
            if m:
                self.assigned += int(m.group(1))
                return
            m = RE_START.search(line)
            if m:
                self.started += 1
                self.current[shard] = m.group(1).strip()
                return
            if RE_OK.search(line):
                self.ok += 1
                return
            m = RE_FAIL.search(line)
            if m:
                self.failed += 1
                self.failures.append({
                    'shard': shard + 1,
                    'file': self.current.get(shard, '?'),
                    'reason': m.group(1).strip()[:160],
                })

    def snapshot(self):
        with self.lock:
            return {'total': self.assigned or self.total,
                    'started': self.started, 'ok': self.ok,
                    'failed': self.failed,
                    'processed': self.ok + self.failed}

    def finish(self):
        """写报告，只会写一次；返回 run_id"""
        with self.lock:
            if self.finished:
                return None
            self.finished = True
            total = self.assigned or self.total
            ok, failed = self.ok, self.failed
        now = time.time()
        run_id = 'run-' + datetime.now().strftime('%Y%m%d-%H%M%S')
        data = dict(self.meta)
        data.update({
            'id': run_id,
            'duration_sec': int(now - self.meta.get('started_at', now)),
            'total': total, 'ok': ok, 'failed': failed,
            'failures': list(self.failures),
        })
        # 进程跑完了却一条成功都没统计到：多半是日志措辞变了导致解析失效，
        # 明确标出来，避免面板显示"0 成功"而没人发现
        data['parse_suspect'] = bool(self.started and not ok and not failed)
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            with open(os.path.join(REPORT_DIR, run_id + '.json'), 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            self._prune()
        except OSError as e:
            log('[报告] 写入失败: %s' % e)
            return None
        with self.lock:
            self.run_id = run_id
        return run_id

    @staticmethod
    def _prune():
        try:
            names = sorted(n for n in os.listdir(REPORT_DIR) if n.endswith('.json'))
        except OSError:
            return
        for name in names[:-REPORT_KEEP]:
            try:
                os.remove(os.path.join(REPORT_DIR, name))
            except OSError:
                pass


class LineFeed:
    """按终端语义把一路子进程输出切成行，可选加前缀

    tqdm 的进度条会以 `... 35%|##  | 100k/169k\\r` 的形式高频刷新，
    如果直接把 \\r 当换行，面板会被几百行半截进度条冲满。
    Windows 下的普通输出是 CRLF，必须先把 "\\r\\n" 归一成 "\\n"，
    剩下的孤立 \\r 才是"回到行首"。

    每个子进程一个实例：多进程并行时各自维持自己的半行状态，互不串行。
    """

    def __init__(self, prefix='', sink=None, on_line=None):
        self.prefix = prefix
        # 输出写到哪里：整理日志用 append_log，工具用 append_tool_log
        self.sink = sink or append_log
        # 每行的原样回调（不含前缀），用于统计进度/报告
        self.on_line = on_line
        self.pending = ''
        # 上一块末尾的孤立 \r，可能和下一块开头的 \n 组成 CRLF
        self.carry = ''

    def feed(self, text):
        text = self.carry + text
        self.carry = ''
        # 末尾的 \r 先扣住，等下一块看它是不是 CRLF 的前半个
        if text.endswith('\r'):
            self.carry = '\r'
            text = text[:-1]
        text = text.replace('\r\n', '\n')

        i, n = 0, len(text)
        while i < n:
            j = i
            while j < n and text[j] not in '\r\n':
                j += 1
            self.pending += text[i:j]
            if len(self.pending) > 65536:
                self.pending = self.pending[-65536:]
            if j >= n:
                break
            if text[j] == '\r':
                self.pending = ''  # 进度条回到行首：丢弃本行已累积的内容
            else:
                self._emit(self.pending)
                self.pending = ''
            i = j + 1

    def _emit(self, line):
        self.sink(self.prefix + line + '\n')
        if self.on_line:
            try:
                self.on_line(line)
            except Exception:
                pass

    def done(self):
        self.carry = ''
        if self.pending:
            self._emit(self.pending)
            self.pending = ''


_default_feed = LineFeed()


def feed(text):
    """单路场景的便捷入口（verify.py 的单测也走这里）"""
    _default_feed.feed(text)


def feed_done():
    _default_feed.done()


def reader(proc, lf, entry):
    """读一个子进程的输出，结束后记账并判断是否全部结束"""
    decoder = codecs.getincrementaldecoder('utf-8')('replace')
    while True:
        chunk = proc.stdout.read(4096)
        if not chunk:
            break
        lf.feed(decoder.decode(chunk))
    lf.feed(decoder.decode(b'', True))
    lf.done()
    code = proc.wait()
    all_done = False
    with lock:
        entry['code'] = code
        codes = [p['code'] for p in state['procs']]
        if codes and all(c is not None for c in codes):
            state['exit'] = 0 if all(c == 0 for c in codes) else 1
            # 冻结耗时：否则跑完之后"已用时间"还会一直涨
            state['finished_at'] = time.time()
            all_done = True
    append_log('\n[#%d] 进程结束，退出码 %s\n' % (entry['idx'] + 1, code))
    log('[JavSP #%d] 退出码 %s' % (entry['idx'] + 1, code))
    if all_done:
        rec = state.get('run')
        run_id = rec.finish() if rec else None
        if run_id:
            append_log('\n[本次运行报告] panel/reports/%s.json\n' % run_id)
            log('[报告] 已保存 %s' % run_id)


# ---------------------------------------------------------------- 库健康

# 每个检查项：脚本、匹配规则、说明
HEALTH_CHECKS = (
    ('backfill', '补刮削统计', 'tools/backfill_nfo.py', None),
    ('censor', '打码标记', 'tools/fix_censor.py', r'需要修正的 nfo:\s*(\d+)'),
    ('genre', 'genre 格式', 'tools/split_genre.py', r'需要拆分的 nfo:\s*(\d+)'),
    ('stale', '空壳目录', 'tools/cleanup_stale_dirs.py', r'空壳目录[^:]*:\s*(\d+)'),
    ('foreign', '外来元数据', 'tools/cleanup_foreign_metadata.py', r'污染的 nfo:\s*(\d+)'),
)


def _run_tool(script, root, timeout=180):
    """跑一个 tools 脚本，返回 stdout"""
    cmd = [python_exe(), os.path.join(REPO, script), root]
    try:
        r = subprocess.run(cmd, cwd=REPO, capture_output=True, timeout=timeout,
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        return (r.stdout or b'').decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        return ''
    except Exception:
        return ''


def _parse_backfill(out):
    """解析 backfill_nfo.py 的输出

    注意：脚本跑在 Windows 上，输出行尾可能带 \\r，匹配前先清掉，
    否则用 $ 锚定的正则全部失配（表现为字段统计永远是空的）。
    """
    data = {'movies': 0, 'complete': 0, 'todo': 0, 'fields': {}}
    for line in out.replace('\r\n', '\n').replace('\r', '\n').splitlines():
        m = re.search(r'影片目录总数:\s*(\d+)', line)
        if m:
            data['movies'] = int(m.group(1))
            continue
        m = re.search(r'信息完整，无需处理:\s*(\d+)', line)
        if m:
            data['complete'] = int(m.group(1))
            continue
        m = re.search(r'需要补刮:\s*(\d+)', line)
        if m:
            data['todo'] = int(m.group(1))
            continue
        m = re.search(r'^\s*(评分|简介|演员|时长|厂牌)\s+(\d+)\s*个', line)
        if m:
            data['fields'][m.group(1)] = int(m.group(2))
    return data


def health_scan(root):
    """扫描库健康状态

    不重新实现统计逻辑：直接调用 tools 下的脚本，解析它们的输出，
    保证面板和命令行看到的数字完全一致。
    """
    started = time.time()
    if not root or not os.path.isdir(root):
        return {'error': '库目录不存在: %s' % root}

    result = {'root': root, 'checks': {}, 'duration_ms': 0}

    # 1. 补刮削：顺带拿到影片总数和各项缺口
    out = _run_tool('tools/backfill_nfo.py', root)
    bf = _parse_backfill(out)
    result['checks']['backfill'] = {
        'ok': bf['todo'] == 0,
        'count': bf['todo'],
        'movies': bf['movies'],
        'complete': bf['complete'],
        'fields': bf['fields'],
    }

    # 2. 其余四项：解析"需要处理的 nfo 数"
    for key, label, script, pattern in HEALTH_CHECKS[1:]:
        out = _run_tool(script, root)
        count = 0
        if pattern:
            m = re.search(pattern, out.replace('\r\n', '\n').replace('\r', '\n'))
            if m:
                count = int(m.group(1))
        result['checks'][key] = {'ok': count == 0, 'count': count}

    result['duration_ms'] = int((time.time() - started) * 1000)
    result['score'], result['score_hint'] = _health_score(result['checks'])
    return result


def _health_score(checks):
    """健康度：0-100

    结构问题（空壳/缺 nfo）最严重 → 权重 30
    元数据缺口（评分/简介/演员/时长）常见且可补 → 权重 50
    数据错误（censor/genre/外来元数据）影响准确性 → 权重 20
    """
    bf = checks.get('backfill', {})
    movies = bf.get('movies') or 0
    if movies <= 0:
        return 0, '无法统计影片数量'

    # 元数据缺口：各项缺失数相对影片总数的平均占比
    fields = bf.get('fields') or {}
    gaps = [fields.get(k, 0) for k in ('评分', '简介', '演员', '时长')]
    meta_ratio = (sum(gaps) / len(gaps) / movies) if movies else 0

    # 结构问题：只用空壳目录（缺 nfo 也算）
    struct_cnt = checks.get('stale', {}).get('count', 0)
    struct_ratio = struct_cnt / movies

    # 数据错误
    err_cnt = sum(checks.get(k, {}).get('count', 0)
                  for k in ('censor', 'genre', 'foreign'))
    err_ratio = err_cnt / movies

    score = 100 - struct_ratio * 30 - meta_ratio * 50 - err_ratio * 20
    score = max(0, min(100, round(score)))

    # 给出主要扣分原因
    reasons = []
    if meta_ratio > 0.05:
        worst = max((('评分', fields.get('评分', 0)), ('简介', fields.get('简介', 0)),
                     ('演员', fields.get('演员', 0)), ('时长', fields.get('时长', 0))),
                    key=lambda x: x[1])
        reasons.append('元数据缺口（缺%s %d 部）' % worst)
    if struct_ratio > 0:
        reasons.append('结构问题 %d 个' % struct_cnt)
    if err_ratio > 0:
        reasons.append('数据错误 %d 个' % err_cnt)
    hint = '、'.join(reasons) if reasons else '各项正常'
    return score, hint


def list_reports(limit=10):
    """最近几次运行的摘要（含失败清单），新的在前"""
    out = []
    try:
        names = sorted((n for n in os.listdir(REPORT_DIR) if n.endswith('.json')),
                       reverse=True)[:limit]
    except OSError:
        return out
    for name in names:
        try:
            with open(os.path.join(REPORT_DIR, name), encoding='utf-8') as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            continue
    return out


def build_cmd(scan, output, pattern, workers, index):
    cmd = [
        python_exe(), '-m', 'javsp',
        '--oscanner.input_directory', scan,
        '--osummarizer.path.output_root', output,
        '--osummarizer.path.output_folder_pattern', pattern,
        '--oother.check_update', 'false',
        '--oother.interactive', 'false',
    ]
    if workers > 1:
        cmd += ['--oscanner.shard_index', str(index),
                '--oscanner.shard_count', str(workers)]
    return cmd


def start_job(scan, output, pattern, workers=1):
    try:
        workers = int(workers)
    except (TypeError, ValueError):
        workers = 1
    if workers not in WORKER_CHOICES:
        workers = DEFAULT_WORKERS if workers > 1 else 1

    rec = RunRecorder({'scan': scan, 'output': output, 'workers': workers,
                       'started_at': time.time()})
    with lock:
        if any(p['proc'].poll() is None for p in state['procs']):
            return False, '已有任务在运行'
        state['run'] = rec
        state['logs'] = []
        state['chars'] = 0
        state['exit'] = None
        state['procs'] = []
        state['workers'] = workers
        state['started_at'] = time.time()
        state['finished_at'] = None
        state['stopping'] = False
        _default_feed.pending = ''
        _default_feed.carry = ''
    try:
        if os.path.exists(STOP_FILE):
            os.remove(STOP_FILE)
    except OSError:
        pass

    if not os.path.isdir(scan):
        return False, '扫描目录不存在: %s' % scan
    try:
        os.makedirs(output, exist_ok=True)
    except OSError as e:
        return False, '输出目录不可用: %s (%s)' % (output, e)

    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1',
               JAVSP_STOP_FILE=STOP_FILE)
    created = []
    try:
        for i in range(workers):
            cmd = build_cmd(scan, output, pattern, workers, i)
            # 三个分片共写 JavSP.log，但每行带上 [#N] 分片标记（见 javsp/log.py），
            # 这样既能归因到分片，又不用改日志路径——面板的"完整日志"链接
            # 和 verify.py 的审计都还指向同一个文件。
            shard_env = dict(env, JAVSP_SHARD=str(i + 1)) if workers > 1 else env
            proc = subprocess.Popen(
                cmd, cwd=REPO, env=shard_env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0,
            )
            prefix = '[#%d] ' % (i + 1) if workers > 1 else ''
            entry = {'idx': i, 'proc': proc, 'code': None,
                     'lf': LineFeed(prefix, on_line=lambda line, idx=i: rec.feed(idx, line))}
            created.append(entry)
            log('[JavSP #%d] 启动: %s' % (i + 1, subprocess.list2cmdline(cmd)))
            if workers > 1 and i < workers - 1:
                time.sleep(1.5)  # 错峰启动，避免同一秒打爆站点
    except OSError as e:
        for entry in created:
            try:
                entry['proc'].kill()
            except Exception:
                pass
        return False, '启动失败: %s' % e

    with lock:
        state['procs'] = created
        state['cmd'] = build_cmd(scan, output, pattern, workers, 0)
    save_state({'scan': scan, 'output': output, 'pattern': pattern, 'workers': workers})
    if workers > 1:
        append_log('并发 %d 个进程，按片名哈希分片，互不重叠\n' % workers)
    for entry in created:
        threading.Thread(target=reader, args=(entry['proc'], entry['lf'], entry),
                         daemon=True).start()
    return True, '已启动'


def stop_job():
    """优雅停止：写一个标记文件，让 javsp 处理完当前影片后自己退出"""
    with lock:
        alive = [p for p in state['procs'] if p['proc'].poll() is None]
    if not alive:
        return False, '当前没有运行中的任务'
    try:
        with open(STOP_FILE, 'w', encoding='utf-8') as f:
            f.write(str(time.time()))
    except OSError as e:
        return False, '写入停止标记失败: %s' % e
    with lock:
        state['stopping'] = True
    append_log('\n[已请求停止] 正在处理的那部影片会先做完，然后退出；剩余的影片下次开始会继续\n')
    log('[JavSP] 已请求优雅停止（%d 个进程）' % len(alive))
    return True, '已请求停止：当前影片处理完后退出'


def force_stop():
    """强制结束：直接杀进程，正在复制/写入的文件可能残缺"""
    with lock:
        alive = [p for p in state['procs'] if p['proc'].poll() is None]
    if not alive:
        return False, '当前没有运行中的任务'
    for entry in alive:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(entry['proc'].pid)],
                       capture_output=True, shell=False)
    with lock:
        state['stopping'] = False
    try:
        if os.path.exists(STOP_FILE):
            os.remove(STOP_FILE)
    except OSError:
        pass
    append_log('\n[已强制结束] 正在复制的文件可能是残缺的，重跑前建议先检查\n')
    log('[JavSP] 强制结束（%d 个进程）' % len(alive))
    return True, '已强制结束（%d 个进程）' % len(alive)


# ---------------------------------------------------------------- 验证工具

TOOL_TITLES = {
    'quick': '快速自检',
    'e2e': '端到端测试',
    'audit': '审计输出目录',
    'netcheck': '网络检测',
}


def append_tool_log(text):
    tool = state['tool']
    with lock:
        tool['logs'].append(text)
        tool['chars'] += len(text)
        if len(tool['logs']) > 4000:
            tool['logs'] = tool['logs'][1000:]
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(text)
    except Exception:
        pass


def tool_reader(proc, lf):
    decoder = codecs.getincrementaldecoder('utf-8')('replace')
    while True:
        chunk = proc.stdout.read(4096)
        if not chunk:
            break
        lf.feed(decoder.decode(chunk))
    lf.feed(decoder.decode(b'', True))
    lf.done()
    code = proc.wait()
    with lock:
        state['tool']['code'] = code
    append_tool_log('\n[工具结束，退出码 %s]\n' % code)
    log('[工具] %s 退出码 %s' % (state['tool']['name'], code))


def start_tool(name, root=''):
    """跑 verify.py 的某个子命令，结果显示在面板"工具"区域"""
    if name not in TOOL_TITLES:
        return False, '未知工具: %s' % name
    if not os.path.isfile(VERIFY_PY):
        return False, '找不到 verify.py: %s' % VERIFY_PY

    with lock:
        if any(p['proc'].poll() is None for p in state['procs']):
            return False, '整理任务正在运行，等它结束再跑'
        tool = state['tool']
        if tool['proc'] is not None and tool['proc'].poll() is None:
            return False, '已有工具在运行'
        if name == 'audit' and not (root or '').strip():
            return False, '审计需要填好"输出根目录"'
        tool['name'] = name
        tool['logs'] = []
        tool['chars'] = 0
        tool['code'] = None

    args = []
    if name == 'e2e':
        args = ['e2e']
    elif name == 'audit':
        args = ['audit', root.strip()]
    elif name == 'netcheck':
        args = ['netcheck']
    cmd = [python_exe(), VERIFY_PY] + args
    try:
        proc = subprocess.Popen(cmd, cwd=REPO,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8',
                                         PYTHONUNBUFFERED='1'),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except OSError as e:
        return False, '启动失败: %s' % e

    with lock:
        state['tool']['proc'] = proc
    log('[工具] 启动 %s: %s' % (TOOL_TITLES.get(name, name), subprocess.list2cmdline(cmd)))
    append_tool_log('=== %s ===\n' % TOOL_TITLES.get(name, name))
    threading.Thread(target=tool_reader, args=(proc, LineFeed(sink=append_tool_log)),
                     daemon=True).start()
    return True, '已启动'


# 补刮削进度：只有它需要显示"第几个/共几个"，其它工具用不到
backfill_state = {'done': 0, 'total': 0, 'ok': 0, 'skip': 0, 'fail': 0, 'running': False}


def start_backfill(root='', limit=0):
    """启动补刮削长任务

    与其它工具共用 state['tool'] 槽位（同一时间只能跑一个），
    额外维护 backfill_state 供前端显示进度条。
    """
    root = (root or '').strip()
    if not root:
        return False, '请先填库目录'
    if not os.path.isdir(root):
        return False, '库目录不存在: %s' % root

    script = os.path.join(REPO, 'tools', 'backfill_nfo.py')
    if not os.path.isfile(script):
        return False, '找不到 backfill_nfo.py'

    with lock:
        if any(p['proc'].poll() is None for p in state['procs']):
            return False, '整理任务正在运行，等它结束再补'
        tool = state['tool']
        if tool['proc'] is not None and tool['proc'].poll() is None:
            return False, '已有工具在运行'
        tool['name'] = 'backfill'
        tool['logs'] = []
        tool['chars'] = 0
        tool['code'] = None
        backfill_state.update(done=0, total=0, ok=0, skip=0, fail=0, running=True)

    cmd = [python_exe(), '-u', script, root, '--apply']
    if limit:
        cmd += ['--limit', str(limit)]
    try:
        proc = subprocess.Popen(cmd, cwd=REPO,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8',
                                         PYTHONUNBUFFERED='1'),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except OSError as e:
        return False, '启动失败: %s' % e

    with lock:
        state['tool']['proc'] = proc
    log('[补刮削] 启动: %s (limit=%s)' % (root, limit or 'all'))
    append_tool_log('=== 补刮削 ===\n')
    # 与库修复一样标明写入模式：脚本默认只统计，面板走的是 --apply
    append_tool_log('模式: 写入（只补空字段，每个 nfo 改前自动备份为 .bak）\n\n')
    threading.Thread(target=backfill_reader, args=(proc, LineFeed(sink=append_tool_log)),
                     daemon=True).start()
    return True, '已启动'


_BF_PROGRESS = re.compile(r'\[(\d+)/(\d+)\]\s+\S+\s+(✅|❌|─)')
_BF_RESULT = re.compile(r'^\s*(补齐|没补到|失败):\s*(\d+)', re.M)


def backfill_reader(proc, lf):
    """读补刮削输出：既写日志，又解析进度"""
    decoder = codecs.getincrementaldecoder('utf-8')('replace')

    def on_line(line):
        # 进度行、以及脚本自己 print 的关键行才进面板日志
        keep = bool(_BF_PROGRESS.search(line)) or bool(
            re.match(r'^\s*(开始补刮|=== 结果|补齐:|没补到:|失败:|耗时:|失败清单|'
                     r'  影片目录|  需要补刮|  \S+\s+\d+ 个)', line))
        if keep:
            append_tool_log(line + '\n')
        m = _BF_PROGRESS.search(line)
        if m:
            with lock:
                backfill_state['done'] = int(m.group(1))
                backfill_state['total'] = int(m.group(2))
                mark = m.group(3)
                if mark == '✅':
                    backfill_state['ok'] += 1
                elif mark == '❌':
                    backfill_state['fail'] += 1
                else:
                    backfill_state['skip'] += 1

    lf.on_line = on_line
    # 补刮削会并发打十几个源，死站（javdb 451 / javbus 验证页）会打大量
    # traceback 到 stdout。这些属于"该源没抓到"，不是补刮本身出错，
    # 面板日志里过滤掉，只保留进度行和真正的失败原因。
    lf.sink = lambda text: None
    while True:
        chunk = proc.stdout.read(4096)
        if not chunk:
            break
        lf.feed(decoder.decode(chunk))
    lf.feed(decoder.decode(b'', True))
    lf.done()
    code = proc.wait()
    with lock:
        state['tool']['code'] = code
        backfill_state['running'] = False
    append_tool_log('\n[补刮削结束，退出码 %s]\n' % code)
    log('[补刮削] 退出码 %s（补齐 %d / 跳过 %d / 失败 %d）' % (
        code, backfill_state['ok'], backfill_state['skip'], backfill_state['fail']))


def stop_tool():
    tool = state['tool']
    if tool['proc'] is None or tool['proc'].poll() is not None:
        return False, '当前没有运行中的工具'
    subprocess.run(['taskkill', '/F', '/T', '/PID', str(tool['proc'].pid)],
                   capture_output=True, shell=False)
    return True, '已停止'


# ---------------------------------------------------------------- 库修复

# 可执行的修复项：key -> (显示名, 脚本, 是否支持 --apply)
# 清空壳目录会删文件，其余只改 nfo，都靠脚本自身的 --apply 保护
FIX_ACTIONS = {
    'stale': ('空壳目录', 'tools/cleanup_stale_dirs.py'),
    'foreign': ('外来元数据', 'tools/cleanup_foreign_metadata.py'),
    'genre': ('genre 格式', 'tools/split_genre.py'),
    'censor': ('打码标记', 'tools/fix_censor.py'),
}

# 执行顺序：后面的依赖前面的结果（censor 改的是 tag 值，必须在 tags 清理之后）
FIX_ORDER = ['stale', 'foreign', 'genre', 'censor']


def start_fix(targets, root=''):
    """执行库修复（真正写文件）

    targets: FIX_ACTIONS 的 key 列表，按 FIX_ORDER 排序后依次执行。
    与 verify 工具共用一个槽位（state['tool']），前端也共用日志区。
    """
    root = (root or '').strip()
    if not root:
        return False, '请先填库目录'
    if not os.path.isdir(root):
        return False, '库目录不存在: %s' % root

    ordered = [t for t in FIX_ORDER if t in (targets or [])]
    if not ordered:
        return False, '没有选中任何修复项'

    with lock:
        if any(p['proc'].poll() is None for p in state['procs']):
            return False, '整理任务正在运行，等它结束再修'
        tool = state['tool']
        if tool['proc'] is not None and tool['proc'].poll() is None:
            return False, '已有工具在运行'
        tool['name'] = 'fix'
        tool['logs'] = []
        tool['chars'] = 0
        tool['code'] = None

    # 调用常驻的 fix_runner.py（按顺序跑各脚本），不再生成临时文件
    script = os.path.join(BASE, 'fix_runner.py')
    if not os.path.isfile(script):
        return False, '找不到 fix_runner.py: %s' % script

    cmd = [python_exe(), script, root] + ordered
    try:
        proc = subprocess.Popen(cmd, cwd=REPO,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8',
                                         PYTHONUNBUFFERED='1'),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except OSError as e:
        return False, '启动失败: %s' % e

    with lock:
        state['tool']['proc'] = proc
    names = [FIX_ACTIONS[t][0] for t in ordered]
    log('[修复] 启动: %s' % ', '.join(names))
    # 明确打出本次是写入模式：tools 下的脚本默认只预览，面板走的是 --apply，
    # 日志里标出来，事后翻日志时能区分"看过"和"改过"
    append_tool_log('=== 库修复: %s ===\n' % ', '.join(names))
    append_tool_log('模式: 写入（每个 nfo 改前自动备份为 .bak）\n\n')
    threading.Thread(target=tool_reader, args=(proc, LineFeed(sink=append_tool_log)),
                     daemon=True).start()
    return True, '已启动'





def netcheck_worker():
    result = {'ok': False, 'error': '未执行', 'sites': []}
    try:
        if not os.path.isfile(VERIFY_PY):
            result['error'] = '找不到 verify.py: %s' % VERIFY_PY
        else:
            p = subprocess.run([python_exe(), VERIFY_PY, 'netcheck', '--json'],
                               cwd=REPO, capture_output=True, timeout=180,
                               env=dict(os.environ, PYTHONIOENCODING='utf-8'))
            text = (p.stdout or b'').decode('utf-8', 'replace').strip()
            lines = [x for x in text.splitlines() if x.strip().startswith('{')]
            if lines:
                result = json.loads(lines[-1])
            else:
                result['error'] = '检测无输出: %s' % (text[-200:] or p.returncode)
    except Exception as e:
        result = {'ok': False, 'error': repr(e)[:200], 'sites': []}
    with lock:
        state['net'] = result
        state['net_running'] = False
    log('[网络检测] ok=%s ip=%s country=%s' % (
        result.get('ok'), result.get('ip'), result.get('country')))


def start_netcheck():
    with lock:
        if state['net_running']:
            return False, '正在检测中'
        state['net_running'] = True
        state['net'] = None
    threading.Thread(target=netcheck_worker, daemon=True).start()
    return True, '开始检测'


def browse_folder(initial=''):
    """在独立子进程里弹 Windows 目录选择框，避免阻塞 HTTP 线程"""
    code = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
        "p = filedialog.askdirectory(initialdir=sys.argv[1] if len(sys.argv) > 1 else '')\n"
        "r.destroy(); print(p)\n"
    )
    try:
        out = subprocess.run([python_exe(), '-c', code, initial],
                             capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=300)
        return (out.stdout or '').strip()
    except Exception:
        return ''


PAGE_DIR = BASE


def load_static(name: str) -> bytes:
    """读取 index.html / style.css / js/*.js

    前端拆成独立文件是为了让编辑器能正常高亮、改完刷新浏览器即可生效，
    不再需要重启面板；面板本身仍然零依赖、整个目录拷走就能跑。
    name 由调用方（Handler.STATIC / Handler.JS_PATH）给出，不会是外部输入。
    """
    with open(os.path.join(PAGE_DIR, name), 'rb') as f:
        return f.read()




class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # 前端静态文件：路径 → (文件名, Content-Type)
    STATIC = {
        '/index.html': ('index.html', 'text/html; charset=utf-8'),
        '/style.css': ('style.css', 'text/css; charset=utf-8'),
    }

    # ES Module 脚本放在 js/ 下。只放行「js/ + 纯文件名.js」这一种形状：
    # 如果直接拿请求路径去拼文件，/js/../panel-state.json 之类会把面板自己的
    # 状态和日志文件读出去，所以这里用正则把形状钉死（不含 / 和 .）。
    JS_PATH = re.compile(r'^/js/([A-Za-z0-9_-]+\.js)$')

    def _serve_static(self, name, ctype):
        try:
            body = load_static(name)
        except OSError as e:
            msg = ('缺少前端文件 %s: %s' % (name, e)).encode('utf-8')
            self.send_response(500)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        # 改完前端刷新即可看到效果，不要让浏览器拿缓存
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/' or u.path in self.STATIC:
            name, ctype = self.STATIC.get(u.path, self.STATIC['/index.html'])
            self._serve_static(name, ctype)
            return
        m = self.JS_PATH.match(u.path)
        if m:
            self._serve_static('js/' + m.group(1),
                               'application/javascript; charset=utf-8')
            return
        if u.path == '/api/status':
            offset = 0
            try:
                offset = int(u.query.split('offset=')[1].split('&')[0])
            except Exception:
                pass
            with lock:
                text = ''.join(state['logs'])
                total = len(text)
                offset = max(0, min(offset, total))
                piece = text[offset:]
                procs = list(state['procs'])
                tool = state['tool']
                rec = state.get('run')
                progress = rec.snapshot() if rec else None
                if state.get('started_at'):
                    end = state.get('finished_at') or time.time()
                    elapsed = int(end - state['started_at'])
                else:
                    elapsed = 0
                eta = None
                if progress and progress['processed'] > 0 and progress['total'] > progress['processed']:
                    eta = int(elapsed / progress['processed']
                              * (progress['total'] - progress['processed']))
                data = {
                    'log': piece,
                    'total': total,
                    'running': any(p['proc'].poll() is None for p in procs),
                    'exit': state['exit'],
                    'exits': [p['code'] for p in procs],
                    'workers': state['workers'],
                    'cmd': state['cmd'],
                    'net': state['net'],
                    'netRunning': state['net_running'],
                    'stopping': state['stopping'],
                    'progress': progress,
                    'elapsed': elapsed,
                    'eta': eta,
                    'runId': getattr(rec, 'run_id', None) if rec else None,
                    'toolRunning': tool['proc'] is not None and tool['proc'].poll() is None,
                    'toolName': tool['name'],
                    'toolCode': tool['code'],
                }
            self._json(data)
            return
        if u.path == '/api/reports':
            self._json({'reports': list_reports()})
            return
        if u.path == '/api/tool/status':
            offset = 0
            try:
                offset = int(u.query.split('offset=')[1].split('&')[0])
            except Exception:
                pass
            with lock:
                tool = state['tool']
                text = ''.join(tool['logs'])
                total = len(text)
                offset = max(0, min(offset, total))
                data = {
                    'log': text[offset:],
                    'total': total,
                    'running': tool['proc'] is not None and tool['proc'].poll() is None,
                    'code': tool['code'],
                    'name': tool['name'],
                    'progress': dict(backfill_state),
                }
            self._json(data)
            return
        if u.path == '/api/health':
            qs = parse_qs(u.query)
            root = (qs.get('root') or [''])[0]
            self._json(health_scan(root))
            return
        if u.path == '/api/metatube':
            self._json(metatube_status())
            return
        if u.path == '/api/net':
            with lock:
                data = {'running': state['net_running'], 'net': state['net']}
            self._json(data)
            return
        if u.path == '/api/config':
            self._json({
                'scan': saved.get('scan', ''),
                'output': saved.get('output', ''),
                'pattern': saved.get('pattern', DEFAULT_PATTERN),
                'workers': saved.get('workers', DEFAULT_WORKERS),
                'python': python_exe(),
                'repo': REPO,
                'log_file': os.path.join(REPO, 'JavSP.log'),
                'verify_py': os.path.isfile(VERIFY_PY),
            })
            return
        self.send_error(404)

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get('Content-Length') or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode('utf-8')) if length else {}
        except Exception:
            payload = {}

        if u.path == '/api/start':
            ok, msg = start_job(
                payload.get('scan', '').strip(),
                payload.get('output', '').strip(),
                payload.get('pattern', '').strip() or DEFAULT_PATTERN,
                payload.get('workers', 1),
            )
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/stop':
            ok, msg = stop_job()
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/force-stop':
            ok, msg = force_stop()
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/netcheck':
            ok, msg = start_netcheck()
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/tool/start':
            ok, msg = start_tool(payload.get('name', ''),
                                 payload.get('root', ''))
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/fix':
            ok, msg = start_fix(payload.get('targets', []),
                                payload.get('root', ''))
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/backfill':
            ok, msg = start_backfill(payload.get('root', ''),
                                     int(payload.get('limit') or 0))
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/tool/stop':
            ok, msg = stop_tool()
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/browse':
            p = browse_folder(payload.get('initial', ''))
            return self._json({'path': p})
        if u.path == '/api/metatube/start':
            ok, msg = start_metatube()
            return self._json({'ok': ok, 'msg': msg})
        if u.path == '/api/metatube/stop':
            ok, msg = stop_metatube()
            return self._json({'ok': ok, 'msg': msg})
        self.send_error(404)


def is_port_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def is_javsp_panel(port):
    """判断某个端口上跑的是不是本面板"""
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/api/config' % port, timeout=1.5) as r:
            return 'repo' in json.loads(r.read().decode('utf-8'))
    except Exception:
        return False


def rotate_log(path, limit, keep=3):
    """启动时轮转：超过阈值就把旧日志改名，保留 keep 份

    与 javsp/log.py 的 _rotate_if_large 同一套规则（这里不 import 它，
    面板要保持零依赖），改动时两边一起看。
    """
    try:
        if os.path.getsize(path) <= limit:
            return
        folder = os.path.dirname(path) or '.'
        prefix = os.path.basename(path) + '.'
        for name in os.listdir(folder):
            if not name.startswith(prefix):
                continue
            tail = name[len(prefix):]
            if tail.isdigit() and int(tail) >= keep:
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass
        for i in range(keep - 1, 0, -1):
            newer = '%s.%d' % (path, i)
            if os.path.exists(newer):
                os.replace(newer, '%s.%d' % (path, i + 1))
        os.replace(path, path + '.1')
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true')
    args = ap.parse_args()

    rotate_log(LOG_FILE, 10 * 1024 * 1024)
    log('=== 面板启动 ===')
    log('repo: %s' % REPO)
    log('python: %s' % python_exe())
    if not os.path.isfile(VENV_PY):
        log('警告: 找不到 venv python，退回当前解释器: %s' % FALLBACK_PY)
    if not os.path.isfile(VERIFY_PY):
        log('警告: 找不到 %s，网络检测不可用' % VERIFY_PY)

    port = args.port
    if not is_port_free(port):
        if is_javsp_panel(port):
            url = 'http://127.0.0.1:%d' % port
            log('端口 %d 上已有面板在运行，直接打开浏览器: %s' % (port, url))
            if not args.no_browser:
                webbrowser.open(url)
            return
        free = next((p for p in range(port + 1, port + 20) if is_port_free(p)), None)
        if free is None:
            log('错误: 端口 %d 及附近端口都被占用，无法启动' % port)
            raise SystemExit(2)
        log('端口 %d 被其它程序占用，改用 %d' % (port, free))
        port = free

    try:
        srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError as e:
        log('错误: 无法监听 127.0.0.1:%d -> %s' % (port, e))
        raise

    url = 'http://127.0.0.1:%d' % port
    log('JavSP 面板已启动: %s' % url)
    log('关闭此窗口即停止面板（会强制结束正在跑的任务，文件可能残缺）。')
    log('日志文件: %s' % LOG_FILE)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log('收到 Ctrl+C，退出')
    except Exception:
        log('服务异常:\n' + traceback.format_exc())
        raise
    finally:
        # 面板要退出了，没人再等"跑完当前影片"，直接结束子进程
        force_stop()
        # 面板拉起来的 metatube-server 也一并收掉，别留看不见的后台进程；
        # 用户自己双击 bat 启动的实例不在 state 里，这里不会误杀
        stop_metatube()
        srv.server_close()
        log('面板已退出')


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log('面板启动失败:\n' + traceback.format_exc())
        raise
