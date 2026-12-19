"""javsp 与网页面板共用的日志文本

单独一个模块、只含一个字典、不 import 任何东西：
面板靠解析这几行统计进度和生成运行报告，但它本身是"零依赖、随便哪个 Python 都能跑"
的排查工具，不能为了拿这几条文案去依赖 tqdm/lxml 那一堆东西。
"""

MSG = {
    'scan_done': '扫描影片文件：共找到 {count} 部影片',
    'shard_assigned': '分片 {index}/{count}: 本进程负责 {mine}/{total} 部',
    'movie_start': '正在整理: {files}',
    'movie_ok': '整理完成，相关文件已保存到: {path}',
    'movie_fail': '整理失败: {reason}',
}
