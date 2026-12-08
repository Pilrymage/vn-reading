# 推送到 Kindle 的记录

> 由本轮实际执行生成。重跑：`tools/make_kindle_manifest.py` → `tools/push_kindle.ps1`。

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

- **39 本都没有封面**（EPUB 里没有 cover 项）。KOReader 里会显示成纯文字条目，不影响阅读。
  要配封面得回 `tools/make_epub.py` 加 cover 页，属于下一轮的事。
- 校验时用 PowerShell 的哈希表对比会踩大小写坑：`Narcissu-tree.epub`（98 号）
  与 `narcissu-tree.epub`（98001 号）只差首字母，默认 Hashtable 视作同一个键。
  用 `StringComparer::Ordinal` 复核后 39/39 全对，两端总字节数都是 29,512,151。
