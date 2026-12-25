# JavSP-fork 文档索引

> 最后更新 2026-12-19。设计文档在 `docs/方案/`。

## 目录结构

```
JavSP-fork/
├── javsp/              抓取与整理核心
│   ├── web/            各站点爬虫（avwiki / metatube / javdb / javbus …）
│   ├── messages.py     与面板共用的日志文案（零依赖）
│   ├── log.py          日志初始化、轮转、按轮归档
│   └── ...
├── panel/              本地面板（只依赖 Python 标准库）
│   ├── panel.py        HTTP 服务与进程调度
│   ├── index.html      页面骨架
│   ├── js/             前端逻辑（原生 ES Module，按职责分文件）
│   ├── style.css       样式
│   ├── fix_runner.py   库修复执行器
│   ├── start-panel.bat 启动面板（默认 127.0.0.1:8765）
│   └── run-javsp.bat   启动命令行整理
├── tools/              维护脚本（清理 / 回填 / 调试）
│   ├── _library.py     共用的库目录遍历
│   ├── cleanup_*.py    各类清理
│   ├── fix_censor.py   修正打码标记
│   ├── split_genre.py  拆分 genre
│   ├── backfill_nfo.py 补刮削
│   └── metatube/       metatube-server 启动脚本
├── unittest/           原有单元测试
├── docs/               本目录
│   ├── README.md       索引（本文件）
│   └── 方案/           设计文档
├── logs/               历史日志（每轮一个文件，保留最近 20 轮；不提交）
├── verify.py           改动验证（90 项，含 e2e / audit / netcheck）
└── config.yml          配置
```

## 一、设计文档

| 文档 | 内容 | 对应代码 |
|---|---|---|
| [JavSP-并行整理方案.md](方案/JavSP-并行整理方案.md) | 多进程分片、优雅停止、多进程停止正确性、网络自检 | `javsp/func.py` `shard_movies` / `stop_requested` |
| [JavSP-输出目录方案.md](方案/JavSP-输出目录方案.md) | output_root、同名复用、冲突改名 | `javsp/func.py` `get_output_root`<br>`javsp/datatype.py` `resolve_collision` |
| [JavSP-特殊标记保留方案.md](方案/JavSP-特殊标记保留方案.md) | `-U/-C/-UC` 写进 nfo tag、`{censor}` 映射 | `javsp/datatype.py` `censor_text`<br>`javsp/nfo.py` `write_nfo` |
| [JavSP-运行时功能方案.md](方案/JavSP-运行时功能方案.md) | 运行报告、进度/ETA、历史记录、日志轮转与噪声治理 | `panel/panel.py` `RunRecorder`<br>`javsp/log.py` `_rotate_if_large` |
| [JavSP-库健康面板设计.md](方案/JavSP-库健康面板设计.md) | 库健康检查、一键修复、补刮削 | `panel/panel.py` `start_fix` / `start_backfill`<br>`panel/fix_runner.py`<br>`tools/cleanup_*` `fix_censor` `split_genre` `backfill_nfo` |
| [JavSP-外部元数据源方案.md](方案/JavSP-外部元数据源方案.md) | MetaTube 调研（37 个源）+ 三条路线；**路线 A 已部分落地**（`javsp/web/metatube.py`） | `javsp/web/metatube.py` |
| [欧美片刮削方案调研.md](方案/欧美片刮削方案调研.md) | 欧美片源选项（调研，未实现） | — |

## 二、需要记住的坑

1. **Jellyfin 给 AV 建库，三样必须关**：TMDB 元数据下载器、Nfo 保存器、实时监控
2. **Jellyfin 数据库的真实列**：`ProviderIds`/`Tags`/`Images` 是 `TypedBaseItems` 的**独立列**，不在 `data` JSON 里
3. **首页卡片用 `Images/Thumb`**，不是 `Primary`——清理时要一起清
4. **`NC-17` 是 JavSP 自己写的**（`nfo.py:52`），不是污染
5. **备份数据库不能直接复制 `.db`**：有 WAL 未合并，要用 `sqlite3 backup()`

## 三、验证

```powershell
.\.venv\Scripts\python.exe verify.py            # 快速自检（不联网）
.\.venv\Scripts\python.exe verify.py e2e        # 真抓一部片（需要网络）
.\.venv\Scripts\python.exe verify.py audit "输出库目录"
.\.venv\Scripts\python.exe verify.py netcheck   # 网络出口与站点可达性
```
