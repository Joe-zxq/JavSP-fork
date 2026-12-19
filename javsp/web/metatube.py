"""从自建的 metatube-server 抓取数据

metatube-server 是一个独立的本机服务（见 tools/metatube/），内置 30+ 个数据源，
本模块只是它的 HTTP 客户端：把番号发过去，把返回的 JSON 转成 MovieInfo。

**可选源**，server 没启动或不想要都只是跳过：
- server 没启动 → 首次检查后缓存结果，后续请求全部跳过
- 超时/报错 → 当作普通抓取失败，不影响其它爬虫
- 配置 `crawler.metatube.enabled: false` → 完全不请求

它补上了 JavSP 自身爬虫覆盖不到的站（carib / HEYZO / FC2 / 麻豆等），
封面来自 DMM 图床，比 jav321 的防盗链图可靠。
"""
import logging

import requests

from javsp.config import Cfg
from javsp.web.exceptions import MovieNotFoundError, CrawlerError
from javsp.datatype import MovieInfo

logger = logging.getLogger(__name__)

# 服务可用性只探测一次，避免每部影片都发一次健康检查
_server_alive = None


def _api_base(cfg, path: str) -> str:
    """拼出完整的 API 地址

    pydantic 的 Url 类型转字符串时会去掉末尾斜杠，直接拼接会得到
    'http://127.0.0.1:8080v1/...' 这种非法 URL，所以这里统一补斜杠。
    """
    base = str(cfg.server).rstrip('/')
    return f'{base}/{path.lstrip("/")}'


def _server_alive_once() -> bool:
    """探测一次 server 是否在跑，结果缓存到进程结束"""
    global _server_alive
    if _server_alive is not None:
        return _server_alive
    cfg = Cfg().crawler.metatube
    try:
        requests.get(_api_base(cfg, 'v1/providers'), timeout=2)
        _server_alive = True
        logger.debug('metatube-server 已连接: %s' % cfg.server)
    except Exception as e:
        _server_alive = False
        logger.info(f'metatube-server 未启动或不可达，本次运行跳过该源: {cfg.server} ({type(e).__name__})')
    return _server_alive


def _large_cover(url: str) -> str:
    """把 DMM 的小图地址换成同目录下的大图地址

    DMM 的图片命名规律：
        xxxjp.jpg  日本站图（常是小图）
        xxxps.jpg  预览小图
        xxxpl.jpg  预览大图
    只有识别到这些后缀才替换，其它图床原样返回空。
    """
    if 'pics.dmm.co.jp' not in url:
        return ''
    for suffix in ('jp', 'ps', 'pt', 'pf'):
        if url.endswith(f'{suffix}.jpg'):
            return url[:-len(f'{suffix}.jpg')] + 'pl.jpg'
    return ''


def _clean_date(raw: str) -> str:
    """把 2025-01-03T00:00:00Z 转成 JavSP 使用的 2025-01-03"""
    return (raw or '')[:10]


def parse_data(movie: MovieInfo):
    """从 metatube-server 抓取并解析指定番号的数据

    Args:
        movie (MovieInfo): 要解析的影片信息，解析后的信息直接更新到此变量内
    """
    cfg = Cfg().crawler.metatube
    if not cfg.enabled:
        raise MovieNotFoundError(__name__, movie.dvdid or movie.cid)
    if not _server_alive_once():
        raise MovieNotFoundError(__name__, movie.dvdid or movie.cid)

    query = movie.dvdid or movie.cid
    url = _api_base(cfg, 'v1/movies/search')
    try:
        timeout = cfg.timeout.total_seconds()
    except AttributeError:
        timeout = float(cfg.timeout)     # 配置里直接写秒数时兜底
    try:
        resp = requests.get(url, params={'q': query}, timeout=timeout)
    except Exception as e:
        raise CrawlerError(__name__, f'请求 metatube-server 失败: {e}')

    # 404 表示服务端没有这个番号，属于"未找到"，不是错误
    if resp.status_code == 404:
        raise MovieNotFoundError(__name__, query)
    if resp.status_code != 200:
        raise CrawlerError(__name__, f'metatube-server 返回 {resp.status_code}')

    try:
        payload = resp.json()
    except ValueError as e:
        raise CrawlerError(__name__, f'metatube-server 返回了非 JSON 内容: {e}')

    results = payload.get('data') or []
    if not results:
        raise MovieNotFoundError(__name__, query)

    # 服务端已按相关度排序，取第一条
    item = results[0]

    # 标题
    title = (item.get('title') or '').strip()
    if title:
        movie.title = title

    # 封面：DMM 图床，进入统一的 covers 列表
    cover = item.get('cover_url') or item.get('thumb_url')
    if cover:
        movie.cover = cover
        # 有些站点（如素人片）返回的是 jp.jpg 小图，同一目录下的 pl.jpg 是大图。
        # 这里只把它作为"候选"追加到 big_cover，由下载逻辑优先尝试大图，
        # 失败会自动回退到 cover，不会因此丢封面。
        big = _large_cover(cover)
        if big:
            movie.big_cover = big

    # 演员
    actors = item.get('actors') or []
    if actors:
        movie.actress = [a.strip() for a in actors if a and a.strip()]

    # 发布日期
    date = _clean_date(item.get('release_date'))
    if date:
        movie.publish_date = date

    # 评分（10 分制，写入 nfo 的 <rating>）
    score = item.get('score')
    if score:
        movie.score = str(score)

    # 站点页面
    homepage = item.get('homepage')
    if homepage:
        movie.url = homepage

    # 说明：provider 字段是数据源名（FANZA/HEYZO 等），不是厂牌，
    # 所以不填进 producer，避免覆盖 mgstage/prestige 给的正确厂牌。
    # genre 该服务不提供，留空由其它爬虫补。
