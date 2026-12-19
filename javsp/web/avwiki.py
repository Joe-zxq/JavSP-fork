"""从av-wiki抓取数据"""
import logging
import re


from javsp.web.base import *
from javsp.web.exceptions import *
from javsp.datatype import MovieInfo

logger = logging.getLogger(__name__)
base_url = 'https://av-wiki.net'

# 页面上的字段名 → MovieInfo 属性
# メーカー 是厂牌（如 プレステージ），レーベル 是它下面的子品牌（如 ABSOLUTELY FANTASIA），
# 两者不能都写进 producer，否则 nfo 的 <studio> 会随抓取顺序在不同厂牌间跳动
ATTR_MAP = {
    'メーカー': 'producer',
    'レーベル': 'publisher',
    'AV女優名': 'actress',
    'メーカー品番': 'dvdid',
    'FANZA品番': 'cid',
    'シリーズ': 'serial',
    '配信開始日': 'publish_date',
}


def _cell_value(dd):
    """表格单元格的文本：有链接时取链接文字（女优名可能是多个）"""
    links = dd.xpath('a')
    if links:
        values = [(a.text_content() or '').strip() for a in links]
        values = [v for v in values if v]
        if len(values) > 1:
            return values
        if values:
            return values[0]
    return (dd.text_content() or '').strip()


def _pick_cover(html, dvdid: str) -> str:
    """从页面里挑出本番号的封面图

    av-wiki 的封面来自不同图床（DMM、mgstage），文件名里一般带番号，
    所以按"URL 里含标签+数字"来匹配，避免抓到侧栏推荐位的其它影片封面。
    """
    label, _, number = dvdid.partition('-')
    if number:
        pattern = re.compile(re.escape(label) + r'[-_/]?0*' + re.escape(number), re.I)
    else:
        pattern = re.compile(re.escape(dvdid), re.I)

    for img in html.xpath('//img'):
        urls = []
        src = img.get('src') or ''
        if src and not src.startswith('data:'):
            urls.append(src)
        for part in (img.get('srcset') or '').split(','):
            url = part.strip().split(' ')[0]
            if url:
                urls.append(url)
        for url in urls:
            if 'wp-content' in url:
                continue
            if pattern.search(url):
                return url.split('?')[0]

    # 兜底：已知图床上的第一张图
    for img in html.xpath('//img'):
        src = img.get('src') or ''
        if 'wp-content' in src:
            continue
        if any(host in src for host in ('pics_dig', 'awsimgsrc', 'image.mgstage.com')):
            return src.split('?')[0]
    return ''


def parse_data(movie: MovieInfo):
    """从网页抓取并解析指定番号的数据
    Args:
        movie (MovieInfo): 要解析的影片信息，解析后的信息直接更新到此变量内
    """
    movie.url = url = f'{base_url}/{movie.dvdid}'
    resp = request_get(url, delay_raise=True)
    if resp.status_code == 404:
        raise MovieNotFoundError(__name__, movie.dvdid)
    html = resp2html(resp)

    # 元数据表：站点把字段放在 <dl class="dltable"> 的 dt/dd 里
    data = {}
    for table in html.xpath("//dl[@class='dltable']"):
        for dt, dd in zip(table.xpath('dt'), table.xpath('dd')):
            key = (dt.text_content() or '').strip()
            if key:
                data[key] = _cell_value(dd)

    # 没有元数据表说明这个番号在站点上不存在（反查页面是搜索/推荐页）
    if not data:
        raise MovieNotFoundError(__name__, movie.dvdid)

    # 标题：<h1>… - CAWD-764</h1>，去掉后缀里的番号和前缀里的【番号】
    title = ''
    h1 = html.xpath('//h1')
    if h1:
        title = (h1[0].text_content() or '').strip()
        title = re.sub(r'\s*[-–—]\s*' + re.escape(movie.dvdid) + r'\s*$', '', title, flags=re.I)
        title = title.replace(f'【{movie.dvdid}】', '').replace(f'[{movie.dvdid}]', '')
        title = title.strip()

    # 封面：优先找文件名里含本番号的图（DMM 图床 / mgstage 图床混用）
    cover = _pick_cover(html, movie.dvdid)
    if cover:
        movie.cover = cover

    for key, attr in ATTR_MAP.items():
        value = data.get(key)
        if not value:
            continue
        if attr == 'actress':
            movie.actress = value if isinstance(value, list) else [value]
        else:
            setattr(movie, attr, value)

    if title:
        movie.title = title
    movie.uncensored = False    # 服务器在日本且面向日本国内公开发售，不会包含无码片


if __name__ == "__main__":
    import pretty_errors
    pretty_errors.configure(display_link=True)

    movie = MovieInfo('CAWD-764')
    try:
        parse_data(movie)
        print(movie)
    except CrawlerError as e:
        logger.error(e, exc_info=1)
