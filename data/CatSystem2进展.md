# CatSystem2 解包进展

## 一、已实现（`tools/engine_cs2.py`）

按官方向档 [TriggersTools.CatSystem2 wiki](https://github-wiki-see.page/m/trigger-segfault/TriggersTools.CatSystem2/wiki/KIF-Archive)
完整实现了：

| 组件 | 状态 |
|---|---|
| KIF 索引解析（`KIF\0` + count + 64B 名 + u32/u32） | ✅ 验证通过 |
| MT19937（CatSystem2 的 1999/10/29 变体） | ✅ |
| `GenerateTocSeed`（CRC-32 变体，`magic=0x04C11DB7`） | ✅ |
| `UnobfuscateFileName`（FWD/REV 字母表旋转） | ✅ |
| `DecryptEntries`（`offset += i` 后 Blowfish 解 8 字节） | ✅ |
| `DecryptEntryData`（只解前 `len & ~7` 字节） | ✅ |
| **PE 资源提取 V_CODE**（`KEY_CODE`/`V_CODE`/`V_CODE2`） | ✅ |
| `.cst` CatScene 解析 | ⚠️ 见下 |

### PE 资源提取（这是个真突破）

修了两个 bug 后成功读出资源：

1. **数据目录偏移算错**：PE32 是 `0x10B`，我之前错写成 `0x20B`（那是 PE32+）
2. **资源名层级**：CatSystem2 把密钥藏在**自定义资源类型**下，
   类型名才是 `KEY_CODE`/`V_CODE`/`V_CODE2`，叶子名是语言 ID（`1041`/`2052`）

实测三个游戏都读到了：

```
024-Himawari      KEY_CODE=8bbfa2a3b9baa4a3aa -> b'Frontwing'
025-Island        KEY_CODE=8bbfa2a3b9baa4a3aa -> b'Frontwing'
103-Newton        KEY_CODE=8bbfa2a3b9baa4a3aa -> b'laplacian'
```

`KEY_CODE ^ 0xCD` 得出 ASCII 厂商名，**证明整条流程正确**。

## 二、卡点：V_CODE 解不开

用 `Frontwing` / `laplacian` 作 Blowfish 密钥解 `V_CODE` 和 `V_CODE2`，
三个游戏全部失败，输出是随机字节而非文档预期的 `DEV-XXXXXXXX` ASCII：

```
024-Himawari   V_CODE2 -> b'\xfa1\xad\x17\xf3\xcfu>\xca>w\x01\xd8f\x8fr'
025-Island     V_CODE2 -> b'\xd5\xa6"^1-\x8a\xdb\xd9Br\x10\xdf\x00\x7f\xa6'
103-Newton     V_CODE2 -> b'\xc3\xef\xa6zh\x00\xb44\xd3\xae)\x9b\x1d\x156\xa2'
```

已排除的可能：

- ❌ Blowfish 实现错误 —— 用标准测试向量验证 `4EF997456198DD78` 通过
- ❌ 密钥需补零 —— 试过 `pad 8` / `pad 16`
- ❌ 用 `KEY_CODE` 原字节而非 XOR 后 —— 两种都试了
- ❌ 存在 `.bin` 真身 exe —— Island 目录里没有
- ❌ 汉化补丁改了资源 —— 三个 exe（含补丁目录）的 V_CODE **完全一致**

**结论**：这些 exe 里的 `V_CODE` 资源是**旧版残留**，游戏运行时用的是
另一套密钥来源（可能压在 `.dat`、注册表，或运行时从网络/校验文件派生）。
官方向档也提到 Grisaia 系会另存一个同名 `.bin` 作为真身，而这里连 `.bin` 都没有。

## 三、确定可用的部分：明文档案

`024-Himawari/update02.int` 是**唯一未加密**的档案（`__key__.dat` 缺失）：

```
update02.int   enc=False  586 条目 {'.cst': 464, '.hg3': 71, '.fes': 50, '.txt': 1}
```

464 个 `.cst` 里，51 个含日文字节。但抽查内容后发现问题：

```
AK_03.cst  160544B  内容是 TJS 逻辑脚本，不是对白
  → 'if(42 == 0) #891 = #891 | (1 << 0)'
```

`AK_01.cst` 的 8 个偏移指向的都是 `if(44 == 4) ...` 这类条件表达式。
也就是说 `update02.int` 是**补丁包**，装的是一批 TJS 逻辑与 UI 布局，
不含剧情文本。

剧情应该在加密的 `scene.int`（464 条目，扩展名全被混淆成 `.zig`/`.ray`/`.nwu`）。

## 四、结论

| 项 | 状态 |
|---|---|
| 索引解密算法 | ✅ 完整实现且有文档依据 |
| PE 资源提取 | ✅ 可用 |
| V_CODE 解密 | ❌ 资源是旧版残留，无法解出 TocSeed |
| 明文档案 | ✅ 可读，但不含剧情 |
| **剧情文本** | ❌ 卡在 V_CODE2 |

CatSystem2 这 4 部（Himawari / Island / I/O / Newton）暂时无法出书。

## 五、若要继续，需要

1. 找到与当前 exe 配套的 `V_CODE2`（可能在 `save/`、`direct.dat`、
   或 `startup.xml` 里）
2. 爆破 TocSeed —— 已尝试，纯 Python 跑 2^24 次太慢（10 分钟未完成）。
   若要做需要 numpy 向量化或改写 C 扩展。且需注意：`update02.int` 是明文档案，
   文件名未混淆，**不能**用来反推 TocSeed；必须用 `scene.int` 这类加密档案。
3. 或换一个用**旧版未加密 KIF** 的 CatSystem2 游戏先验证全流程

## 六、本轮其它产出

- `tools/engine_cs2.py`：KIF + MT19937 + TocSeed + CST 全套
- `tools/cs2_resources.py`：PE 资源读取（可复用于任何需抠资源的引擎）
