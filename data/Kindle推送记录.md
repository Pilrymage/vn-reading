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
