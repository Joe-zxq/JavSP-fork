# 保留文件名里的 -U / -C / -UC 标记

> 结论：标记目前在"生成新文件名"那一步就已经丢了，NFO 里也没有。
> 现在改成：**默认写进 NFO 的 tag（Jellyfin 详情页可见、可筛选）**，另可选写回文件名。

## 1. 信息是在哪一步丢的

以文件 `D:\jav\ABF-213-UC.mp4` 为例，处理链路如下：

```
文件名 ABF-213-UC.mp4
  │  scan_movies() → Movie(files=['...ABF-213-UC.mp4'])
  │  Movie.attr_str = detect_special_attr(...) = '-UC'      ← 信息还在
  │  Movie.uncensored = True / Movie.hard_sub = True        ← 信息还在
  │
  ├─ generate_names(): d = info.get_info_dic()               ← 字典里没有 attr
  │     basename_pattern '{num}' → 'ABF-213'
  │
  ├─ write_nfo(info, ...): 只用 MovieInfo（刮削数据）        ← 拿不到 attr
  │
  └─ poster 水印 add_label_to_poster()                       ← 唯一能留痕的地方
        但 config.yml 里 cover.add_label: false              ← 未开启水印
```

所以整理完就只剩 `[ABF-213] 标题\ABF-213.mp4`，什么标记都没有。NFO 里的
`<tag>无码</tag>` 来自刮削站点的 `uncensored` 字段，跟文件名标记不是一回事：
**无码流出片在站点上通常仍被标成"有码"**，所以那个 tag 反而会误导。

## 2. 有三个可落点

| 落点 | Jellyfin 显示位置 | 优点 | 缺点 |
|---|---|---|---|
| NFO `<tag>` | 详情页「标签」，可筛选 | 不动文件结构，改配置即可 | 需要重新刮削/回填才有 |
| NFO `<genre>` | 详情页「类型」（更显眼） | 筛选入口最明显 | 会污染类型列表（`custom_genres_fields` 已经加了 `{censor}`） |
| 文件名/文件夹名 `{attr}` | 列表页标题、资源管理器 | 一眼可见，重装媒体库也不丢 | 改了命名模板，同番号的不同版本会变成两个条目 |

推荐组合：**`<tag>` 默认开 + `{attr}` 按需用在文件名**。

## 3. 本次实现

### 3.1 配置（`config.yml`）

```yaml
summarizer:
  path:
    # 想保留到文件名就改成 '{num}{attr}' → ABC-123-UC.mp4
    basename_pattern: '{num}'
  nfo:
    # 把文件名里的 -U/-C/-UC 写进 nfo 的 tag
    attr_tags: true
    attr_tag_names:
      U: 无码
      C: 中字
```

### 3.2 代码改动

| 文件 | 改动 |
|---|---|
| `javsp/config.py` | `NFOSummarize` 增加 `attr_tags`（默认 true）、`attr_tag_names`（默认 `{U: 无码, C: 中字}`） |
| `javsp/nfo.py` | `write_nfo(info, nfo_file, attr_str='')`；按标记追加 tag（去重后写入） |
| `javsp/__main__.py` | 调用处传入 `movie.attr_str`；命名字典增加 `d['attr']`，模板里可用 `{attr}` |

`{attr}` 的取值：`''` / `-U` / `-C` / `-UC`（多分片影片暂时为空，和原逻辑一致）。

### 3.3 效果

源文件 `D:\jav\ABF-213-UC.mp4` 整理后：

```xml
<movie>
  <title>ABF-213 标题</title>
  <uniqueid type="num">ABF-213</uniqueid>
  <genre>…</genre>
  <tag>无码</tag>      <!-- 来自文件名 -U（同时也让 {censor} 变成"无码"） -->
  <tag>中字</tag>      <!-- 来自文件名 -C -->
</movie>
```

注意：`{censor}` 会被文件名带 `-U` 覆盖（见第 5 节），所以不会出现"无码 + 有码"两个互相矛盾的标签；
去重之后一个 `无码` 就够了。

如果改了 `basename_pattern: '{num}{attr}'`，文件名同时变成 `ABF-213-UC.mp4`。

## 4. 对已有影片的影响（重要）

- **已经整理进 `D:\JAV` 的旧影片无法自动补回**：源文件已经被移走/改名，标记信息已经没了。
  （除非当初开了 `cover.add_label` 在封面上盖了章。）
- **扫描目录里带 `-U/-C/-UC` 的文件**，整理时会自动带上标签。
- 如果想给老片补：只能靠外部信息（比如下载时的原始种子名）。可以写个回填工具，按番号匹配一个映射表来补 tag，但需要来源，做不到自动。

## 5. 相关 bug：`{censor}` 映射写反了（已修复）

`javsp/datatype.py` 原来是：

```python
d['censor'] = Cfg().summarizer.censor_options_representation[1 if info.uncensored else 0]
```

而配置注释是"依次设置 **已知无码 / 已知有码 / 不确定**"，实测三档全错：

| `info.uncensored` | 应该得到 | 修复前 | 修复后 |
|---|---|---|---|
| `True`（无码） | 无码 | **有码** | 无码 ✓ |
| `False`（有码） | 有码 | **无码** | 有码 ✓ |
| `None`（未知） | 打码情况未知 | **无码** | 打码情况未知 ✓ |

修复后统一走 `javsp/datatype.py::censor_text()`，并且**文件名带 `-U` 时以文件名为准**
（无码流出片在站点上通常仍标"有码"，两边会打架）：

```python
def censor_text(info, attr_str=''):
    opts = Cfg().summarizer.censor_options_representation
    if 'U' in (attr_str or ''):      # 文件名说无码，就是无码
        index = 0
    elif info.uncensored is True:
        index = 0
    elif info.uncensored is False:
        index = 1
    else:
        index = 2
    return opts[index] if index < len(opts) else opts[0]
```

`get_info_dic()`（命名模板）、`generate_names()`、`write_nfo()` 三处都改成调它，
所以命名、NFO 的 genre、NFO 的 tag 三处的 `{censor}` 完全一致。

影响范围：**只影响以后生成的 nfo**。已有库里的旧 nfo 不会被改写
（它们里面那个"打码情况未知"反倒说明当初用的版本是对的，反了的是重构后的源码）。

回归测试已加进 `verify.py`，5 种组合各一条：

| uncensored | 文件名标记 | 结果 |
|---|---|---|
| True | 无 | 无码 |
| False | 无 | 有码 |
| None | 无 | 打码情况未知 |
| False | `-U` | 无码（文件名优先） |
| False | `-C` | 有码（标记只管字幕） |

## 6. 验证

单测（`test_attr.py`，不联网、不跑整理）：

```
带 -UC    attr='-UC' uncensored=True  hard_sub=True
带 -C     attr='-C'  uncensored=False hard_sub=True
带 -U     attr='-U'  uncensored=True  hard_sub=False
无标记    attr=''    uncensored=False hard_sub=False

{num}{attr}            -> ABF-213-UC
[{num}] {title}{attr}  -> [ABF-213] 测试标题-UC

NFO（带标记）: <tag>无码</tag>=True <tag>中字</tag>=True
```

`verify.py` 也加了两条自检（识别 `-UC`、配置项存在），下次跑 `verify.py` 会一起检查。

## 7. 可选的后续

1. **回填工具**：扫描 `D:\jav` 尚未整理的源文件名 → 生成"番号 → 标记"映射，给已经整理过的影片补 tag。
2. **Jellyfin 多版本**：如果同一番号的有码/无码两份都想留，现在是两个独立文件夹（两个条目）。
   想让 Jellyfin 显示成一个条目的两个版本，需要把两份放进同一文件夹并按版本命名，
   这跟当前"模板按 {attr} 分文件夹"的路线冲突，属于另一个设计，先不动。
