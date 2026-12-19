"""库修复执行器：按固定顺序依次调用 tools 下的脚本

这个文件是常驻脚本（不是临时生成），面板点「修复」时会以子进程方式调用它。
之所以做成独立文件，是因为把这段源码嵌在 panel.py 的字符串里时，
转义和中文标点极易出错（已踩过一次）。

执行顺序由调用方（panel.py 的 FIX_ORDER）决定并按传入顺序执行：
censor 改的是 tag 值，必须在 genre 处理之后，这个依赖关系在那边维护。
本文件不再自己定义顺序，避免两处各写一份后悄悄不一致。
"""
import os
import subprocess
import sys

SCRIPTS = {
    'stale': 'tools/cleanup_stale_dirs.py',
    'foreign': 'tools/cleanup_foreign_metadata.py',
    'genre': 'tools/split_genre.py',
    'censor': 'tools/fix_censor.py',
}
TITLES = {
    'stale': '空壳目录',
    'foreign': '外来元数据',
    'genre': 'genre 格式',
    'censor': '打码标记',
}


def decode(raw):
    """工具脚本在 Windows 下可能按 GBK 输出，两种编码都试一下"""
    if not raw:
        return ''
    for enc in ('utf-8', 'gbk'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def normalize(text):
    """把 CRLF / 孤立 CR 统一成 LF

    面板用 LineFeed 切行，它把孤立的 \\r 当作 tqdm 的进度条回车，
    会丢弃该行已累积的内容。子进程输出 \\r\\r\\n 时正文会被整行吃掉。
    """
    return text.replace('\r\n', '\n').replace('\r', '\n')


def main():
    root = sys.argv[1]
    # 保留调用方给的顺序，只过滤掉不认识的 key
    wanted = [t for t in sys.argv[2:] if t in SCRIPTS]
    if not wanted:
        print('没有指定要执行的修复项')
        return
    for i, key in enumerate(wanted, 1):
        print('\n########## [%d/%d] %s ##########' % (i, len(wanted), TITLES[key]))
        script = SCRIPTS[key]
        try:
            env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
            r = subprocess.run([sys.executable, '-u', script, root, '--apply'],
                               capture_output=True, env=env)
            for stream in (r.stdout, r.stderr):
                text = normalize(decode(stream))
                if text.strip():
                    sys.stdout.write(text)
                    if not text.endswith('\n'):
                        sys.stdout.write('\n')
            print('[退出码 %s]' % r.returncode)
        except Exception as e:
            print('执行失败: %s' % e)
    print('\n########## 全部完成 ##########')


if __name__ == '__main__':
    main()
