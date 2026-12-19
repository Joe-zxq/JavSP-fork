![JavSP](./image/JavSP.svg)

# JavSP-fork

> 本仓库是 [Yuukiy/JavSP](https://github.com/Yuukiy/JavSP) 的本地分支（fork），基线 commit `c4cfe61`。
> 原项目 **Jav Scraper Package（JavSP）** 由 Yuukiy 开发，采用 GPL-3.0 + Anti-996 许可，`LICENSE` 原样保留。
> 上游自 2025-02 起无提交；本分支的改动见 [本仓库新增](#本仓库新增) 与 [docs/](docs/README.md)。

**汇总多站点数据的 AV 元数据刮削器**

提取影片文件名中的番号信息，自动抓取并汇总多个站点数据的 AV 元数据，按照指定的规则分类整理影片文件，并创建供 Emby、Jellyfin、Kodi 等软件使用的元数据文件。

**WebUI**: 上游项目明确表示不做 UI（[issue #148](https://github.com/Yuukiy/JavSP/issues/148)）。本仓库在此基础上加了一个**本地面板**（`panel/`，浏览器打开 `127.0.0.1:8765`），只用于本机操作：开始/停止整理、看实时日志和进度、库健康检查与修复、补刮削。它不改变命令行用法，也不需要联网部署。

**i18n**: 本项目目前仅支持中文。

[![License](https://img.shields.io/badge/license-GPL--3.0%20%2B%20Anti--996-blue.svg)](./LICENSE)
![Python 3.10](https://img.shields.io/badge/python-3.10-green.svg)
[![996.icu](https://img.shields.io/badge/link-996.icu-red.svg)](https://996.icu)

## 功能特点

上游 [JavSP](https://github.com/Yuukiy/JavSP) 的基础能力：

- [x] 自动识别影片番号
- [x] 支持处理影片分片
- [x] 汇总多个站点的数据生成NFO数据文件
- [x] 每天自动对站点抓取器进行测试
- [x] 多线程并行抓取
- [x] 下载高清封面
- [x] 基于AI人体分析裁剪素人等非常规封面的海报
- [x] 自动检查和更新新版本
- [x] 翻译标题和剧情简介

### 本仓库新增

- [x] 多进程并行整理（按片名哈希分片，进程间零共享）
- [x] 可选的输出根目录；同名影片自动另起 `-2` 目录，不覆盖已有文件
- [x] 保留文件名里的 `-U`/`-C`/`-UC` 标记，写进 nfo tag
- [x] 同番号多版本整理到同一影片目录（Jellyfin 可切换版本）
- [x] 本地面板：实时日志、进度/ETA、运行报告与历史记录、库健康检查与一键修复、补刮削
- [x] 日志治理：每轮归档到 `logs/`（保留最近 20 轮）；分片日志行带 `[#N]` 标记；文件默认 INFO
- [x] 爬虫修复：avwiki 解析器重写、javbus 通过验证页、javmenu 适配改版；javdb 451 归为站点封锁
- [x] MetaTube 可选源（自建 metatube-server；未启动时静默跳过）
- [x] `verify.py` 改动验证（90 项，含 e2e / audit / netcheck）

上游未做、本 fork 也没做：

- [ ] 匹配本地字幕
- [ ] 使用小缩略图创建文件夹封面
- [ ] 保持不同站点间 genre 分类的统一
- [ ] 不同的运行模式（抓取数据+整理，仅抓取数据）
- [ ] 可选：所有站点均抓取失败时由人工介入

## 安装与运行

需要 Python 3.10–3.12。依赖与虚拟环境沿用上游方式（`.venv` 或 `poetry install`）。

### 本分支

```powershell
# 本地面板（浏览器打开 http://127.0.0.1:8765）
.\.venv\Scripts\python.exe panel\panel.py

# 命令行整理
.\.venv\Scripts\python.exe -m javsp
.\.venv\Scripts\python.exe -m javsp -h     # 查看参数
```

Windows 下也可以双击 `panel\start-panel.bat`（面板）或 `panel\run-javsp.bat`（整理）。
这两个脚本会自动定位脚本所在目录的上一级作为仓库根目录，并使用其中的 `.venv`（找不到时回退到 PATH 里的 `python`），克隆到任意路径都可以直接用。

### 上游资料

- [安装并运行JavSP](https://github.com/Yuukiy/JavSP/wiki/%E5%AE%89%E8%A3%85%E5%B9%B6%E8%BF%90%E8%A1%8CJavSP)（上游 Wiki）
- [JavSP Wiki](https://github.com/Yuukiy/JavSP/wiki)（更详细的使用说明）

## 使用

软件开箱即用。如果想让软件更符合你的使用需求，也许你需要更改配置文件：

> 以任意文本编辑器打开 ```config.yml```，根据各个配置项的说明选择你需要的配置即可。

此外软件也支持从命令行指定运行参数（命令行参数的优先级高于配置文件）。运行 `python -m javsp -h` 查看支持的参数列表。

所有配置项也都支持用 `JAVSP_` 环境变量覆盖（嵌套项用点号分隔），优先级高于 `config.yml`。例如本机使用代理时，不必改动公共配置文件：

```powershell
${env:JAVSP_NETWORK.PROXY_SERVER} = 'http://127.0.0.1:7897'
```

（PowerShell 中环境变量名含点号时需要用 `${env:...}` 这种写法；cmd 下则是 `set "JAVSP_NETWORK.PROXY_SERVER=http://127.0.0.1:7897"`。）

`config.yml` 默认 `proxy_server: null`（不使用固定代理），按需设置环境变量即可。

## 迁移

功能修改日志：[ChangeLog](./CHANGELOG.md)（上游维护；本 fork 的变更见 `git log` 与 [docs/](docs/README.md)）。

如果你之前使用的是 config.ini，请重新配置 JavSP，或者通过[这个脚本](./tools/config_migration.py)来将其迁移到最新的 config.yml。

## 问题反馈

本项目是个人维护的 fork，上游已长期无维护。本分支相关的问题请在本仓库的 Issues 中提出；如果是上游原有功能的问题，可先看上游 [issue 区](https://github.com/Yuukiy/JavSP/issues) 是否已有类似问题。

## 参与贡献

个人维护的 fork，不接收 PR；欢迎通过 Issues 反馈，或自行 fork 修改。

## 许可

本 fork 基于 [Yuukiy/JavSP](https://github.com/Yuukiy/JavSP)（基线 `c4cfe61`），同样以 GPL-3.0 License 与 [Anti 996 License](https://github.com/996icu/996.ICU/blob/master/LICENSE_CN) 发布。
原项目版权归 Yuukiy 所有，[LICENSE](./LICENSE) 原样保留、未作修改；本 fork 自身的改动沿用相同许可。

原项目的许可说明（原样保留）：

此项目的所有权利与许可受 GPL-3.0 License 与 [Anti 996 License](https://github.com/996icu/996.ICU/blob/master/LICENSE_CN) 共同限制。此外，如果你使用此项目，表明你还额外接受以下条款：

- 本软件仅供学习 Python 和技术交流使用

- 请勿在微博、微信等墙内的公共社交平台上宣传此项目

- 用户在使用本软件时，请遵守当地法律法规

- 禁止将本软件用于商业用途
