# 024-Himawari（ひまわり -Pebble in the sky- / 向日葵：天空鹅卵石）剧情结构

> 对象：`data\nitro_records\024-Himawari.json`（平铺，53,809 段 / 821,468 字，来源 `update02.int`，464 个 `.cst`，GBK）
> 产出：`data\nitro_records\024-Himawari-tree.json`（**新文件**，原记录未改动）
> 规范：`data\树状编书规范.md`　脚本：`tools\build_himawari_tree.py`　证据：`data\engine_trials\struct_hw.json`
> 探针：`tools\build_himawari_probe.py`（记录概况）、`build_himawari_scenes.py`（逐 `.cst` 表）、`build_himawari_show.py`（按章抽样）、`build_himawari_walk.py`（攻略转文本）

## 一、结论：树长这样

```
024-Himawari（7 部 / 53,809 段 / 821,468 字 / 105 section）
│
├─ 第一部　共通线「1st Episode」 …… CO_01–CO_16      14,821 段 / 206,257 字  16 章
├─ 第二部　大吾篇（Restart／2nd Episode） PA_00–PA_17 15,827 段 / 225,343 字  18 章
├─ 第三部　アクア线 ……………… AQ_01–AQ_08        9,501 段 / 139,619 字   8 章
├─ 第四部　アリエス结末「摘出」 …… AR_01              633 段 /   9,411 字   1 章
├─ 第五部　明香线 ………………… AK_01–AK_08        6,967 段 /  99,360 字   8 章
├─ 第六部　葵篇（36 话短篇） ……… AO_01–AO_36          828 段 /  10,592 字  36 章
└─ 第七部　附赠剧本（STORY 菜单） … EX_99–EX_CM        5,232 段 / 130,886 字  4 组
```

部次按**游戏自带攻略的路线顺序**排，不按文件名字母序：原记录的分组是
`AK → AO → AQ → AR → CO → EX → PA`，那正是 KIF 条目名（＝文件名）的字母序，与游戏顺序无关。

## 二、每层段数

| 部 | 文件前缀 | 章 | 段 | 字 | 主要说话人（句） |
|---|---|---|---|---|---|
| 一 共通线 | `CO` | 16 | 14,821 | 206,257 | 阳一 2721／Aries 1515／银河 960／Aqua 946／明香 914 |
| 二 大吾篇（Restart） | `PA` | 18 | 15,827 | 225,343 | Aqua 2835／大吾 2040／Aries 699／宗一郎 601／Aoi 520／明香里 413 |
| 三 アクア线 | `AQ` | 8 | 9,501 | 139,619 | Aqua 2105／阳一 1900／Aries 515／银河 408 |
| 四 アリエス结末「摘出」 | `AR` | 1 | 633 | 9,411 | Aries 184／阳一 104 |
| 五 明香线 | `AK` | 8 | 6,967 | 99,360 | 阳一 1431／明香 855／明 474／银河 313／秋樱 40 |
| 六 葵篇 | `AO` | 36 | 828 | 10,592 | 阳一 367／葵 280／宗一郎 29 |
| 七 附赠剧本 | `EX` | 4 组（50 文件，43 有正文） | 5,232 | 130,886 | 全组仅 5 段带名字（大吾 2／明 1／Aqua 1／Aries 1） |
| **合计** | | **91 章** | **53,809** | **821,468** | |

`EX` 内部再分四组：序「完成报告」`EX_99`（5 段）／Ａ组 `EX_A0–EX_A5`（2,166 段／56,164 字，
島崎与红叶、宫浦天文部，收在「 to be continued to himawari．．．」）／Ｂ组 `EX_B0–EX_B6`
（2,703 段／68,532 字，岩鞠岛密室，島崎道之）／Ｃ组 `EX_CA–EX_CM`（358 段／6,124 字，
「１５７，６８０，０００」倒数的 13 段短篇）。

## 三、判定依据（可复现，不是猜的）

### 3.1 原记录是「文件清单」，不是结构

```
024-Himawari.json　part 7 个：AK 章／AO 章／AQ 章／AR 章／CO 章／EX 章／PA 章
　　　　　　　　　section 86 个：全是 AK_02 / AO_01 / … 这样的文件名
```
`extract_cs2.py` 的 `scene_key()` 取文件名前缀（`AK_01_L_S01A.cst` → `AK`）、`is_chapter_head()`
只认 `PREFIX_NN.cst`，所以 part 名是两字母代码，部次是 KIF 条目顺序。KIF 条目表按名字排序
（`AK_00 < AO_00 < AQ_00 < … < CO_00 < …`），因此**平铺本的部次 = 字母序**。

### 3.2 每个前缀是什么：说话人分布 + 正文线索

| 前缀 | 判定 | 依据 |
|---|---|---|
| `CO` | 共通线（1st Episode） | 块内含 `CO_01_OP00_END/OP00_SKIPOK`（开场动画及其后续脚本）；`CO_15` 开头即「２０５０年，初夏」；五位女主全部在场，是唯一人人必经的一段 |
| `PA` | 大吾篇（Restart／2nd Episode） | 大吾 2,040 句为全篇最多；`PA_17` 收在「我是星乃明香里」；攻略把此线结末记作 ≪星乃明香里≫END |
| `AQ` | アクア线 | Aqua 2,105 句／阳一 1,900 句占绝对多数；`AQ_07_STAFF_END`、`AQ_08_NOSRSET` 说明它是独立收尾的线 |
| `AR` | アリエス结末「摘出」 | 只有 `AR_01`，正文末行自带「ＥＮＤ『摘出』」；与攻略「從SAVE 19 开始 → 放开Aries → ≪摘出≫END」逐字对应 |
| `AK` | 明香线 | 明香 855 句、「明」474 句；`AK_08` 是「秋樱／向日葵」的短 epilogue（「——我不会输给你的，阳哥哥」） |
| `AO` | 葵篇 36 话 | 每话仅 3–53 句，说话人 阳一 367／葵 280；`AO_36` 收在「――离开了向日葵盛开的山丘――」 |
| `EX` | 附赠剧本 | 三组互不相干的短篇 + 5 句「完成报告」，无主线的连续叙事；攻略的 STORY 菜单（Another Side こもれび／かげろう、2048-2050、Tips）正好是三组 |

### 3.3 路线顺序来自游戏自带的攻略，不是外部猜的

`补丁＆附件\ひまわり -Pebble in the sky- PC版 攻略.mhtml`（同目录 `中文攻略.html` 为同源中文版）：

```
攻略順が決まっているので注意。 アリエス⇒Restart⇒アクア⇒西園寺 明香 の順にクリアしてください。
キャラ名以外のENDはBADENDなので回収しながら進めるといいかと。
```

即：**アリエス（1st Episode）→ Restart（大吾篇）→ アクア → 西園寺明香**，其余角色名以外的 END
都是 BAD END。本编的部次即按此顺序：`CO → PA → AQ → AR → AK → AO → EX`
（`AR` 是アクア链上 SAVE 19 的分支结末，故紧接 `AQ`）。

### 3.4 章节单位 = 章节文件本身

`PREFIX_NN.cst`（如 `CO_09.cst`）是章节脚本，`PREFIX_NN_L_S*`／`PREFIX_NN_PREFIX_NN_L_*`
是它调用的章内片段，`*_END`／`*_SKIPOK`／`*_NOCHANGE` 是影片/结局后的回收脚本。
本编一条 `section` 覆盖该章的**全部文件**（含片段），并标注「段数／字数／主名／文件数」。
88 个章节文件里 `AK_01`、`CO_16` 无正文，故实际出 91 条章级 section（`EX` 按组成）。

### 3.5 正文与编码

`update02.int` 是**未加密**的 KIF（汉化补丁自带）：`scene.int` 同样是 464 个条目，但载荷与条目名都被
加密打乱，`update02.int` 是这批场景的明文替换 + 71 个 `hg3` + 50 个 `fes` + `LoopPoint.txt`。
正文 GBK。抽取走 `extract_cs2.py` 的 `parse_cst/scene_records`。

## 四、存疑处（判不准的都列在这里，没有替它编）

1. **「アリィ」查无此名**。任务书提到附录「アリィ」，但本作正文、`language.txt`（`$0000-0001$` 式
   引擎字符串表）、日文攻略全文里 `アリィ/アリイ/Ari` 均 0 命中（正文 kana 数为 0，不可能漏检日文名）。
   `EX` 组已按「附赠剧本」立部；若「アリィ」指某段附录，请给出处，我再拆。
2. **`AO`＝葵篇 / 36 话＝「一鳴〜三十六鳴」是推断**。数目 36 与攻略「①鳴〜㊱鳴全部看完解锁㊲鳴」
   恰好一致，`AO_36` 又收在「向日葵盛开的山丘」，但我没有解锁条件表可证。若实为 Tips 条目，
   则该部应改称「Tips 三十六鸣」。
3. **`EX` 组说话人几乎全丢**：5,232 段里只有 5 段有 `speaker`（都来自 `EX_99`）。`EX_A*/B*/C*`
   的 CST 里没有 `0x21`（name）串，或名字用了别的编码；我**没有**按上下文猜人名补进去。
4. **`AK_08` 的归属**：它是「秋樱」「向日葵」两个新角色的预告（「游戏，已经开始了」），
   放在明香线末尾是因为它在 `AK` 组里且紧跟 `AK_07`；它也可能是续作/外传的钩子，宜单列附录。
5. **BAD END 未单独立部**：各部里的 `*_KAISOU_END`／`*_NO_KAISOU_END`／`*_YOKOKU_END`／
   `*_ED00_END` 是 13+ 个 BAD END 的落地脚本，它们夹在章内片段之间，未拆成独立的「结局回收」部。
6. **部内仍是字母序**：一个章内 `AK_05` → `AK_05_AK_05_L_S01A` → `AK_05_KAISOU_END` →
   `AK_05_L_S01` → `AK_05_L_S03`，子场景印在父场景之前。CST 里没有 command 串
   （`parse_cst` 只见到 `0x20/0x21/0x30/0xF0/0xF1`，`0x30` 在本作未出现），
   **无法复原真实调用顺序**，故只做部级重排，章内不动（动了就是猜）。
7. **重复正文行 4,477 条**（涉及 951 种，最多的是「「……」」801 次、「「…………」」582 次）。
   多为无声台词，也含 `*_END` 与 `*_SKIPOK` 成对文件的同文。按规范「只报告不删」。
8. **平铺本只有 `update02.int`**：`update00/01.int`、`fes.int` 里的内容未纳入（原记录如此）。
   `keyword5_kmclr.cst`／`keyword6_kgclr.cst` 指向 KM/KG 两条线，但本包 464 个 `.cst` 里没有对应正文，
   故本记录不含 KM/KG 两条线。

## 五、守恒与 CI（实测输出）

```
flat: 53902 条（正文 53809）/ 部 7 / section 86     正文字数 821468
archive rebuild == flat body: True（464 个 .cst，277 个有正文）
分部顺序: CO → PA → AQ → AR → AK → AO → EX（原 AK → AO → AQ → AR → CO → EX → PA）

正文段 53809（原 53809）  字 821468（原 821468）
  正文多重集一致: True   字数相等: True   块内顺序不变: True
  新记录: part 7 / section 105
写盘后复核：正文 53809 段 / 821468 字  守恒=True
```

```
python tools\ci_text.py 024

书                                                  段         字  语言占比
--------------------------------------------------------------------------------------------
✓ 024-Himawari-tree                            53921    827617  中87% 日0% 符号13% 英0%
✓ 024-Himawari                                 53902    821926  中87% 日0% 符号13% 英0%

2/2 无硬错误
```

（`-tree` 的 827,617 字含 7 条 part + 105 条 section 的结构文字 6,149 字；
**正文字数**口径见上表，与原记录差 **0**。平铺本的 821,926 也含它自己的 7+86 条结构文字。）

## 六、文件与复现

| 文件 | 说明 |
|---|---|
| `data\nitro_records\024-Himawari-tree.json` | **树状重排本**（7 部 / 91 章 / 53,809 段 / 821,468 字 / 105 section） |
| `data\nitro_records\024-Himawari.json` | 原平铺本，**未改动** |
| `data\engine_trials\struct_hw.json` | 证据：逐 `.cst` 表（464 行）、块/章统计、部次置换、攻略原文引用、守恒数据 |
| `tools\build_himawari_tree.py` | 重排 + 守恒校验 + 写书（`--check` / `--write`） |
| `tools\build_himawari_scenes.py` | 逐 `.cst` 段落/字数/说话人/首末行 |
| `tools\build_himawari_show.py` | 按部/章抽样阅读（`--speakers` 看每章主名） |
| `tools\build_himawari_walk.py` / `build_himawari_walk2.py` | 攻略 mhtml/html → 文本（`data\engine_trials\_hw_walk*.txt`） |

```powershell
$env:PYTHONIOENCODING='utf-8'
python tools\build_himawari_tree.py --check    # 只校验：重建映射 + 守恒 + 分部顺序
python tools\build_himawari_tree.py --write    # 写 -tree 与 struct_hw.json
python tools\build_island_tree.py --write      # 另一部（025-Island），见 剧情结构_Island.md
```
