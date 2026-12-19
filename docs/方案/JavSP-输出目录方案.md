# JavSP 输出目录方案（可选输出根目录 + 复用同名文件夹）

> 目标：把已有整理结果的输出目录（例如 `D:\JAV`）直接当作输出根目录继续往里整理；同名文件夹复用，不新建 `xxx (1)`、不覆盖已有影片文件（同名文件加 `-2` 后缀保留，重复项后续手动处理）。
>
> 状态：**已落地**。改动集中在 `config.yml`、`javsp/{config,func,datatype}.py`、`javsp/__main__.py`。

## 1. 行为定义

| 场景 | 行为 |
| --- | --- |
| 配置了 `summarizer.path.output_root` | 以它为根目录；相对模板拼到它下面，绝对模板原样使用 |
| 未配置 / 留空（`null`） | Windows 下弹目录选择框；直接取消则沿用旧行为（输出相对**扫描目录**） |
| 目标文件夹已存在（路径完全一致） | 直接复用，`makedirs(exist_ok=True)`；不建带序号的新目录 |
| 目标文件夹里的影片文件已存在 | 影片文件另起名 `[ABC-123]-2.mp4`、`-3`……（不覆盖） |
| 同番号但标题不同 → 文件夹名不同 | 各自新建（不做番号匹配合并） |
| 文件夹已存在且 `extrafanart` 已存在 | 复用目录；已下载的 `N.png` 跳过，不再报错 |
| 元数据（nfo / 封面 / 海报） | 复用目录时**覆盖**写入，保证一个影片目录只有一份元数据（媒体库才不会看到两份） |
| 某部影片处理出错 | 记日志 `整理失败: ...` 后继续处理下一部（current HEAD 里这段 `except` 被注释掉了，补丁一并恢复） |

## 2. 落地位置

改动分散在 5 个文件，各自的职责：

| 文件 | 改了什么 |
|---|---|
| `javsp/config.py` | `PathSummarize` 新增 `output_root: Path \| None = None`；pydantic/confz 自动支持配置文件、`--o` 命令行、`JAVSP_` 环境变量三种来源 |
| `config.yml` | 新增带注释的 `summarizer.path.output_root`，说明"留空则运行时询问、取消则沿用旧行为" |
| `javsp/func.py` | `get_output_root()`：按配置解析根目录；配置不可用时回退到选择框；**非交互场景直接返回 None**，否则会卡在弹窗上 |
| `javsp/__main__.py` | 模块级 `OUTPUT_ROOT`；`get_save_dir()` 统一拼接模板与根目录；`RunNormalMode()` 改用 `makedirs(exist_ok=True)`，剧照已存在时跳过，单部失败不中断整批 |
| `javsp/datatype.py` | `_unique_path()` 生成 `-2`/`-3`；`move_file()` 支持 `overwrite`（多版本同名时用） |

读代码请直接看上面这几个函数，本文档不再内嵌代码片段——之前贴的片段已经和实现漂移了（比如 `move_file` 后来加了 `overwrite` 参数）。

## 3. 示例配置

若库里已经是 `<女优>\[番号] <标题>\<番号>.mp4` 结构，可以这样配置：

```yaml
summarizer:
  path:
    output_root: 'D:/JAV'
    output_folder_pattern: '{actress}/[{num}] {title}'
    basename_pattern: '{num}'
    move_files: true
```

结果：`D:\JAV\篠田ゆう\[CESD-390] ...\CESD-390.mp4`。

注意：默认模板带 `#整理完成/` 前缀，配了 `output_root` 后如果不改模板，会变成 `D:\JAV\#整理完成\...`。所以要么像上面那样去掉前缀，要么保留 `#整理完成` 作为子目录（按自己的目录习惯决定）。

## 4. 运行方式（不需要打包）

### 4.1 网页面板（推荐，双击即用）

```
panel\start-panel.bat
```

双击后自动打开 `http://127.0.0.1:8765`，扫描目录 / 输出根目录 / 命名模板都可改，点「开始整理」实时看日志，可随时停止。

**排错**：

- 一定要双击 `start-panel.bat`，不要双击 `panel.py`（.py 出错时窗口会直接关，看不到原因）。
- 窗口一闪而过 / 页面打不开时，看 `panel\panel.log`：面板启动、JavSP 的完整输出、退出码都记在里面。
- 端口 8765 被占用时，面板会自动识别"已有面板在运行"并直接开浏览器；如果是别的程序占用，会自动换到 8766…8784。
- 关掉面板窗口会同时终止正在整理的任务。

### 4.2 直接跑（无界面）

`panel\run-javsp.bat`：弹出目录选择框后照旧流程整理。

或者命令行：

```powershell
cd <仓库目录>
.\.venv\Scripts\python.exe -m javsp
```

跳过弹窗、直接指定目录：

```powershell
.\.venv\Scripts\python.exe -m javsp --oscanner.input_directory "D:\jav" --osummarizer.path.output_root "D:\JAV"
```

临时覆盖模板：

```powershell
.\.venv\Scripts\python.exe -m javsp --osummarizer.path.output_folder_pattern "{actress}/[{num}] {title}"
```

### 4.3 打包（仅分发用）

**打包不是运行的前提**。只有想要一个可分发的 exe 时才需要（`python setup.py build`，cx_Freeze），否则 `D:\JavSP\JavSP.exe` 还是老代码、没有这些功能。

> 坑：`javsp/func.py` 里 `from packaging import version`，但 `pyproject.toml` 没有声明 `packaging`，纯净环境会报 `ModuleNotFoundError`。`.venv` 里需要补装 `packaging`；如果改用 `poetry install`，需要先 `poetry add packaging` 并更新 lock。

## 5. 验证清单

1. 新建两个临时目录：`scan`（放 1 个影片）与 `out`。
2. 第一次跑：`out\<女优>\[番号] 标题\` 生成，影片移动进去。
3. 把影片复制回 `scan` 再跑一次：
   - 文件夹**不**新建副本；
   - 影片变成 `[番号]-2.mp4`；
   - 日志出现 `输出文件夹: D:\JAV`。
4. 把 `output_root` 删掉/注释，跑一次：弹出选择框；取消后输出回到扫描目录内（老行为）。
5. 打开 `summarizer.extra_fanarts.enabled: true`，对已有 `extrafanart` 的目录再跑：不报错，已有剧照跳过。
6. 配置一个不存在的路径（如 `Z:\notexist`）：日志提示不可用并回退到选择框。

已做的离线校验：补丁 `git apply --check` 通过；4 个改动文件 `py_compile` 通过；`get_save_dir` / `unique_path` 抽出来跑了断言（相对+根目录、绝对模板、`-2`/`-3` 递增）全部通过。

已做的运行时校验（临时 venv，只装了 pydantic/confz/pendulum）：

| 检查 | 结果 |
| --- | --- |
| `Cfg()` 加载改过的 `config.yml` | `output_root = None`，其余字段不变 |
| 配置文件里写 `output_root: 'D:/JAV'` | `WindowsPath('D:/JAV')` |
| 命令行 `--osummarizer.path.output_root 'D:\other\place'` | 覆盖成功 |
| `get_output_root`：目录已存在 / 不存在自动建 / 不可用回退选择框 / 未配置走选择框 | 4 个分支全部符合预期 |

还没做的：完整跑一遍刮削（需要 `poetry install` 装齐 requests/cloudscraper/Pillow 等依赖，以及可用的网络/代理）。

## 6. 取舍与风险

- **元数据覆盖**：复用目录时 nfo/封面会重写。如需“绝不覆盖元数据”，把 `write_nfo` / 封面下载那几步加 `exists → skip` 即可，但那会导致旧封面旧信息一直不更新。
- **`-2` 后缀**：重跑同一部片会产生多个视频文件，媒体库里会出现重复条目。这是选择“不覆盖”的代价；只补元数据不想重下视频时，建议先删掉扫描目录里的源文件。
- **配置文件与代码要同步**：`output_root` 是新字段，旧版打包的 exe 不认它。用新源码跑或重新打包后再改 `config.yml`。
- **跨卷移动**：输出根目录与扫描目录不在同一个卷时，移动是复制+删除。如果是 SMB 映射/网络盘，行为一样，只是更慢。
- **跨盘 = 复制+删除，不是原子改名**：速度取决于影片大小和目标盘；中途断开会留下半成品文件，重跑会因同名生成 `-2`，建议先手动删掉半成品。
- **`hard_link` 必须保持 `false`**：实测跨盘硬链接报 `[WinError 17] 系统无法将文件移到不同的磁盘驱动器`。只有扫描目录与输出目录在同一分区时才能开。
- **不改动**：不同标题各自新建；番号匹配合并的逻辑没有加。

## 7. 跨盘输出实测

用 `.venv` 里的真实代码跑了 `Movie.rename_files`（源和目标在不同盘）：

| 场景 | 结果 |
| --- | --- |
| 跨盘移动 `hard_link=false` | 成功：文件到达目标盘，源文件删除，空的源目录被清理 |
| 同名文件再整理 | 成功：得到 `ABC-123-2.mp4`，原文件仍在 |
| 跨盘硬链接 `hard_link=true` | 失败：`[WinError 17] 系统无法将文件移到不同的磁盘驱动器` |
| 源文件与 cwd 不同盘 | 成功（补丁加了 `relpath` 兜底） |

顺带修了两个测试暴露的问题：

- `move_file` 现在返回**实际**写入路径，`new_paths` 记录的是 `-2` 之后的真实路径（之前记录的是原始期望路径，虽然本仓库里没人读它）；
- `os.path.relpath(src)` 在跨盘/联接目录场景会抛 `ValueError`，已加兜底，日志退化为绝对路径。

启动冒烟测试（真实依赖）：

```
Jav Scraper Package: 1.8.71
扫描影片文件...
→ 未找到影片文件（空目录，符合预期）
→ 配置的 output_root 目录被自动创建
```

## 8. 回滚

改动集中在 5 个文件：`config.yml`、`javsp/__main__.py`、`javsp/config.py`、
`javsp/datatype.py`、`javsp/func.py`。

```powershell
cd <仓库目录>
git diff                          # 复核
git checkout -- javsp config.yml  # 整体放弃（panel/ 与 javsp/log.py 是新增文件，删掉即可）
```

## 9. 日志与"非交互"修复

面板上点「开始整理」时传的是 `--oother.interactive false`，而 `config.yml` 里 `scanner.manual: yes`
会让程序进入"人工确认番号"流程。旧实现在非交互时直接 `exit(1)`，于是日志里只看到：

```
[1/15]  AVSA-354, 对应文件: hhd800.com@AVSA-354.mp4
缺少更正后的番号
[进程结束，退出码 1]
```

第一部影片就把整批任务结束了。现在的行为：

| 场景 | 行为 |
|---|---|
| 非交互（面板 / 重定向） | 跳过人工确认，`WARNING` 记录一条，逐部 `INFO` 打印将使用的番号，继续整理 |
| 交互（直接双击 bat / 命令行） | 与原来完全一致：逐部回车确认或输入更正番号 |

另外 v1.8 在 `core/config.py` 里配置过日志（控制台 + `JavSP.log` + `FileMove.log`），
改成 pydantic 配置后这段丢失了，导致 `logger.info/debug` 全部无输出——面板只能看到 `print` 的内容。
新增 `javsp/log.py` 按 v1.8 的行为补回：

- 控制台：默认 `INFO`，经 `TqdmOut` 写出，与 tqdm 进度条不打架；非终端（面板）时自动去掉 ANSI 颜色
- 文件：`JavSP.log`（`DEBUG`，含完整异常堆栈与异常参数；源码运行时在仓库根目录，打包后在 exe 同级）
- 文件：`FileMove.log`（`filemove` logger 专用，记录文件移动/重命名）
- 只记录 JavSP 自身的 logger，过滤 requests/urllib3 等依赖库噪音

可用环境变量：

| 变量 | 作用 |
|---|---|
| `JAVSP_LOG_LEVEL` | 控制台级别，默认 `INFO`，可设 `DEBUG` 看细节 |
| `JAVSP_LOG_FILE` | 日志文件路径；设成 `off` 可关闭文件日志 |

顺带修掉的三处（都是真跑一次才会暴露的）：

1. **面板按终端语义处理 `\r`**（`panel/panel.py`）：tqdm 在管道里一帧一行，若把 `\r` 当换行，
   面板会被几百行半截进度条刷满。现在先把 `\r\n` 归一成 `\n`，剩下的孤立 `\r` 才是"回到行首覆盖"，
   并用增量 UTF-8 解码避免跨块的半个汉字变成乱码。
2. **输出被重定向时关掉进度条**（`tqdm(..., disable=None)`）：面板/重定向场景不渲染进度条；
   下载函数在进度条被禁用时按实际耗时与文件大小补算速度，日志里的 `[00:01, 430.72 KiB/s]` 依然准确。
3. **移动成功后清理空目录失败不再算整部失败**（`javsp/datatype.py`）：原来 `os.rmdir(dir)` 在
   "扫描目录恰好是进程当前工作目录"时抛 `WinError 32`，导致**文件已经搬好、元数据也写好了，
   整部影片却被标记为"整理失败"**。现在只记一条 DEBUG。

结尾还有一行汇总：`本次共 15 部影片，成功 0 部，失败 15 部；失败原因见上方日志与 JavSP.log`，
退出码仍保持 0（与原版一致），所以**不要只看面板的"已完成"，要看汇总行和日志里的 ERROR**。

已验证：

| 检查 | 结果 |
|---|---|
| 空目录冒烟 | 控制台出现 `INFO 输出文件夹: ...`、`ERROR 未找到影片文件`，`JavSP.log` 生成且含 DEBUG 行 |
| `manual: yes` + `interactive false` + 2 部假影片 | 不再出现"缺少更正后的番号"，两部都跑完，结尾汇总 `成功 0 部，失败 2 部` |
| `setup_logging()` 重复调用 | 只加一次 handler，不会重复输出 |
| `JAVSP_LOG_FILE=off` | 只有控制台 handler |
| 面板实时日志 | 从面板启动的任务，`INFO/ERROR` 行实时回传，`panel.log` 同步落盘 |
| 真实单部端到端（CAWD-764，日本出口） | `movie.nfo`/`poster.jpg`/`fanart.jpg`/`extrafanart/*.png` 全部生成，影片移动到位，汇总 `全部整理完成` |
| 面板日志体积 | 同一部片，修前 164 行几乎全是空白+半截进度条，修后 26 行全是有效信息 |
| `\r` 折叠单测 | 9 段含 `\r`/`\r\n`/跨块 `\r`+`\n` 的输入 → 5 行，进度条只留最终状态 |

## 10. 怎么验证"到底成没成"

新增 `verify.py`，三层验证，越往下越接近真实效果：

```powershell
cd <仓库目录>

# 1) 静态 + 日志链路 + 非交互冒烟（不联网，几秒）
.\.venv\Scripts\python.exe verify.py

# 2) 真抓一部片，校验产物齐全、源文件被移走（约 30~60 秒）
.\.venv\Scripts\python.exe verify.py e2e

# 3) 再加一遍，验证"重跑同一部片只加 -2、不覆盖"
.\.venv\Scripts\python.exe verify.py e2e --twice

# 4) 审计整个输出目录：每个影片目录齐不齐 + 最近几次运行的成败统计
.\.venv\Scripts\python.exe verify.py audit "D:\JAV"

# 5) 开工前网络自检：代理通不通、出口是不是日本、站点能不能上
.\.venv\Scripts\python.exe verify.py netcheck
```

判据（不是"日志看起来正常"）：

| 层 | 明确判据 |
|---|---|
| quick | 90 项全 PASS；退出码 0 |
| e2e | 退出码 0、日志有"整理完成"且无"整理失败"、源文件消失、目录含 `视频 + movie.nfo + poster.jpg + fanart.jpg + extrafanart/*.png`、nfo 里 `uniqueid type="num"` 正确 |
| e2e --twice | 仍然只有 1 个影片目录，且同时存在 `CAWD-764.mp4` 与 `CAWD-764-2.mp4` |
| audit | 视频/nfo 必须 100%；poster/fanart 缺失会列出具体目录；剧照只报覆盖数（可选） |

验证脚本自己的运行日志写到临时文件，不会污染仓库里的 `JavSP.log`。

已知"验证不了"的部分：刮削出来的标题/演员是否正确只能抽样人工比对官网；Jellyfin/Emby 能否正确识别要靠媒体库实际扫描；长时间（几百部）的稳定性得靠真跑一轮看汇总。


