# 外部元数据源方案（MetaTube 调研 + 备选）

> 状态：**路线 A 已部分落地** —— `javsp/web/metatube.py` 已实现，配置项 `crawler.metatube`
> （`enabled` / `server` / `timeout`），server 未启动时静默跳过。是否长期维护自建 server 仍需确认。
> 背景数据：2026-12-12 01:56–03:35 那一轮，91 部开始 / 67 成功 / 21 失败。

## 0. 为什么要考虑换源

一次真实运行中 21 部失败，按原因：

| 原因 | 数量 | 说明 |
|---|---|---|
| 下载封面失败 | 13 | jav321 图床 403（防盗链），11 部是 `STIME-051~076`，另加 `ASEX-003`、`OREV-113` |
| 8 抓取器无数据 | 5 | 无码/海外：`032025-001-carib`、`dandy-406`、`hawa-359`、`HEYZO-3628`、`dasd-852` |
| 5 抓取器无数据（FC2） | 3 | `FC2-834923`、`FC2-1229755`、`FC2-880652` |

**最大变量是 javdb 被 451**（264 次请求全 451，连首页都拦），导致 88% 的片子只能靠 jav321 单源，而 jav321 的封面是坏的。

## 1. 当前各源实测（2026-12-12 04:00）

| 源 | 状态 | 备注 |
|---|---|---|
| mgstage / prestige | ✅ 200 | 已在用 |
| jav321 | ⚠️ 页面 200 / 图床 403 | 元数据可用，封面不可用 |
| **avwiki** | ✅ 已修复 | 解析器重写完毕，加入源列表 |
| javbus | ❌ 302 driver-verify | 需要 JS 验证，requests 过不去 |
| javdb | ❌ 451 | IP 级封锁；镜像 `javdb580` 版权页、`javdb32/007/368` 是 JS 跳转壳 |
| javlib | ❌ 403 | Cloudflare |
| avsox / airav | ❌ 302 停站 / 521 | 站不可用 |
| arzon | ⚠️ 200 但查不到 | 收录范围有限 |
| DMM/fanza | ⚠️ 通用页 | 需要更强的反爬处理 |

**avwiki 修复后的收益**：21 部失败里能救回 **4 部**（`ASEX-003`、`OREV-113`、`HAWA-359`、`DASD-852`），其余 17 部 av-wiki 不收（页面 404）。

## 2. MetaTube 是什么

一句话：**一个自建的刮削后端 + 客户端插件**。后端 Go 编写（Apache-2.0），聚合 37 个数据源；插件负责把数据灌进 Jellyfin/Emby。

```
Jellyfin 插件 ──HTTP──> metatube-server ──> 37 个 provider
                              │
                     /v1/providers 等 REST API
```

### 2.1 组件

| 组件 | 是什么 | 是否必须 |
|---|---|---|
| `metatube-server` | 本机小服务（单 exe 或 Docker），负责抓取与反爬 | 想用这套源就要 |
| `jellyfin-plugin-metatube` | Jellyfin 插件 | 走 JavSP 路线时**不需要** |
| `metatube-sdk-go` | 上面 server 的源码（Go，Apache-2.0） | 不需要，可参考 |
| `javsp/web/metatube.py` | 需要新写的适配器（crawler） | 走路线 A 时写 |

### 2.2 能力（官方 README）

- 完整元数据：标题、简介、类型、导演、演员、厂牌
- 全库搜索：影片**和演员**
- 在线预告片
- 计划任务：类型整理、插件自动更新
- **人脸识别裁剪主图**
- **自动翻译**（元数据翻成指定语言）

### 2.3 37 个数据源

```
10musume 1pondo av-league avbase aventertainments c0930 caribbeancom caribbeancompr
dahlia duga faleno fanza fc2 fc2db fc2hub fc2ppvdb gcolle getchu gfriends h0930
h4610 heydouga heyzo internal jav321 javbus javfree kin8tengoku madouqu mgstage
muramura mywife pacopacomama pcolle sod theporndb tokyo-hot
```

对上轮失败直接相关：`caribbeancom`、`heyzo`、`fc2hub`/`fc2ppvdb`、`theporndb`，以及常规的 `javbus`、`jav321`、`mgstage`。

### 2.4 部署与参数（实测源码/文档）

```powershell
# Windows：单 exe，双击或命令行；带代理（server 走 HTTP_PROXY/HTTPS_PROXY）
$env:HTTP_PROXY='http://127.0.0.1:7897'; $env:HTTPS_PROXY='http://127.0.0.1:7897'
.\metatube-server.exe -bind 127.0.0.1 -port 8080 -dsn metatube.db
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `-bind` | 空（监听所有网卡） | **建议显式 `127.0.0.1`**，否则局域网可访问 |
| `-port` | 8080 | |
| `-dsn` | 空（内存模式） | 传文件名用 SQLite 持久化；重启不丢缓存 |
| `-token` | 空 | 只有公网部署才需要；本地不用 |

- 资源需求：内存 ≥128MB、磁盘 ≥2GB；
- 官方**免费公共后端已下线**，必须自建；
- 出口最好日本/美国（部分源仅对这两地开放）。

### 2.5 版本兼容（插件清单实测）

| 插件版本 | targetAbi |
|---|---|
| 2026.11.x | **12.0** |
| 2025.10~11 | **10.11** |
| 2025.04 及更早 | 10.9 |

**没有 10.10 的版本**；例如 Jellyfin 10.10.3 走插件路线需要先升到 10.11.11（与对 ThePornDB 插件的结论一致）。

### 2.6 一个关键冲突

Jellyfin 的**本地 nfo 优先级高于任何远程元数据提供者**（官方文档：`Local metadata will always be fetched and has priority over remote metadata providers`，且无法关闭）。

库里的 nfo 由 JavSP 写入 → **插件路线对现有条目无效**，只对"没有 nfo"的新库有效。

## 3. 三条可选路线

### 路线 A：server + JavSP 适配器（推荐候选）

```
metatube-server.exe（127.0.0.1:8080，走 Clash）
        ↑ HTTP
javsp/web/metatube.py（新写的 crawler，约 100 行）
        ↑
JavSP 照旧：命名、移动、写 nfo
```

- **成本**：M（1 个进程 + 约 100 行代码 + 回归测试）
- **收益**：37 个源（含 carib/HEYZO/FC2/TPDB），反爬由 server 统一处理
- **风险**：多一个常驻进程；server 的抓取质量/成功率未知（需实测）
- **不动**：JavSP 的命名、移动、nfo、面板、并发、停止逻辑全不变

### 路线 B：server + Jellyfin 插件（放弃 nfo 或双轨）

- **成本**：S（部署）+ 要先升 Jellyfin 到 10.11.11
- **代价**：JavSP 不再写 nfo（或两套数据并存会打架）
- **适合**：想让 Jellyfin 自己刮、不关心磁盘 nfo

### 路线 C：不用 MetaTube，继续补 Python 爬虫

- 今天修 avwiki 就是这条路（+4 部）
- 可以再修 javbus（JS 验证，成本高）、给 carib/HEYZO 写专门爬虫（各 ~80 行）
- **适合**：坚持单进程、不愿引入额外服务

### 对比

| | 路线 A | 路线 B | 路线 C |
|---|---|---|---|
| 额外进程 | 1 个 exe | 1 个 exe | 无 |
| 代码量 | ~100 行 | 0（但要改流程） | 每站 80 行 |
| 覆盖源 | 37 | 37 | 2~3 |
| 与现有 nfo 冲突 | 无 | 有 | 无 |
| 维护成本 | 跟上游更新即可 | 跟上游 | 每个站自己修 |

## 4. 路线 A 的细化草案

### 4.1 接口

`javsp/web/metatube.py` 实现和现有 crawler 一样的 `parse_data(movie)`：

1. `GET http://127.0.0.1:8080/v1/movies/search?q=CAWD-764`（**端点与返回结构待实测确认**）
2. 取匹配度最高的结果 → `GET /v1/movies/{provider}/{id}`
3. 把 JSON 映射成 `MovieInfo`

### 4.2 字段映射

| MetaTube 字段 | MovieInfo |
|---|---|
| title / plot | title / plot |
| genres | genre / genre_norm |
| actors[] | actress[] |
| director | director |
| studio / maker | producer |
| cover / big_cover | cover / big_cover |
| release_date | publish_date |
| number | dvdid |
| 详情 URL | url |

### 4.3 配置项（草案）

```yaml
crawler:
  metatube:
    server: 'http://127.0.0.1:8080'
    timeout: 30
    # 只允许这些源参与（空=全部）
    providers: []
```

### 4.4 失败兜底

- server 没启动 / 超时 / 404 → 当作普通 crawler 失败（记日志，不阻塞其它源）
- 与现有 `required_keys: [cover, title]` 兼容：缺字段就判失败

### 4.5 验收标准（已更新为 04:16 那批的 21 部）

**已有数据、只缺封面的 11 部**（`STIME-051/052/059/060/063/064/067/068/069/075/076`）：
这不是"源"的问题，是 jav321 图床 403。除非新源能提供封面（javbus / MetaTube 的 javbus provider 也许可以），
否则按当前"封面失败=整部失败"的设计它们会一直失败。

**完全没数据的 7 部**（需要 MetaTube 的对应 provider）：

| 影片 | 需要的能力 |
|---|---|
| `032025-001-carib` | caribbeancom |
| `HEYZO-3628` | heyzo |
| `dandy-406-uncensored` | theporndb / avbase |
| `PTS-529` | 待确认 |
| `MD-0302`、`MD-0352`（麻豆傳媒） | **madouqu**（MetaTube 有这个源） |
| `sdmt-813` | 待确认 |

**FC2 3 部**（`FC2-834923`、`FC2-1229755`、`FC2-880652`）：fc2hub / fc2ppvdb。

验收方式：修好后重跑这 21 部，看命中率；至少要能覆盖 carib / heyzo / 麻豆 / FC2 这四类。

## 5. 待确认的点

1. 走 A（+适配器，保留 JavSP 流程）还是 B（换插件，放弃 nfo）？
2. 能不能接受常驻一个 `metatube-server.exe`（占 ~128MB 内存）？
3. server 用不用 `-dsn` 持久化缓存？
4. 出口：沿用本机代理（`HTTP_PROXY`）即可，还是需要单独节点？
5. 安全：`-bind 127.0.0.1` 固定本机（推荐），还是允许局域网访问？
6. 如果 A 失败（命中率低），退回到 C 继续修 Python 爬虫，还是就此接受现状？

## 6. 仍需验证的事项

- MetaTube API 的确切端点与返回 JSON 结构（目前只确认了 `/v1/providers`）
- 实际网络环境下，37 个源里能通几个
- `caribbeancom` / `heyzo` / `fc2hub` 对上面那 6 部的实际命中率

## 7. 参考

- 插件仓库：<https://github.com/metatube-community/jellyfin-plugin-metatube>
- 后端源码/发布：<https://github.com/metatube-community/metatube-sdk-go>
- 后端部署：<https://metatube-community.github.io/wiki/server-deployment/>
- 数据来源：<https://metatube-community.github.io/wiki/metadata-providers/>
- 代理配置：<https://metatube-community.github.io/wiki/proxy-configuration/>
- 插件安装：<https://metatube-community.github.io/wiki/plugin-installation/>
