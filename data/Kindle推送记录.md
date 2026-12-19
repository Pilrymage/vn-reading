# 推送到 Kindle 的记录

> 由本轮实际执行生成。重跑：`tools/make_kindle_manifest.py` → `tools/push_kindle.ps1`。

## 〇、第二轮重推（2026-12-09）

12/5 推的是**无封面、无 CG 的纯文本版**（39 本 / 28.1 MiB）。12/9 这一轮重新出书
（加了封面，部分作品并入 Event CG），因此整批重推，覆盖设备上的旧文件。

| 项 | 第一轮（12/05） | 第二轮（12/09，当前） |
|---|---|---|
| 本数 | 39 | **52** |
| 体积 | 28.1 MiB | **373.1 MiB** |
| 封面 | 无 | 每本都有（`OEBPS/images/cover.jpg` + OPF `meta name="cover"`） |
| Event CG | 无 | 部分作品有（如 Chaos;Head 221 张 `ev_*.jpg`） |

执行与校验（全部实测，不是推断）：

1. `data/kindle_manifest.json` 于 12/09 10:43 重生成 → 52 本、373.1 MiB，52 条路径全部在盘。
2. 推送前先比对两端 sha256：设备上原有 39 个文件，**与清单 52 本无一相同**（内容全变了），
   所以没有"跳过"可省，52 本全推。
3. `tools/push_kindle.ps1` 跑完 **52/52 ok，失败 0**，日志 `data/kindle_push_20261209.log`，
   报告 `data/kindle_upload_report.json`。
4. 事后独立复核（不信推送脚本自己的结论）：设备侧 `find … sha256sum` 与清单逐条比对
   **52/52 一致**，设备 52 个 epub、`du -sh` 373.3M，与本地清单 373.05 MiB 相符。
   设备剩余空间 3.0 GiB（6.2G 总量，用了 51%）。
5. 本地 52 个文件的 zip 完整性另跑一遍（mimetype 首项、`application/epub+zip`、
   `testzip()` 全通过），**0 个坏包**。
6. 收尾只做了 `sync`，**没重启 framework**——第一轮踩过的 `volumd` 假死是设备休眠造成的，
   与推送无关，KOReader 走文件系统，不需要亚马逊扫描器重建索引。

按分类（本轮）：

| 目录 | 本数 | 大小 |
|---|---:|---:|
| JuQingXiang-ZhiMing（剧情向-知名） | 13 | 80.0 MiB |
| JuQingXiang-XiaoZhong（剧情向-小众） | 6 | 42.5 MiB |
| ZhongErXiang-ZhiMing（中二向-知名） | 9 | 53.3 MiB |
| ZhongErXiang-XiaoZhong（中二向-小众） | 2 | 48.5 MiB |
| LeiXiang-ZhiMing（泪向-知名） | 10 | 91.7 MiB |
| LeiXiang-XiaoZhong（泪向-小众） | 4 | 12.4 MiB |
| QiTa（其他） | 6 | 16.0 MiB |
| JingDian（经典） | 2 | 28.7 MiB |

> 下面第一轮的内容保留，作为对比与限制说明（ASCII 文件名、ssh+cat 传输这两条限制依然有效）。

## 〇·二、单本更新：月姬换成「攻略路线合订本」（2026-12-10）

12/10 中午用新版 `graph_compile.py --mode=walkthrough` 重编了月姬，设备上按用户选择
**只留新版**（不是并存）。

| 项 | 旧（已下架） | 新（设备上现在是这本） |
|---|---|---|
| 文件 | `Tsukihime-tree.epub` | `Tsukihime-walkthrough.epub` |
| dc:title | 月姬（完全树状图版）（tree） | 月姬（攻略路线合订本） |
| 大小 | 9,897,258 | **9,853,245** |
| spine 项 / 图片 | 177 / 172 | 136 / 172 |
| 构建时间 | 12/09 10:38 | **12/10 12:42** |
| sha256 | — | `78434bbe81c27560b2d0c9cba9f3c1e6eea1dfcd7d33c8bab09f815b8601808e` |

实测记录：

1. 推送前本机 zip 校验（mimetype 首项 / `application/epub+zip` / `testzip()`）通过；含封面、`nav.xhtml` 正常。
2. 传输 6.5 s（1.45 MB/s），设备端 `sha256sum` 与 `stat -c %s` 双项一致（9,853,245 字节）。
3. 先传后删：确认新文件落地并校验通过后，才 `rm Tsukihime-tree.epub`。原 tree 版在
   `F:\Galgame\Calibre\中二向-知名\059-Tsukihime-tree\Tsukihime-tree.epub` 仍有备份，未删除。
4. 清理 KOReader 死缓存：`/mnt/us/koreader/cache/cr3cache/Tsukihime-tree.epub.*.cr3`（5.3 MB）已删；
   **保留** `/mnt/us/koreader/docsettings/.../Tsukihime-tree.sdr`（24 KB，旧版阅读进度），
   万一以后重装 tree 版还能接上，要清就删这个目录。
5. 设备现状：52 个 epub / 373.3M / 剩 3.0 GiB，与第二轮规模相同（替换而非新增）。

> ⚠️ **清单会漂移**：`data/kindle_manifest.json` 是按 `中文审计.json` + 磁盘排序自动选的，
> 059 那行仍指向 **tree** 版（Calibre 库里没有 walkthrough 本）。也就是说下次
> `push_kindle.ps1` 全量重推会把设备上的月姬换回 tree 版。要长期保留新版，二选一：
> 把 `out\Tsukihime-walkthrough.epub` 收进 `F:\Galgame\Calibre\059-Tsukihime-walkthrough\`，
> 或改 `tools/make_kindle_manifest.py` 的选择规则。
>
> ✅ **2026-12-12 已修复**：选择规则改为「最新构建优先」，`out/` 也纳入候选，059/060 稳定指向
> walkthrough 版，详见下一节〇·四。

## 〇·三、单本更新：歌月十夜换成「完全攻略版」（2026-12-12）

同 059 的处理口径（用户明确要求「只留新版」，且当前是测试期，不追求全量重推）。

| 项 | 旧（已下架） | 新（设备上现在是这本） |
|---|---|---|
| 文件 | `Kagetsu Tohya-tree.epub` | `Kagetsu Tohya-walkthrough.epub` |
| dc:title | 歌月十夜（tree） | 歌月十夜（完全攻略版） |
| 大小 | 5,273,627 | **5,268,332** |
| spine 项 / 图片 | — | 72 / 102（含封面） |
| 构建时间 | 12/09 | **12/12 17:06** |
| sha256 | 旧 `2ba61866…` | `e7ffb4f91274172c0465dbc536e37550acafca81e0135c96078941cc9d00145b` |
| 数据源 | — | `data/nitro_records/KagetsuTohya-walkthrough.json`（20,946 条 / 43.0 万字 / 239 个选择支） |

实测记录：

1. 推送前 zip 校验通过（mimetype 首项、`application/epub+zip`、`testzip()`、含封面）。
2. 传输 3.9 s（1.28 MB/s），设备端 `sha256sum` 与 `stat -c %s` 双项一致（5,268,332 字节）。
3. 先传后删：新文件校验通过后才 `rm "Kagetsu Tohya-tree.epub"`；原件仍在
   `F:\Galgame\Calibre\中二向-知名\060-Kagetsu Tohya-tree\Kagetsu Tohya-tree.epub`。
4. 这台设备上没有这本书的 KOReader 缓存（`cr3cache/*.cr3` 与 `docsettings/*.sdr` 均不存在），无需清理。
5. 设备现状：52 个 epub / 373.3M / 剩 3.0 GiB（替换而非新增，总量不变）。

> ⚠️ 清单漂移提醒同样适用：`kindle_manifest.json` 里 060 仍指向 tree 版。现在设备上有
> **059 月姬** 与 **060 歌月十夜** 两本都是 walkthrough 版，下次全量重推会把两本都换回 tree 版。

## 〇·四、清单选择规则改造（2026-12-12）

目标：别再让 `-tree` 后缀偏好压过新编的书，改成按「最新构建」挑；059/060 要稳定落在 walkthrough 版。
改动只动 `tools/make_kindle_manifest.py`，推送脚本与清单字段保持向后兼容。

**新规则**

1. **候选池扩到两处**：`F:\Galgame\Calibre` 里 `NNN-*` 目录下的 epub，加上 `out/*.epub`。
   `out/` 的文件要靠 `data/nitro_records/<stem>.json` 反查归属（`file: story_graph:059-Tsukihime`，
   老记录退化为文件名数字前缀），没有记录认领的一律不候选。
2. **版本时间取 EPUB 自己的 `dcterms:modified`**（读 OPF，缺失才退回文件 mtime）。
   这样拷贝不改变年龄，重建会前移，比文件 mtime 可靠。
3. **同一批次内才用结构本兜底**：相差 ≤ `BATCH_WINDOW`（600 s）视为同批，
   批内优先 `-tree` / `-story`，其次更大的文件。单线切片（`-al`、`-arcueid-true` …）永远不选。
4. `story_graphs.sqlite` 的 `books.updated_at` 逐行写进清单的 `graph_updated_at` 供核对——
   这张表**一部作品只有一行**（图导入时间），没有「每版本编译时间」，所以它只能做旁证，不能排序版本。

**为什么需要第 3 条（实测教训）**：第一版实现直接「mtime 最新者胜」，结果 47 行退成平铺本
（总量 373 MiB → 69 MiB）——Calibre 里平铺本与 tree 本是同一批发布，写入时间只差 1 秒。
加批次窗口后，52 本里只有 059、060 变，其余 50 行与旧清单逐行相同。

**验收**

| 检查 | 结果 |
|---|---|
| 清单行数 / 体积 | 52 行，373.0 MiB（旧 373.05 MiB，替换而非增减） |
| 与改造前清单逐行 diff | 只有 **059**（`Tsukihime-tree` → `Tsukihime-walkthrough`）与 **060**（`Kagetsu Tohya-tree` → `KagetsuTohya-walkthrough`）两行变化 |
| 语义检查 | 两行 `source=out`、`built_at` 分别为 2026-12-11 19:15 / 2026-12-12 17:06 |
| 52 条路径 / 字节 / sha256 / mimetype | 全检 0 问题 |
| 幂等 | 连跑两次，「与上一版清单相同（无行变化）」 |
| `push_kindle.ps1 -DryRun` | 52 条路径正常解析，无报错 |
| 静态检查 | `ruff check` 通过 |

**顺带修掉的一个真问题**：`out\Tsukihime-walkthrough.epub` 在 12/11 19:15 被重建过
（9,859,651 字节 / sha `88b8e77f…`），而设备上还是 12/10 推的旧构建（9,853,245 / `78434bbe…`）。
已重推，双端 sha256 与字节数一致。060 的本地与设备本来同步（`e7ffb4f9…`）。

**遗留**：`graph_updated_at` 与 `built_at` 都按本地时间写；`books.updated_at` 语义是「图导入时间」，
若以后要真正的「每版本编译时间」，得让 `graph_compile.py --emit` 在记录里落一个 `compiled_at` 字段。

## 〇·五、单本更新：Ever17 换成「完全攻略版」＋ 选择规则二次修正（2026-12-14）

### 一、推送（用户当轮要求）

| 项 | 旧（已下架） | 新（设备上现在是这本） |
|---|---|---|
| 文件 | `Ever 17-tree.epub` | `Ever17-walkthrough.epub` |
| dc:title | Ever 17（树状重排） | Ever 17 -the out of infinity-（完全攻略版） |
| 大小 | 1,015,098 | **17,839,127** |
| spine / 图片 | — | 112 / 224（含封面） |
| 编译 | 12/08 16:22 | **12/14 15:49**（记录 `Ever17-walkthrough.json`） |
| sha256 | `6591003e…` | `0af44f311f6656034a72d02f09e4e8dc168a26f643ef79ad03318b34395d2335` |

实测：本机 zip 校验（mimetype 首项 / `application/epub+zip` / `testzip()`）通过；传输 10.9 s（1.56 MB/s），
设备端 `sha256sum` + `stat -c %s` 双项一致；随后删旧 tree 版（原件仍在
`F:\Galgame\Calibre\剧情向-知名\019-Ever 17-tree\`），设备上该书无 cr3 缓存、无 `.sdr`，无需清理。
设备现状 52 个 epub / 389.3M / 剩 3.0 GiB。

### 二、发现并修掉的回归：12/13 全库重发把「旧内容」洗成了「最新」

12/13 20:48 跑过一轮 `publish.py` 全库重发，**给每个 library EPUB 都盖了 12/13 的新时间戳**，
但内容是老记录编的。实测：

| 文件 | EPUB 内 `dcterms:modified` | 源记录 mtime | 差 |
|---|---|---|---|
| `059-Tsukihime-tree.epub` | 12-13 12:51 | 12-11 19:16 | +2 天 |
| `060-Kagetsu Tohya-tree.epub` | 12-13 12:51 | **12-08 13:52** | +5 天 |
| `019-Ever 17-tree.epub` | 12-13 12:48 | 12-08 16:22 | +5 天 |

而上一版规则是「EPUB 构建时间最新者胜」，于是 059/060 被判定为 tree 版最新——
一旦跑全量重推，会把设备上 12/10、12/12 两轮特意换成 walkthrough 的月姬与歌月十夜**悄悄换回 tree 版**。
这与 12/12 的验收要求（059/060 必须指向 walkthrough）直接冲突。

**修法**：版本时间改用**源记录 mtime**（真正的编译时间），EPUB 构建戳只在没有记录可对应时兜底；
同一批次（≤600 s）内按 `walkthrough > tree/story > flat` 排。清单新增 `variant` / `compiled_at` /
`time_basis` 三个字段，`name` 等旧字段不变，`push_kindle.ps1` 无需改动。

为什么批次内让 walkthrough 优先：同一张图两种排法，walkthrough 是「全路线按阅读顺序合订」
（059：112.3 万字 vs tree 110.5 万字），tree 只把同一批节点挂到章纲上。二者编译时间只差 90 秒，
用秒级排序决定读者拿哪一版是噪声，不是信号。

**验收**

| 检查 | 结果 |
|---|---|
| 019 | `Ever17-walkthrough.epub`（compiled 12-14 15:49，`source=out`） |
| 059 | `Tsukihime-walkthrough.epub`（compiled 12-11 19:15） |
| 060 | `KagetsuTohya-walkthrough.epub`（compiled 12-12 17:06） |
| 与「按构建戳」那一版清单 diff | **只有 059、060 两行被纠正回来**，其余 50 行不变 |
| 52 条路径 / 字节 / sha256 / mimetype | 全检 0 问题，合计 386.1 MiB |
| 静态检查 | `ruff check` 通过 |

### 三、顺手对齐的一处文件名

12/12 推送时设备上的文件叫 `Kagetsu Tohya-walkthrough.epub`（带空格），而记录 stem 是
`KagetsuTohya-walkthrough`，清单算出的是不带空格的名字——不清掉会让下次全量重推**多出一本重复文件**。
已在设备上把带空格的那份 `mv` 成 `KagetsuTohya-walkthrough.epub`，sha256 不变（`e7ffb4f9…`）。

### 四、还没做、但你应该知道的

现在清单里的 49 行指向 12/13 重发的 library 文件，设备上仍是 12/9 的旧构建，
所以「同名不同哈希」。抽查 `Eden-tree`：12/13 版正文 166,378 字，12/9 版 166,492 字，
相似度 0.9997 —— **不是纯元数据差异，正文有微调**（重发管道做了去重/排版整理）。
要不要把这 49 本也刷成 12/13 版，等你定；`push_kindle.ps1` 跑一遍即可，约 386 MiB。

> 提醒：清单里 `built_at` 仍是 EPUB 自身的时间戳，`compiled_at` 才是排序依据；
> 两者不一致恰恰是「重发过」的信号，排查时先看这一列。
## 〇·六、把「传一本书」变成一条命令：`tools/kindle-put.ps1`（2026-12-14）

「每次都得让 Agent 去传」这件事的根因不是 ssh，而是**设备上没有文件传输子系统**。实测：

| 远程二进制 | 结果 |
|---|---|
| `scp` | MISSING |
| `sftp` | MISSING |
| `rsync` | MISSING |
| `dd` / `base64` / `tar` | 有 |

设备跑的是 **dropbear**（`ps` 里只有 dropbear，没有 openssh 的 `/usr/libexec/sftp-server`），
只提供 shell。所以 `scp`、`sftp`、`rsync` 三条路全部不可用，唯一可靠的传输是 **ssh + cat 字节流**。

### 手动一条命令（不需要任何脚本）

```powershell
$f = 'D:\github\vn-reading\out\Ever17-walkthrough.epub'
Get-Content -LiteralPath $f -AsByteStream -Raw |
  ssh kindle "cat > '/mnt/us/documents/VisualNovel/JuQingXiang-ZhiMing/$([IO.Path]::GetFileName($f))'"
```

`Get-Content -AsByteStream -Raw` 是关键：用 `type`/`Get-Content` 默认会按文本解码，EPUB 会被破坏。

### 推荐：`tools\kindle-put.ps1`（薄封装，只有好处）

```powershell
cd D:\github\vn-reading
.\tools\kindle-put.ps1 out\Ever17-walkthrough.epub                      # 推断分类、推送、双端校验
.\tools\kindle-put.ps1 out\*walkthrough.epub                            # 多本
.\tools\kindle-put.ps1 out\X.epub -Category 泪向-知名 -Remove 'Ever 17-tree.epub'   # 换版时删旧
.\tools\kindle-put.ps1 out\X.epub -DryRun                               # 只看计划
```

比手写命令多做的四件事：

1. **分类自动推断**：先在文件路径里找 Calibre 分类目录名，再按文件名查 `data/kindle_manifest.json`，都没有才落 `QiTa`。
2. **双端校验**：写完在设备上 `sha256sum` + `stat -c %s`，两个都相等才算 ok，不符自动重试一次。
3. **拦非 ASCII 文件名**：`/mnt/us` 是 `fuse.fsp`（底层 vfat，`iocharset=iso8859-1`），中文名实测被写成 `????-??.epub`（`0x3f`），脚本在推送前就报错，不让坏名字落盘。
4. **`-Remove` 一并清 KOReader 残留**：`cr3cache/<name>.*.cr3` 与 `docsettings/.../<name>.sdr` 一起删，避免删了书还占空间、留着旧阅读进度。

实测：`Ever17-walkthrough.epub` 17.01 MB / 10.9 s / 1.56 MB/s；`test-hana.epub` 0.23 MB 端到端 ok；
多文件 dry-run、`-Remove` 删旧版、非 ASCII 拒绝三条路径均按预期工作。

## 一、推了什么

**39 本熟肉 EPUB**，共 28.1 MiB，全部通过 sha256 双端比对（39/39 ok）。

口径：`data/中文审计.json` 里 `tag=熟肉` 的记录，按行号取「该作品最好的那一版」——
有结构本（`-tree` / `-story`）就取结构本，没有就取平铺本；
Demonbane 的 al/le/ru 三条单线、月姬的五条单线属于同一部作品的分支切片，
不是该作全文，**没有**单独推送（要读单线再说，见第五节）。

| 目录 | 本数 | 大小 |
|---|---:|---:|
| JuQingXiang-ZhiMing（剧情向-知名） | 10 | 9.0 MiB |
| JuQingXiang-XiaoZhong（剧情向-小众） | 4 | 3.6 MiB |
| ZhongErXiang-ZhiMing（中二向-知名） | 7 | 4.9 MiB |
| ZhongErXiang-XiaoZhong（中二向-小众） | 2 | 1.2 MiB |
| LeiXiang-ZhiMing（泪向-知名） | 7 | 4.5 MiB |
| LeiXiang-XiaoZhong（泪向-小众） | 2 | 1.6 MiB |
| QiTa（其他） | 5 | 2.5 MiB |
| JingDian（经典） | 2 | 0.8 MiB |

## 二、落在哪

```
/mnt/us/documents/VisualNovel/<分类拼音>/<书名>-tree.epub
```

设备开机后在书库里出现在 **VisualNovel** 这个合集/文件夹下，按分类分 8 个子目录。

## 三、两个绕不过去的限制（已实测）

1. **文件名只能是 ASCII**。Kindle 的用户存储是 vfat，挂载参数是
   `iocharset=iso8859-1`（`/dev/loop/0 on /mnt/base-us type vfat ... codepage=437,iocharset=iso8859-1`），
   直接往 `/mnt/base-us` 写中文目录名，得到的实际文件名是 `??`。
   所以目录与文件名走拼音，**中文书名在 EPUB 的 `dc:title` 里**，书库列表显示的是中文书名。
2. **设备没有 scp/sftp**。传输用 `ssh + cat` 字节流（已验证 sha256 一致），
   不能 `scp -r`；也没有 rsync。

## 四、怎么在设备上找到这批书

**走 KOReader 的文件浏览器，不是亚马逊书库。** 实测 `/var/local/cc.db` 里：

```
select p_type, count(*) ... -> pdf 89 条, epub 0 条
```

设备上原有 527 本 EPUB、89 个 PDF，亚马逊书库只索引了 PDF。也就是说这台机器读 EPUB
本来就是 KOReader 这条路径（`statistics.sqlite3` 里有 97 本中文书的阅读记录，书名是中文）。
路径：KOReader → 文件浏览器 → `documents/VisualNovel/<分类拼音>/`。

推送后为了保险还是执行了 `restart framework`。踩到一个坑：`scanner` 起来后一直报

```
E lipc:pto:timeout=10000, property=userstoreIsAvailable, publisher=com.lab126.volumd
```

原因是 `volumd` 进程处于 `State: T (stopped)`（设备休眠时被挂起）。
`lipc-set-prop com.lab126.powerd wakeUp 1` 唤醒设备 + `kill -CONT <volumd pid>` 之后恢复正常，
`scanner -m 1` 跑完 `fullScanFinish`。**这不是推送造成的**，是设备休眠态的正常现象。

## 五、没推的和待定的

| 项 | 原因 |
|---|---|
| Demonbane-al/le/ru、Tsukihime 五条单线（共 10 本） | 同一作品的分支切片，避免和合订本重复占位 |
| 069-9 Nine | 只有日文原文（中文在 Enigma 壳内），不算熟肉全文 |
| 平铺本（每作另有一版） | 与结构本内容重复，留作查证用 |
| 020 / 061 / 085 | 尚未出书 |

要补推单线本或平铺本，改 `tools/make_kindle_manifest.py` 的 `SLICE` 选择规则后重跑两个脚本即可。

## 六、两个小提醒

- **第一轮那 39 本都没有封面**（EPUB 里没有 cover 项）。**第二轮已修复**：12/09 重推的
  52 本每本都带 `cover.jpg` 与 OPF cover 项，KOReader 里会显示封面缩略图。
- 校验时用 PowerShell 的哈希表对比会踩大小写坑：`Narcissu-tree.epub`（98 号）
  与 `narcissu-tree.epub`（98001 号）只差首字母，默认 Hashtable 视作同一个键。
  用 `StringComparer::Ordinal` 复核后 39/39 全对，两端总字节数都是 29,512,151。
