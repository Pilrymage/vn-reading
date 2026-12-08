# Key 系（RealLive / AVG32 / Siglus）攻坚记录

> 本轮（2026-11-29）由主 Agent 负责。目的：把「Key `.g00` 4 部格式未解」这个旧结论改正过来。
> 结论先行：**这 5 部的真实引擎分三种，只有 1 部落在 `.g00` 上，其余都不是包问题而是脚本容器问题。**

## 一、三部的真实身份（实测，非按发行商猜）

| 行 | 作品 | 真实引擎 | 脚本位置 | 中文资产 |
|---:|---|---|---|---|
| 087 | Angel Beats! 1st beat | **SiglusEngine** | `Scene.pck` / `Scene.chs` / `Scene.chj` | `Scene.chs` 24.9 MB |
| 091 | Summer Pockets | **SiglusEngine** | `SceneZH.pck` / `SceneEN.pck` | `SceneZH.pck` 14.1 MB |
| 078 | Little Busters! EX | **RealLive** | `SEEN.TXT` 11.16 MB | 汉化包内 `seen_sc.bin` 5.66 MB（自研加密） |
| 083 | Kanon | **AVG32** | `DAT\SEEN.TXT`（`PACL` 容器） | 同文件即中文版，4.3 MB |
| 096 | ONE ～輝く季節へ～ | RealLive（`RealLive.exe` + `reallive_CN.exe`） | 待定，根 `Seen.txt` 仅 80 KB | 待定 |

## 二、RealLive：已打通（`tools/engine_reallive.py` + `extract_reallive.py`）

### 2.1 容器

`SEEN.TXT` 开头是 **10000 个 `(i32 offset, i32 length)` 对**，offset=0 表示该场景号不存在
（rlvm `libreallive/archive.cc` 的 `Archive::ReadTOC`）。

### 2.2 场景块头（rlvm `scenario.cc` 的 `Header`/`Script`）

```
+0x08  i32  kidoku（已读标记）表偏移
+0x0c  i32  kidoku 表长度
+0x20  i32  负载在本块内的偏移
+0x24  i32  解压后长度
+0x28  i32  存储长度
```

**判定式**：`src_off + src_len == len(block)`。LB EX 首场景 = `1558 + 15198 = 16756` ✓。
`src_len == dlen` 时是 `CompressionType=0`（原样存）；不等则是 NLS 压缩。
一开始我把这两条判据猜成「块内 +8/+0x20 是代码偏移」，结果解出一堆乱码——长度算式对上才算数。

### 2.3 NLS 解压（rlvm `compression::Decompress`）

- 固定 256 字节 XOR 掩码，索引从 **8** 开始、按 `unsigned char` 回绕；
- 每字节先 `^ mask[i]`，再按标志位走「字面量 / 回溯对」；
- 回溯对 `token`：`count = (token & 0x0F) + 2`，`distance = (token >> 4) + 1`。

### 2.4 第二层 XOR（只有 LB / LB EX 需要）

`compression.cc` 里的 `little_busters_ex_xor_mask`：4 段 16 字节密钥，分别在解压后缓冲的
偏移 256/384/512/528，长度 257/128/16/113。

**不要硬编码按标题判断**：`extract_reallive.py --no-xor2` 之外，缺省是拿 10 个场景各解两遍，
用「日文假名占比」挑赢的那个。搞错时输出是无假名的噪声，这个分数一眼能看出来。

### 2.5 字节码取文本（VNTextPatch `RealLiveDisassembler`）

- 0x00 结束、0x0A 读 u16、0x21/0x40 读 u16、0x23 函数调用、0x24 表达式、0x5C/0x61 读 u8；
- 0x22 引号串、其它为「非引号串」（遇到 `\0\n!@,?#$\\a(){}[]` 停）；
- **只有不在函数调用里、或函数是模块 0x03/功能 0x0070（message）时，字符串才算正文**；
- 说话人约定：正文形如 `【名字】台词`。

### 2.6 编码判据（踩过的坑）

**必须整文件判一次，不能逐条判。** 逐条时 `鈴「……」` 这种纯符号行没有假名做锚点，
GBK 解出的汉字数更高，于是被判成 GBK，输出 `亂楅亃乽乧乧乧乿`；本轮第一版就是这样
产出 1740 个 U+FFFD 被 CI 拦下。

打分（整文件聚合后比较）：`(hiragana*4 + han - halfwidth_katakana*6 - U+FFFD*20) / 长度`。
日文原文 → CP932 赢；中文补丁 → GBK 赢（CP932 解 GBK 会出一片半角片假名，一票否决）。

### 2.7 成果

```
078-Little Busters   131 幕 / 106,271 段 / 1,805,196 字  生肉（cp932）
ci_text 1/1 无硬错误
```
这是全库单本字数最大的一本（超过 Demonbane 的 118 万）。

## 三、AVG32：容器已解，文本层未解（`tools/engine_avg32.py`）

`siglus_rs/crates/avg32/src/archive.rs`（`xp3-brute` 同作者）给出权威布局：

```
PACL 头 0x20；条目 0x20 = name[16] + offset + packed_size + unpacked_size
packed == unpacked -> 原样存
否则 = "PACK" + u32 + unpacked_size + packed_size + LZ 流（MSB-first 标志位）
LZ: count = (token & 0x0F) + 2, distance = (token >> 4) + 1
```

已验证：81 个 `SEEN0xx.TXT` 条目全部能解出，`TPC32`（字体名）等 ASCII 正常出现，
解压总量 4,004,404 字节 —— **容器这一层是对的**。

**卡点（字节级证据）**：解出的对白串不是 CP932 也不是 GBK。

```
A7 DA A5 CE B4 D6 B3 51 BB 5C A6 9A 59 A1 41
  cp932 -> ｧﾚ･ﾎｴﾖｳQｻ\ｦ暲Y｡A        （半角片假名乱码）
```

穷举 255 个单字节 XOR + ±0x20/±1/±0x80 位移 + 置/清高位，**假名占比最高只有 4.5%**
（xor 0x97），说明不是简单混淆。最可能是**自绘字体的双字节码位表**（汉化组用
`avg32_cn.dll` 这层运行时换字），要还原得从 `avg32_cn.dll`（10 KB）或字体资源里抠映射表。

下一步建议：要么从 DLL 抠码表，要么换一份非汉化的 Kanon Standard Edition（RealLive）
走已通的 RealLive 通道。

## 四、Siglus `Scene.pck`：交给子代理（本条待补）

头部实测（`5c 00 00 00 | 5c 00 00 00` = 92,92，随后 8 字节 `(u32 tag, u32 offset)`，
tag 按 3 个一组重复，`(0xb7, 0x1)` 处断序说明表是变长的）。详见
`data/引擎进展_Siglus.md`（子代理产出）与 `data/engine_trials/siglus.json`。

## 五、给下一任的三句话

1. **先算长度再下结论**：`src_off + src_len == len(block)` 这种等式比 HEX 直觉可靠。
2. **编码判据必须整文件聚合**，逐条判一定翻车（见 2.6）。
3. `siglus_rs`（`xmoezzz`）一个仓库覆盖 Siglus + AVG32 + UK2 + RealLive，遇到 Key 系先看它。
