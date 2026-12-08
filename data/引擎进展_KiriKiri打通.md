# 引擎进展：KiriKiri 已打通

## 结果：25 本，全部通过 EPUB 格式校验

```
✓ 25/25
```

## KiriKiri：从"不攻克"到"已解决"

之前判断 KiriKiri 无解，是因为我自己只实现了标准 XP3 索引。
实测真相是：**WEE 的 `data.xp3` 用的是 KiriKiriZ 间接索引**——
头部 11 字节后 u64 指向偏移 23，那里首字节是 `0x80`，
表示"真实索引偏移还要再读 8 字节"，所以整档找不到 `File` 块。

装上 `krkr-xp3`（从 GitLab 安装，PyPI 上没有）后，它内置 **54 种解密方案**，
`data.xp3` 的 1027 个条目直接读出来了。

```
pip install "git+https://gitlab.com/christvh/krkr-xp3.git"
# 模块名是 krkrxp3，不是 krkr_xp3
```

### 新增 6 本

| 书 | 段数 | 字数 | 说明 |
|---|---|---|---|
| Swan Song | 37,087 | 160.9 万 | 繁中补丁，153/154 个脚本是中文 |
| Seven Days | 38,740 | 84.1 万 | 日文 |
| WORLD END EP.01 | 33,337 | 153.9 万 | 繁中补丁，80 个中文脚本 |
| WORLD END EP.02 | 8,466 | 26.5 万 | 繁中 |
| WORLD END EP.03 | 9,530 | 29.8 万 | 繁中 |
| 11 Eyes | 5,298 | 19.4 万 | 54 个中文脚本 |

### 实现要点（都踩过坑）

1. **模块名是 `krkrxp3`**，条目属性是 `file_path`，不是 `name`
2. **编码不能靠试**：补丁包的 `.ks` 有些存成 UTF-16LE，
   而 cp932 几乎能解码任意字节串，先试它会得到满屏 `\x00` 乱码。
   判据是「样本里 25% 以上字节是 0」→ UTF-16LE
3. **补丁是部分翻译的**：`zhtwpatch2.xp3` 255 个脚本里只有 80 个是中文，
   其余仍是日文原版。做法是**按脚本路径合并，同一路径取中文优先**，
   这样一本书里中文场景用中文、未翻译场景用日文，不丢内容
4. **要过滤 TJS 指令**：`@macro name=br`、`@return` 这类会混进正文

## 仍未攻克：2 部 KiriKiri

```
069-9 Nine           ValueError: Expected File chunk after encryption chunk
094-Atri             ValueError: Expected File chunk after encryption chunk
```

这是 KiriKiriZ 的 `enc` chunk 变体——索引里有加密块，`krkrxp3` 处理到一半
遇到非预期 chunk 就抛错。**属于工具不支持的变种，不是我没试对。**

## 全库现状（25 本）

| 引擎 | 部数 |
|---|---|
| NScripter | 8 |
| KiriKiri | 6 |
| Ren'Py | 3 |
| Nitro+ | 3 |
| 月姬线本/树本 | 6（同源） |

## 剩余未攻克（约 43 部）

| 格式 | 部数 | 障碍 |
|---|---|---|
| KiriKiri `enc` 变体 | 2 | 工具不支持该 chunk |
| CatSystem2 `.int` | 4 | 需从 exe 抠 V_CODE2 + Blowfish，约 400 行 |
| Key `.g00` | 4 | 格式未解 |
| minori `.paz` | 3 | 格式未解 |
| Liar-soft `.xfl` | 3 | 格式未解 |
| Nitro+ `.npa` | 2 | 文件名递增混淆 |
| Ciconia ponscr `.nsa` | 1 | 数据区无 zlib 魔数 |
| 其它 | 24 | `.mpk`/`.pfs`/`.cpz`/`.pac`/`.afs`/Unity/光盘镜像 |
