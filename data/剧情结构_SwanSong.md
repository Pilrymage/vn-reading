# 剧情结构：092-Swan Song（幕 × 場 × 脚本）

> 成品：`data/nitro_records/092-Swan Song-story.json`（新文件；平铺原记录 `092-Swan Song.json` 未动）
> 生成器：`tools/build_swan_story.py`；探测/校验：`tools/build_swan_probe.py`
> 版本：2026-11-29

## 0. 一句话

**平铺本是按文件名字母序拼起来的，不是故事顺序。** `data.xp3` 里 154 个 `scenario/*.ks`
被 `engine_kirikiri_ks` 逐个解析后按**路径字母序**串成一本，所以书是从 `scenario/$~ssa037.ks`
开始，接着 `endinga.ks`、`endingb.ks`、`ssa001.ks`……读到的是「结局 → 序章」。

真正的顺序写在**剧本主表 `scenario/scr.ks`** 里：它用 `;□PROLOGO` / `;□ATTO PRIMO SCENA1` /
`;□ATTO SECONDO …` / `;□Intermezzo` / `;□ATTO TERZO …` / `;□ATTO QUARTO …` / `;□EPILOGO` 分段，
每段一个 `[chapter no="N"]`，段内 `[call storage="ssa001.ks"]` 逐个调用脚本；`*ROOT2` 之后是
第二路线（妙子视点，`ssb001…ssb008`）。而每个 `.ks` 开头都有一行**分镜注释**，写着地点和昼夜：
`;//CONTE0006　体育館内部（夜、照明なし）`。于是：

- `part` = **幕**：PROLOGO / ATTO PRIMO / ATTO SECONDO / Intermezzo / ATTO TERZO / ATTO QUARTO /
  EPILOGO / 第二の道（ROOT2）/ 附録
- `section` = **場**：一个 `[chapter no="N"]` 块，即 SCENA n
- `section` = **脚本**：一个 `.ks`，标题用它自己的分镜注释（地点＋昼/夜/朝）

正文一字未删：**12,653 段 / 556,325 字，差 0**（`(kind, text)` 多重集逐条相同）。

## 1. 结构图

```
第一幕  PROLOGO               578 段  25,826 字   （1 場・4 脚本）
    ▸ ssa001 イメージ・雪の空（夜）／ssa002 竹 sw_011／ssa003 竹 sw_012／ssa004 上 seopt
第二幕  ATTO PRIMO          1,568 段  59,656 字   4 場 17 脚本
    SCENA1 (ch2) 450/15,810   雪の空（昼）→雪の空（昼・風雪）→礼拝堂（夜）
    SCENA2 (ch3) 330/12,524   雪の空（昼）→晩餐→礼拝堂（夜）
    SCENA3 (ch4) 419/14,268   礼拝堂（昼）→【田能村】/雪の空（A/B 分支）→病気の柚香→黒→黒
    SCENA4 (ch5) 369/17,054   黒→礼拝堂（朝）→【雲雀】A/B→警官たちの廃ビル
第三幕  ATTO SECONDO        3,116 段 135,501 字   7 場 39 脚本
    SCENA1 (ch6) 691/23,116  SCENA2 (ch7) 440/16,654  SCENA3 (ch8) 263/11,242
    SCENA4 (ch9) 439/17,511  SCENA5 (ch10) 425/24,884  SCENA6 (ch11) 354/15,040
    SCENA7 (ch12) 504/27,054
第四幕  Intermezzo            109 段   4,991 字   （1 場・3 脚本；ssa049/ssa050a/ssa051）
第五幕  ATTO TERZO          3,882 段 176,483 字  15 場 37 脚本
    SCENA1..12 (ch13-23, ch49) + 特殊章 The Grand Inquisitor (ch39) 夹在 SCENA10 中间
第六幕  ATTO QUARTO         2,134 段  98,355 字  15 場 33 脚本
    SCENA1..13 (ch24-36) + A world which can be seen (ch41) + THE REVELATION (ch43)
第七幕  EPILOGO               232 段  11,566 字   3 場 5 脚本
    EPILOGO (ch38) → A goal for the final (ch44) → EPILOGO（ssa108b/c + endinga）
第八幕  第二の道（ROOT2）      870 段  34,098 字   7 場 9 脚本
    序（*ROOT2 → ssb001）→ ATTO QUARTO SCENA2..6 (ch25,51,52,53) → EPILOGO（ssb008 + endingb）
附録    未被主表调用的脚本      164 段   9,849 字   3 脚本
    $~ssa037.ks 51/4,032 ・ ssa101aa.ks 111/5,691 ・ ssb002b.ks 2/126
```

合计 **12,653 段 / 556,325 字**（附録的 164 段也在这 12,653 之内）。

各「場」的段/字：

| 幕 | 場 | 段 | 字 |
|---|---|---:|---:|
| 二 | ATTO PRIMO SCENA1 | 450 | 15,810 |
| 二 | ATTO PRIMO SCENA2 | 330 | 12,524 |
| 二 | ATTO PRIMO SCENA3 | 419 | 14,268 |
| 二 | ATTO PRIMO SCENA4 | 369 | 17,054 |
| 三 | ATTO SECONDO SCENA1 | 691 | 23,116 |
| 三 | ATTO SECONDO SCENA2 | 440 | 16,654 |
| 三 | ATTO SECONDO SCENA3 | 263 | 11,242 |
| 三 | ATTO SECONDO SCENA4 | 439 | 17,511 |
| 三 | ATTO SECONDO SCENA5 | 425 | 24,884 |
| 三 | ATTO SECONDO SCENA6 | 354 | 15,040 |
| 三 | ATTO SECONDO SCENA7 | 504 | 27,054 |
| 五 | ATTO TERZO SCENA1 | 477 | 20,917 |
| 五 | ATTO TERZO SCENA2 | 437 | 16,814 |
| 五 | ATTO TERZO SCENA3 | 147 | 6,276 |
| 五 | ATTO TERZO SCENA4 | 424 | 14,625 |
| 五 | ATTO TERZO SCENA5 | 392 | 19,615 |
| 五 | ATTO TERZO SCENA6 | 421 | 18,799 |
| 五 | ATTO TERZO SCENA7 | 251 | 15,675 |
| 五 | ATTO TERZO SCENA8 | 485 | 19,935 |
| 五 | ATTO TERZO SCENA9（ssa075c/075a，BAD 分支） | 270 | 9,718 |
| 五 | ATTO TERZO SCENA9（ssa076/077/078，正篇） | 217 | 11,839 |
| 五 | ATTO TERZO SCENA10（ssa079） | 7 | 568 |
| 五 | The Grand Inquisitor (ch39) | 49 | 2,678 |
| 五 | ATTO TERZO SCENA10（ssa079b） | 13 | 707 |
| 五 | ATTO TERZO SCENA11 | 196 | 13,056 |
| 五 | ATTO TERZO SCENA12 (ch49) | 96 | 5,261 |
| 六 | ATTO QUARTO SCENA1 | 74 | 3,232 |
| 六 | A world which can be seen (ch41) | 21 | 2,507 |
| 六 | ATTO QUARTO SCENA2 | 428 | 15,177 |
| 六 | ATTO QUARTO SCENA3 | 40 | 3,742 |
| 六 | ATTO QUARTO SCENA4 | 28 | 2,275 |
| 六 | THE REVELATION (ch43) | 9 | 749 |
| 六 | ATTO QUARTO SCENA5 | 194 | 10,052 |
| 六 | ATTO QUARTO SCENA6 | 471 | 16,464 |
| 六 | ATTO QUARTO SCENA7 | 237 | 12,155 |
| 六 | ATTO QUARTO SCENA8 | 123 | 3,549 |
| 六 | ATTO QUARTO SCENA9 | 25 | 2,036 |
| 六 | ATTO QUARTO SCENA10 | 111 | 5,704 |
| 六 | ATTO QUARTO SCENA11 | 150 | 8,130 |
| 六 | ATTO QUARTO SCENA12 | 143 | 8,299 |
| 六 | ATTO QUARTO SCENA13 | 80 | 4,284 |
| 七 | EPILOGO (ch38) | 15 | 964 |
| 七 | A goal for the final (ch44) | 41 | 2,336 |
| 七 | EPILOGO (ch38, ssa108b/c + endinga) | 176 | 8,266 |
| 八 | 第二の道 序（*ROOT2 → ssb001） | 46 | 3,377 |
| 八 | ROOT2 SCENA2 (ch25) | 109 | 4,286 |
| 八 | ROOT2 SCENA3 (ch51) | 62 | 2,229 |
| 八 | ROOT2 SCENA4 (ch52) | 30 | 684 |
| 八 | ROOT2 SCENA5 (ch53) | 308 | 9,828 |
| 八 | ROOT2 SCENA6 (ch53) | 128 | 7,353 |
| 八 | ROOT2 EPILOGO（ssb008 + endingb） | 187 | 6,341 |

（第一幕 PROLOGO 578 / 25,826、第四幕 Intermezzo 109 / 4,991 各自只有 1 場，不列場头。）

## 2. 判定依据（可复核）

1. **逐文件切分是被证明的，不是猜的**：`build_swan_probe.py` 用 `engine_kirikiri_ks` 自己的
   `collect_from_dir()` + `parse_ks()` 重跑一遍（154 个 `scenario/*.ks`，不含 macro），
   按**路径字母序**拼接后与已发布的平铺本比对——**12,653 段 / 556,325 字，`(kind, speaker, text)`
   逐条同序相同**。因此「哪一段来自哪个 `.ks`」是确定的：把每条记录按文件切下来再按原序拼回去，
   和原书一字不差。
2. **顺序来自游戏自己的主表**：`scenario/scr.ks` 声明 54 个「幕・场」、151 次 `[call storage=…]`，
   涉及 149 个脚本（`ssa090.ks`、`ssa090a.ks` 两条路线各调一次）；本版按它的声明顺序重排，
   被 `;` 注释掉的旧调用（`;[call storage="ssb002b.ks"]`、`;[chapter no="25"]` 等）不计入。
3. **昼夜来自脚本自分镜注释**：每个 `.ks` 头部有 `;//…` 注释，如
   `;//CONTE0006　体育館内部（夜、照明なし）`、`;//背景　礼拝堂（夜・焚き火付き）`、
   `;//E0010　校庭（夜）`。标题直接用它（去掉 `CONTE` 前缀），有 `（夜/昼/朝/夕）` 的即作品自己的时段标注。
4. **`scr.ks` 的 151 次调用涉及 149 个不重复脚本，全部解到**（缺失 0）；另有 **4 个声明脚本没有正文**
   （`scr.ks`、`_first.ks`、`ssa021c.ks`、`mode_scenario.ks`，只含跳转/菜单），不占正文段数。
5. **附録 3 个脚本主表没调用**（见 §5-③④⑤），仍按「一字不删」保留。

## 3. 每层段数/字数

| 层 | 場 | 脚本 | 段 | 字 | 占比 |
|---|---:|---:|---:|---:|---:|
| 第一幕 PROLOGO | 1 | 4 | 578 | 25,826 | 4.6% |
| 第二幕 ATTO PRIMO | 4 | 17 | 1,568 | 59,656 | 10.7% |
| 第三幕 ATTO SECONDO | 7 | 39 | 3,116 | 135,501 | 24.4% |
| 第四幕 Intermezzo | 1 | 3 | 109 | 4,991 | 0.9% |
| 第五幕 ATTO TERZO | 15 | 37 | 3,882 | 176,483 | 31.7% |
| 第六幕 ATTO QUARTO | 15 | 33 | 2,134 | 98,355 | 17.7% |
| 第七幕 EPILOGO | 3 | 5 | 232 | 11,566 | 2.1% |
| 第八幕 第二の道（ROOT2） | 7 | 9 | 870 | 34,098 | 6.1% |
| 附録 未调用脚本 | 3 | 3 | 164 | 9,849 | 1.8% |
| **合计** | **56** | **150** | **12,653** | **556,325** | 100% |

「脚本」按实际写入书中的 `.ks` 计（150 个；其余 4 个无正文）。

## 4. 重排做了什么

- 新增 `part` 9 条（8 幕 + 附録）、`section` 202 条（51 个「◆ 場」+ 150 个「▸ 脚本」+ 1 条附録说明）、
  `pagebreak` 61 条；
- **正文 12,653 条按 `scr.ks` 的调用顺序重新排布**——这是和 Raging Loop 那本最大的不同：
  那本平铺顺序本来正确，只补标记；这本平铺顺序是字母序，**不改顺序就谈不上剧情结构**。
  一字未删、一字未改：`(kind, text)` 多重集与原书完全相同；说话人另按 `;//【…】` 注释修正
  （§5-②），`text` 未动；
- 同一场的 A/B 分支脚本（`ssa012a`/`ssa012b`、`ssa018a`/`ssa018b`、`ssa041a…d`、
  `ssa045b/045c/045a`、`ssa078a/078b`、`ssa094a/094b`…）**两条都印**，顺序同 `scr.ks` 声明。

## 5. 存疑处（全部列出）

① **这本动了顺序，和「只加标记」不同**。理由：平铺本是 `sorted(path)` 的产物（第一个文件是
`$~ssa037.ks`，接着 `endinga.ks`/`endingb.ks`），按那个顺序读等于先看结局后看序章。
新顺序取自 `scr.ks`——游戏自己的调度表，不是我编的。若要求「只加标记、不动顺序」，把
`build_swan_story.py` 的遍历对象从 `rows` 换成 `sorted(slices)` 即可，正文仍逐条不变。

② **说话人：已修（2 → 6,779 段有名，53.6%）**。`parse_ks()` 的规则是「短行＝人名」，
可 Swan Song 的人名根本不写作裸行，而是写在注释里，且三种写法混用：

```
;//【老女】      ;/【田能村】      ;/;/【司】      ← 后接 [voice id="…"] 与「…」
```

`build_swan_probe.parse_ks_named()` 沿用同一套切分（记录条数、kind、text 与原书逐条相同，
已断言），只把 speaker 换成「注释 →（紧跟的）下一条记录」这一映射；注释之后如果先出现
别的东西（旁白、命令），该注释就作废，**不做跨条继承**。结果：**6,779 段有名**，100 个说话人
（司 1,454 / 雲雀 1,077 / 田能村 878 / 柚香 759 / 拓馬 753 / 妙子 496 …），
6,821 条 `speech` 里仍 **42 条无名**（这些行在脚本里确实没有 `【…】` 注释），保持留空。

③ **`$~ssa037.ks` 与 `ssa037.ks` 是同一段文本，重复了 4,032 字**。`$~` 是 KiriKiri 的
「已解密」前缀，xp3brute 把它当独立条目写了出来，抽取时两个都进了书。
它们是同一场景的两份拷贝（`$~` 版 51 段 / 4,032 字，正式版 49 段 / 4,032 字，字完全一样）。
按「一字不删」放进附録并在此说明；**若用户同意去重，删掉附録这一节即可（−4,032 字）**。

④ **`ssa101aa.ks` 主表没有调用**（111 段 / 5,691 字），与 `ssa101.ks`（111 段 / 5,704 字）
段数相同、字数差 13，应是同一场的另一版剪辑。放进附録，未合并。

⑤ **`ssb002b.ks` 的调用被注释掉了**（`scr.ks` 里 `;[call storage="ssb002b.ks"]`），
脚本存在、2 段 126 字，放进附録。

⑥ **幕序「第一幕…第八幕」是本版加的编号**。脚本里的横幅只有 `PROLOGO`、`ATTO PRIMO`…
（意大利语：序曲、第一幕…）和几个特殊章名（`The Grand Inquisitor`、`A world which can be seen`、
`THE REVELATION`、`A goal for the final`、`THE GENESIS`）。特殊章在脚本里就夹在正文中间
（例如 `The Grand Inquisitor` 夹在 `ATTO TERZO SCENA10` 的 `ssa079` 与 `ssa079b` 之间），
所以**跟着所在幕走**，不单独成幕。

⑦ **`[chapter no="N"]` 不连续**：1–38 是正篇（37 = Intermezzo，38 = EPILOGO），
39/41/43/44/48/49 是特殊章，50–53 是第二路线。本版按 `scr.ks` 的**出现顺序**排，
不按 chapter no 排序（否则会把插叙挪走）。

⑧ **部分脚本的首行注释是制作备注，不是场景名**：`;//竹　sw_011　済`、`;//上　seopt`、
`;//TEXT1＜□ATTO SECONDO SCENA1＞より`。这些原样保留（它们确实是脚本第一行注释），
没有替换成猜的地点。「済」是「已收录」的意思。

⑨ **没有「章」这一层**。Swan Song 用「幕—場」，`[chapter no=N]` 是场号，
不存在比场更大的「第几天」结构（故事是连续的雪灾数日，脚本不按日期分场）。
若需要日期层，只能从正文里的「○日目」推断，本篇未做。

⑩ **重跑需要解包目录**。`data.xp3` 是内容级加密（xp3brute：`solved=210 unresolved=0`），
解包产物 11 MB 没进仓库。重跑步骤见 §6；`build_swan_probe.py` 的 `SRC` 可用环境变量
`SWAN_KS_DIR` 覆盖。

## 6. 复现与自检

```powershell
$exe = 'D:\github\vn-reading\tools\rust\xp3-brute\target\release\xp3brute.exe'
$src = 'F:\Galgame\_extract\092-Swan Song\Swan Song'
& $exe unpack "$src\data.xp3" "$env:TEMP\swansong_ks" --exe "$src\天鹅之歌·死挽歌.exe" --no-progress
# summary total=210 solved=210 unresolved=0  → 184 个 .ks，其中 scenario/ 154 个

cd D:\github\vn-reading\tools
$env:PYTHONIOENCODING='utf-8'
python build_swan_probe.py      # 回放校验 + 打印 154 个脚本的场景名与段数
python build_swan_story.py      # 按 scr.ks 重排并写盘
python ci_text.py 092           # 2/2 无硬错误
```

`build_swan_probe.py` 实测输出（节选）：

```
平铺原书：12653 段 / 556325 字
解包目录 .ks 184 个
其中 scenario/ 且非 macro：154 个
回放校验：12653 段 vs 原书 12653 段  逐条一致 ✓
scr.ks：54 个「幕・场」，声明 151 个 .ks
  被声明多次的脚本：['ssa090.ks', 'ssa090a.ks']
  声明但未解到：[]
  解到但未声明（5 个）：['$~ssa037.ks', '_first.ks', 'scr.ks', 'ssa101aa.ks', 'ssb002b.ks']
  ssa001.ks             211    12657  イメージ・雪の空（夜）
  ssa037.ks              49     4032  E0006　体育館内部（夜、照明なし）
  ssa039.ks             222    12520  E0010　校庭（夜）
```

`build_swan_story.py` 实测输出（节选）：

```
逐文件切分：154 个 .ks，按路径顺序拼回与原书逐条一致 ✓
scr.ks：53 场，声明 149 个脚本；未声明 ['$~ssa037.ks', '_first.ks', 'scr.ks', 'ssa101aa.ks', 'ssb002b.ks']
scr.ks：54 场，声明 149 个脚本；未声明 ['$~ssa037.ks', '_first.ks', 'scr.ks', 'ssa101aa.ks', 'ssb002b.ks']
  第一幕　PROLOGO（序曲）                             578 段    25826 字  1 場
  第二幕　ATTO PRIMO（第一幕）                        1568 段    59656 字  4 場
  第三幕　ATTO SECONDO（第二幕）                      3116 段   135501 字  7 場
  第四幕　Intermezzo（間奏曲）                         109 段     4991 字  1 場
  第五幕　ATTO TERZO（第三幕）                        3882 段   176483 字  15 場
  第六幕　ATTO QUARTO（第四幕）                       2134 段    98355 字  15 場
  第七幕　EPILOGO（終曲）                             232 段    11566 字  3 場
  第八幕　第二の道（ROOT2・妙子視点）                        870 段    34098 字  7 場
  附録 ['$~ssa037.ks', 'ssa101aa.ks', 'ssb002b.ks']  164 段 9849 字
逐文件切分：154 个 .ks，按路径顺序拼回与原书逐条一致 ✓  说话人：2 → 6779 段有名（改 6779 条）
正文：新 12653 段 / 556325 字   原 12653 段 / 556325 字   差 +0
正文多重集（kind/text）与原书一致 ✓（speaker 已按 ;//【…】修正，顺序按 scr.ks 重排）
新增标记：part 9 / section 202 / pagebreak 61
  -> 092-Swan Song-story.json  12653 段 / 556325 字  [生肉]  spk=100
落盘自检：正文 12653 段 / 556325 字  差 +0
落盘有名 6779 段（53.6%）
落盘正文与原书逐条对应 ✓
```

`ci_text.py 092`（两本都过）：

```
! 092-Swan Song-story                          12864    561662  中0% 日84% 符号16% 英0%
      ! 日英占比 84%（生肉，符合预期；仅中文视为熟肉）
! 092-Swan Song                                12653    556325  中0% 日84% 符号16% 英0%
2/2 无硬错误
```

- **正文**：12,653 段 / 556,325 字，与原书差 **0**（多重集逐条相同；顺序按 `scr.ks` 重排）。
- **标记**：`ci_text` 的「字」比正文多 5,337 字（561,662 − 556,325），全是新增 part/section 标题
  （9 + 202 条），不计入正文；段数多 211 条同理。
