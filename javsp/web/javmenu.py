"""从JavMenu抓取数据"""
import logging

from javsp.web.base import Request, resp2html
from javsp.web.exceptions import *
from javsp.datatype import MovieInfo


request = Request()

logger = logging.getLogger(__name__)
base_url = 'https://mrzyx.xyz'


def parse_data(movie: MovieInfo):
    """从网页抓取并解析指定番号的数据
    Args:
        movie (MovieInfo): 要解析的影片信息，解析后的信息直接更新到此变量内
    """
    # JavMenu网页做得很不走心，将就了
    url = f'{base_url}/{movie.dvdid}'
    r = request.get(url)
    if r.history:
        # 被重定向到主页说明找不到影片资源
        raise MovieNotFoundError(__name__, movie.dvdid)

    html = resp2html(r)
    # 站点改版后不再有 col-md-9 px-0 这个容器，但它只是页面外层布局，
    # 下面解析用到的锚点在整页范围内同样唯一，因此退化为从整页查找。
    container_tag = html.xpath("//div[@class='col-md-9 px-0']")
    container = container_tag[0] if container_tag else html
    title_tag = html.xpath("//div[@class='col-12 mb-3']/h1/strong/text()")
    if not title_tag:
        # 改版后标题改为 h1 内的文本，且带上番号前缀
        title_tag = [t.strip() for t in html.xpath("//h1//text()") if t.strip()]
    if not title_tag:
        raise MovieNotFoundError(__name__, movie.dvdid)
    title = title_tag[0]
    # 竟然还在标题里插广告，真的疯了。要不是我已经写了抓取器，才懒得维护这个破站
    title = title.replace('  | JAV目錄大全 | 每日更新', '')
    title = title.replace(' 免費在線看', '').replace(' 免費AV在線看', '')
    cover_tag = container.xpath("//div[@class='single-video']")
    if len(cover_tag) > 0:
        # 改版后 single-video 里包的是 <img>，不再是带 data-poster 的 <video>
        video_tag = cover_tag[0].find('video')
        if video_tag is not None and video_tag.get('data-poster'):
            # URL首尾竟然也有空格……
            movie.cover = video_tag.get('data-poster').strip()
        elif video_tag is not None and video_tag.get('poster'):
            # 另一套模板用的是标准的 poster 属性
            movie.cover = video_tag.get('poster').strip()
        else:
            poster_img = cover_tag[0].xpath(".//img/@src")
            if poster_img:
                movie.cover = poster_img[0].strip()
        # 预览影片改为blob了，无法获取
        # movie.preview_video = video_tag.find('source').get('src').strip()
    else:
        cover_img_tag = container.xpath("//img[@class='lazy rounded']/@data-src")
        if cover_img_tag:
            movie.cover = cover_img_tag[0].strip()
    info_tag = container.xpath("//div[@class='card-body']")
    if not info_tag:
        raise MovieNotFoundError(__name__, movie.dvdid)
    info = info_tag[0]
    # 改版后日期字段由 '日期:' 改名为 '發佈於:'
    publish_tag = info.xpath("div/span[contains(text(), '日期:') or contains(text(), '發佈於:')]")
    publish_date = publish_tag[0].getnext().text if publish_tag and publish_tag[0].getnext() is not None else None
    duration_tag = info.xpath("div/span[contains(text(), '時長:')]")
    duration = duration_tag[0].getnext().text.replace('分鐘', '') if duration_tag and duration_tag[0].getnext() is not None else None
    producer = info.xpath("div/span[contains(text(), '製作:')]/following-sibling::a/span/text()")
    if producer:
        movie.producer = producer[0]
    genre_tags = info.xpath("//a[@class='genre']")
    genre, genre_id = [], []
    for tag in genre_tags:
        items = tag.get('href').split('/')
        pre_id = items[-3] + '/' + items[-1]
        genre.append(tag.text.strip())
        genre_id.append(pre_id)
        # genre的链接中含有censored字段，但是无法用来判断影片是否有码，因为完全不可靠……
    actress = info.xpath("div/span[contains(text(), '女優:')]/following-sibling::*/a/text()") or None
    magnet_table = container.xpath("//table[contains(@class, 'magnet-table')]/tbody")
    if magnet_table:
        magnet_links = magnet_table[0].xpath("tr/td/a/@href")
        # 它的FC2数据是从JavDB抓的，JavDB更换图片服务器后它也跟上了，似乎数据更新频率还可以
        movie.magnet = [i.replace('[javdb.com]','') for i in magnet_links]
    preview_pics = container.xpath("//a[@data-fancybox='gallery']/@href")

    if (not movie.cover) and preview_pics:
        movie.cover = preview_pics[0]
    clean_title = title.replace(movie.dvdid, '').strip()
    # 影片页不存在时，站点会返回“猜你喜歡”聚合页（HTTP 200，没有番号字段和影片标题），
    # 必须按未找到处理，否则会把聚合页的标题当成影片信息写进nfo。
    if not publish_date and not clean_title and not movie.cover:
        raise MovieNotFoundError(__name__, movie.dvdid)
    movie.url = url
    movie.title = clean_title
    movie.preview_pics = preview_pics
    movie.publish_date = publish_date
    movie.duration = duration
    movie.genre = genre
    movie.genre_id = genre_id
    movie.actress = actress


if __name__ == "__main__":
    import pretty_errors
    pretty_errors.configure(display_link=True)
    logger.root.handlers[1].level = logging.DEBUG

    movie = MovieInfo('FC2-718323')
    try:
        parse_data(movie)
        print(movie)
    except CrawlerError as e:
        logger.error(e, exc_info=1)
