"""从JavBus抓取数据"""
import logging


from javsp.web.base import *
from javsp.web.exceptions import *
from javsp.func import *
from javsp.config import Cfg, CrawlerID
from javsp.datatype import MovieInfo, GenreMap


logger = logging.getLogger(__name__)
genre_map = GenreMap('data/genre_javbus.csv')
permanent_url = 'https://www.javbus.com'
if Cfg().network.proxy_server is not None:
    base_url = permanent_url
else:
    base_url = str(Cfg().network.proxy_free[CrawlerID.javbus])

# JavBus 会按 Accept-Language 决定是否返回年龄/人机验证页：缺少该头部时，
# 即使带上站点的Cookie也会被重定向到 /doc/driver-verify，页面上取不到任何影片信息。
# 这里单独维护一个Request实例，避免改动base.py中共用的headers影响其它抓取器。
request = Request()
request.headers['Accept-Language'] = 'zh-CN,zh;q=0.9,zh-TW;q=0.8,ja;q=0.7,en;q=0.6'


def parse_data(movie: MovieInfo):
    """从网页抓取并解析指定番号的数据
    Args:
        movie (MovieInfo): 要解析的影片信息，解析后的信息直接更新到此变量内
    """
    url = f'{base_url}/{movie.dvdid}'
    resp = request.get(url, delay_raise=True)
    # 与base.request_get保持一致：优先识别CloudFlare的人机校验页，其余状态码再抛HTTP错误
    if resp.status_code == 403 and b'>Just a moment...<' in resp.content:
        raise SiteBlocked(f'403 Forbidden: 无法通过CloudFlare检测: {url}')
    # 404说明该站点没有这部影片，属于正常结果；直接抛HTTPError会被上层当成网络故障而白等3次重试
    if resp.status_code == 404:
        raise MovieNotFoundError(__name__, movie.dvdid)
    resp.raise_for_status()
    # 疑似JavBus检测到类似爬虫的行为时会要求登录，不过发现目前不需要登录也可以从重定向前的网页中提取信息。
    # 但被重定向到验证页时，重定向前的那一跳是个空响应（body只有两个空格），直接解析必然抛
    # 'Document is empty'，所以只在响应确实带内容时才使用它。
    if resp.history and resp.history[0].status_code == 302 and resp.history[0].content.strip():
        html = resp2html(resp.history[0])
    else:
        html = resp2html(resp)
    # 引入登录验证后状态码不再准确，因此还要额外通过检测标题来确认是否发生了404
    page_title = html.xpath('/html/head/title/text()')
    if page_title and page_title[0].startswith('404 Page Not Found!'):
        raise MovieNotFoundError(__name__, movie.dvdid)

    container_tag = html.xpath("//div[@class='container']")
    # 被重定向到年龄/人机验证页时也会命中container，但页面里没有影片标题和封面
    if not container_tag or not container_tag[0].xpath("h3/text()"):
        raise MovieNotFoundError(__name__, movie.dvdid)
    container = container_tag[0]
    title = container.xpath("h3/text()")[0]
    cover_tag = container.xpath("//a[@class='bigImage']/img/@src")
    if not cover_tag:
        raise MovieNotFoundError(__name__, movie.dvdid)
    cover = cover_tag[0]
    preview_pics = container.xpath("//div[@id='sample-waterfall']/a/@href")
    info_tag = container.xpath("//div[@class='col-md-3 info']")
    if not info_tag:
        raise MovieNotFoundError(__name__, movie.dvdid)
    info = info_tag[0]
    dvdid_tag = info.xpath("p/span[text()='識別碼:']")
    if not dvdid_tag or dvdid_tag[0].getnext() is None:
        # 番号字段缺失时无法确定抓到的确实是目标影片，按未找到处理
        raise MovieNotFoundError(__name__, movie.dvdid)
    dvdid = dvdid_tag[0].getnext().text
    if not dvdid:
        raise MovieNotFoundError(__name__, movie.dvdid)
    publish_date_tag = info.xpath("p/span[text()='發行日期:']")
    publish_date = publish_date_tag[0].tail.strip() if publish_date_tag and publish_date_tag[0].tail else '0000-00-00'
    duration_tag = info.xpath("p/span[text()='長度:']")
    duration_text = duration_tag[0].tail if duration_tag and duration_tag[0].tail else ''
    duration = duration_text.replace('分鐘', '').strip()
    director_tag = info.xpath("p/span[text()='導演:']")
    if director_tag:    # xpath没有匹配时将得到空列表
        movie.director = director_tag[0].getnext().text.strip()
    producer_tag = info.xpath("p/span[text()='製作商:']")
    if producer_tag:
        text = producer_tag[0].getnext().text
        if text:
            movie.producer = text.strip()
    publisher_tag = info.xpath("p/span[text()='發行商:']")
    if publisher_tag:
        movie.publisher = publisher_tag[0].getnext().text.strip()
    serial_tag = info.xpath("p/span[text()='系列:']")
    if serial_tag:
        movie.serial = serial_tag[0].getnext().text
    # genre, genre_id
    genre_tags = info.xpath("//span[@class='genre']/label/a")
    genre, genre_id = [], []
    for tag in genre_tags:
        tag_url = tag.get('href')
        pre_id = tag_url.split('/')[-1]
        genre.append(tag.text)
        if 'uncensored' in tag_url:
            movie.uncensored = True
            genre_id.append('uncensored-' + pre_id)
        else:
            movie.uncensored = False
            genre_id.append(pre_id)
    # JavBus的磁力链接是依赖js脚本加载的，无法通过静态网页来解析
    # actress, actress_pics
    actress, actress_pics = [], {}
    actress_tags = html.xpath("//a[@class='avatar-box']/div/img")
    for tag in actress_tags:
        name = tag.get('title')
        pic_url = tag.get('src')
        actress.append(name)
        if not pic_url.endswith('nowprinting.gif'):     # 略过默认的头像
            actress_pics[name] = pic_url
    # 整理数据并更新movie的相应属性
    movie.url = f'{permanent_url}/{movie.dvdid}'
    movie.dvdid = dvdid
    movie.title = title.replace(dvdid, '').strip()
    movie.cover = cover
    movie.preview_pics = preview_pics
    if publish_date != '0000-00-00':    # 丢弃无效的发布日期
        movie.publish_date = publish_date
    movie.duration = duration if duration and duration.isdigit() and int(duration) else None
    movie.genre = genre
    movie.genre_id = genre_id
    movie.actress = actress
    movie.actress_pics = actress_pics


def parse_clean_data(movie: MovieInfo):
    """解析指定番号的影片数据并进行清洗"""
    parse_data(movie)
    movie.genre_norm = genre_map.map(movie.genre_id)
    movie.genre_id = None   # 没有别的地方需要再用到，清空genre id（暗示已经完成转换）


if __name__ == "__main__":
    import pretty_errors
    pretty_errors.configure(display_link=True)
    logger.root.handlers[1].level = logging.DEBUG

    movie = MovieInfo('NANP-030')
    try:
        parse_clean_data(movie)
        print(movie)
    except CrawlerError as e:
        logger.error(e, exc_info=1)
