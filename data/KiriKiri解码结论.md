# KiriKiri (XP3) 解码结论

## 现状：未能解码，样本主存档加密

样本：`WORLD END ECONOMiCA EP.01`（Spicy Tails，Steam 版，繁中补丁）

```
data.xp3          509.5 MiB
zhtwpatch2.xp3     46.5 MiB   （繁中补丁）
patch.xp3           0 Byte    （空占位）
```

## 判断依据

XP3 标准格式的索引由 `File` → `info`/`segm`/`adlr` 块组成。对样本实测：

| 检查项 | 结果 |
|---|---|
| XP3 签名 `XP3\r\n \n\x1a\x8b\x67\x01` | ✅ 正确 |
| `u64@11` 索引偏移 | 23 |
| 偏移 23 处实际内容 | PNG 图像头（`\x89PNG\r\n\x1a\n`） |
| 全文 `File` 块出现次数 | **0** |
| `info` / `segm` / `adlr` 块 | **0 / 0 / 0** |

偏移 23 指向的是第一个资源的**数据**而不是索引，且全档找不到任何索引块标记。
这是 KiriKiri「加密索引」变体的典型特征，与 Steam 分发版一致。

## 影响范围

`engine_measure.py` 实测归组显示 KiriKiri 是最大缺口：

| 引擎 | 部数 | 体积 |
|---|---|---|
| kirikiri | 17 | 58.6 GiB |

若主存档普遍加密，这 17 部需要额外手段。

## 可选方案（未实施）

1. **找非 Steam 版**：shinnku 上有 `(iso+mds+rr3)` 原版镜像，索引通常不加密，
   但需要挂载镜像再读 `data.xp3`。
2. **专用解包工具**：GARbro / xp3viewer 等社区工具覆盖多种加密变体，
   但引入外部依赖，且部分变体仍需游戏自带 DLL 参与解密。
3. **运行时提取**：直接用游戏本体跑一遍文本记录，绕开静态解包。

## 已做什么

- `tools/engine_kirikiri.py` 实现了标准 XP3 索引解析与解压（`info`/`segm`/`adlr`），
  对未加密存档可直接工作
- 新增 `probe()` 检测加密并如实报告，避免静默产出空结果
- 该判断已并入 `engine_measure.py` 的实测归组

## 结论

KiriKiri **暂不可用**。当前可稳定提取的是 NScripter 与 Nitro+ 两套引擎，
覆盖 41 部（其中熟肉 30 部）。KiriKiri 的 17 部需要换源（非 Steam 原版镜像）
或引入专用解包器，建议作为下一阶段独立处理。
