# 088-Trinoline 剧情结构

> 对象：`data\nitro_records\088-Trinoline.json`（平铺，22,564 段 / 1,210,448 字，来源 `scr.paz`，minori PAZ / Musica，英文版 `trinoline_en_AA`，**生肉**）
> 产出：`data\nitro_records\088-Trinoline-tree.json` + 本文件 + `data\engine_trials\struct_trino.json`
> 生成器：`tools\build_trinoline_tree.py`（探针：`tools\build_trinoline_probe.py`）
> 规范：`data\树状编书规范.md`（以树的分支为主干；重叠只报告不删；正文一字不动）

## 一、结论：树长这样

```
088-Trinoline（106 幕 / 22,564 段 / 1,210,448 字，英文）
│
├─ 第一部　共通线（K00–K16）………………… 18 幕 / 4,380 段 / 247,114 字
│    K00…K08 → K09_PRE（#include）→ K09 ─┬─ 菜单 AROUTE → 第三部（沙羅线）
│                                        └─ KROUTE → K10…K16（K16 播 op.avi，置 K16_CLEAR）
│
├─ 第二部　共通线后篇・新循环（K50–K55）…… 6 幕 / 860 段 / 51,843 字
│    K50（另一入口）→ K51 → K52 → K53 → K54 → K55_PRE → K55（无正文，分线判定）
│
├─ 第三部　沙羅线（A00–A17）………………… 21 幕 / 5,849 段 / 311,314 字
│    K09_2（接续）→ A00 … A13_STEAM → A13_2 → A14 → A15 → A16_1 → A16_2 → A17（ED ed_sara）
│    A18 无正文（EP ep_sara，置 A18_CLEAR / A_CLEAR / ALL_CLEAR）
│
├─ 第四部　白音线（B00–B19）………………… 21 幕 / 5,128 段 / 269,244 字
│    K55_B（接续 4 段）→ B00 … B18（ED ed_shirone）→ B19（`.if C_CLEAR == 0 EXIT`）
│
├─ 第五部　結衣线（C01–C30）………………… 31 幕 / 5,900 段 / 307,680 字
│    K55_C（接续 121 段）→ C01 … C30（ED ed_yuri，`.if B_CLEAR == 0 EXIT`）
│
└─ 第六部　附加・变体（无上游连接）………… 9 幕 / 447 段 / 23,253 字
     7 个 *H_STEAM（同一幕的 H 变体）＋ K60（失忆收束）＋ K61（另一版开场）
```

合计 **6 部 / 106 幕 / 22,564 段 / 1,210,448 字**，与平铺本逐字相等。

## 二、判定依据（全部从 `scr.paz` 的脚本层读出，不靠攻略）

脚本是「一文件一幕」的 `.sc` 序列，控制流写在脚本里，所以结构是**可证**的而不是猜的：

| 证据 | 原文 | 结论 |
|---|---|---|
| `.chain` 链 | `A06 → A07_STEAM → A08 → … → A17`；`B07 → … → B19`；`C29 → C30`；`K15_STEAM → K16` | 文件序号即播放顺序；`_STEAM` 是本作（AA/Steam 版）真正接在链上的正常幕，不是额外版本 |
| `#include` | `K09.sc` 首行 `#include K09_PRE.sc`；`K55.sc` `#include K55_PRE.sc`，label1 `#include K55_B.sc`、label2 `#include K55_C.sc` | 子场景必须在宿主**之前**印。平铺本按文件名字典序排在宿主之后，本树已改正 |
| `.movie` | `A17 ed_sara.avi`、`A18 ep_sara.avi`、`B18 ed_shirone.avi`、`C30 ed_yuri.avi`、`K16 op.avi` | 三条线的身份直接写在片尾文件名里：**A＝沙羅／B＝白音／C＝結衣**；K16 之后才是正篇 OP |
| `.setGlobal` | `A17_CLEAR`、`A18_CLEAR`、`A_CLEAR`、`ALL_CLEAR`、`B18_CLEAR`、`B_CLEAR`、`C30_CLEAR`、`C_CLEAR`、`K16_CLEAR`、`BC_CLEAR`、`A_START` | 通关标记链：先 B、C，最后 A（`A18` 同时置 `ALL_CLEAR`） |
| `.select`（K09） | `.if BC_CLEAR == 0 KROUTE` ／ `.select Hear Sara's thoughts:AROUTE Stay true to my feelings:KROUTE`；`AROUTE` → `.chain K09_2` → `A00` | **第一分歧**：沙羅线只在 B／C 通关后可选，否则被强制走共通线 |
| `.select`（K55） | `ALL_CLEAR/BC_CLEAR → label0`、`B_CLEAR → label2`、`C_CLEAR → label1`；菜单 `Sleep in my room:label1 / Take a walk on the beach:label2`；`label1 .set route = 2` + `#include K55_B` + `.chain B00`；`label2 .set route = 3` + `#include K55_C` + `.chain C01` | **第二分歧**：白音线／結衣线从这里进去，`route` 变量 2／3 是引擎侧的路線号 |
| `A50/B50/C50` | `A50: .set route = 1` + `.chain A00`（同样 31 字节） | 三个入口 stub，无正文；A 线实际从 K09 分歧直接进 `A00`，不走 A50 |
| 调试菜单 `test.sc`（抽取时已跳过） | `.select 共通・その他:MISC 沙羅:A 白音:B 結衣:C` | 脚本自己写着「沙羅＝A、白音＝B、結衣＝C」，与 `ed_*` 文件名互证 |

配音表也支持同一划分（按字母组统计说话条数）：

| 组 | 前四位说话人 |
|---|---|
| A（沙羅） | Sara 1,917 / 旁白 1,439 / Shun 1,214 / SARA 323 |
| B（白音） | 旁白 1,651 / SHIRONE 1,558 / Shun 1,054 / Sara 664 |
| C（結衣） | 旁白 1,766 / Yuuri 1,650 / Shun 1,471 / YUURI 422 |
| K（共通） | 旁白 1,724 / Shun 1,196 / SHIRONE 902 / Sara 634（四条线均衡） |

## 三、重排做了什么

1. **从「按文件名字母序」改成「按树的顺序」**：平铺本是 A→B→C→K 的字母序，读者从沙羅线中段开场，共通线反而在最后（K00 在平铺本第 77 幕）。本树把共通线提到最前，两条女主角线接在分线点之后。106 幕里 **104 幕换了位置**（只有 K60、K61 恰好留在原位）。
2. **修了三处 `#include` 次序**：`K09_PRE` 移到 `K09` 前、`K55_PRE` 移到分线判定前、`K55_B`／`K55_C` 分别移到白音线／結衣线开头（它们本来就是那两条线的第一段）。
3. **修正两处同级错序**：平铺本 `A13_2` 在 `A13_STEAM` 前、`A16_2` 在 `A16_1` 前，而 `.chain` 写的是 `A12 → A13_STEAM → A13_2 → A14`、`A15 → A16_1 → A16_2 → A17`，本树按链序。
4. **加了 6 个 `part` + 120 条 `section`**（6 条部统计 + 106 条幕标题 + 6 条入口说明 + 2 条分歧说明）：幕标题带机器可读的标记（`ED ed_sara`、`通关标记 A17_CLEAR`、`先于 K09 播放（#include）`、`H 变体，本作无上游连接`）。
5. **重叠只报告不删**：同一句正文出现在两幕以上的有 257 句，最大一对是 `K50 ∩ K61 = 31 句`（K61 基本是 K50 的缩短版回顾），其次 `B19 ∩ K00 = 7 句`，其余都是 2 句级的套话（「……」之类）。按规范原样保留，不削减。

## 四、字数守恒与自检

```
prose: src=1210448 out=1210448 delta=0
multiset_equal=True scenes_emitted_once=True (106/106)
  -> 088-Trinoline-tree.json  22564 段 / 1210448 字  [生肉]  spk=15
```

- 正文（`speech`/`narration`/`choice`）**22,564 段 / 1,210,448 字，差 0**；`(kind, speaker, text)` 多重集与平铺本完全相同（不是「字数碰巧一样」，是逐条相同）。
- 106 个场景各印一次，无重复、无遗漏。
- 语言标注未动：英文版，`tag` 仍是 `生肉`（`latin_ratio 0.756`，`write_book()` 自动判定，与平铺本一致）。

`python ci_text.py 088` 实测：

```
! 088-Trinoline-tree                           22690   1214425  中1% 符号9% 英91%
      ! 日英占比 91%（生肉，符合预期；仅中文视为熟肉）
! 088-Trinoline                                22670   1211525  符号9% 英91%
      ! 日英占比 91%（生肉，符合预期；仅中文视为熟肉）

2/2 无硬错误
```

ci 的「字」把 `part`/`section` 标题也算进去：平铺 1,211,525 ＝ 正文 1,210,448 ＋ 106 条 `Scene XXX` 标题 1,077；树状 1,214,425 ＝ 正文 ＋ 新增标题 2,900。**正文差 0**，差额全是标题字数。

## 五、存疑（都已写进 `struct_trino.json` 的 `doubts`）

1. **B／C 两线的启动位置**：`A50/B50/C50` 是 `.set route=1/2/3` 的入口 stub，但**没有任何 `.sc` 以 `.chain` 指向它们**；K09 的沙羅分歧直接 `K09_2 → A00`，绕过 A50。所以白音／結衣的「进入点」只能落在 `.sc` 之外（标题菜单或引擎配置），脚本层不可证。
2. **`K60_B` / `K60_C` 的用途**：它们 `#include K60 + K55_PRE + K55_B/C` 再 `.chain B50/C50`，同样无上游连接，看起来是「看过某结局后重进 B／C 线」的桥；`K60` 正文是一段失忆收束，是否就是 B／C 结局的接续段，脚本里没写。
3. **`K50` vs `K61`**：两幕开头几乎同文（K61 的 41 句有 31 句出现在 K50 的 67 句里），K50 结尾是「that ending had summoned forth a new beginning」，因此按「新循环开场」处理、放在第二部开头；K61 归第六部。谁在何时播放未验证。
4. **7 个 `*H_STEAM`**：没有任何 `.chain` 指向；同目录里放着 `trinoline_en_R18Patch_setup.exe`，推测安装补丁后由引擎按「XH_STEAM」命名挑用（AA 版挑了 `X_STEAM`）。未实测，因此整体收进第六部，正文一字未动。
5. **`A18` 无正文**：它只播 `ep_sara` 并置通关标记，所以书里只有说明、没有正文。`K55` 同理（只有 2 条 `.select` 和 `route` 赋值）。这也意味着平铺本从来没印出 K55 的两条分线菜单文字——那段文字在 `.sc` 里，不在 `.message` 里，抽取器按设计只收 `.message`。
6. 本次**没有**联网查攻略：脚本证据已经足够，攻略只作交叉验证，未使用。
