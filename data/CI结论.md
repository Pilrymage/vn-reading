# CI 结论与未解项

## 一、CI 门禁（`tools/ci_text.py`）

检查三类真实故障：

| 检查 | 判据 | 处置 |
|---|---|---|
| 乱码 | 出现 U+FFFD 替换字符，或 Latin-1 连续串 > 2% | **硬错误** |
| 多版本未去除 | 12 条窗口内中日英同时出现 > 15% 处 | **硬错误** |
| 生肉 | 日文占比 > 5% 且中文 < 60% | 警告（合规，仅提示） |
| 引擎残留 | 记录以 `@`/`[`/`*` 开头 | 警告 |

三语判据最初写错了：按全库比例判断，会把「中文正文 + 少量日文附录」
误判为多版本。改成**滑窗检测交替**——同一段落在三种语言间来回跳，
才是版本未去除的特征。

## 二、本轮 CI 抓出的真问题（已修）

| 书 | 问题 | 修法 |
|---|---|---|
| Killer Queen | 15,748 条 CP932 乱码 | 记录文件是旧代码产物，用现行 `decode_nsc` 重提取，清零 |
| Rose Guns Days / Higanbana ×2 / Kagetsu Tohya / narcissu | 同类旧记录 | 一并重提取，全部清零 |
| 月姬（含 5 线 + 树本） | 混合编码边界处 1–2 个 U+FFFD | `drop_broken()` 丢弃无法解析的行 |
| Dra+Koi | 4 条 zlib 中断产生的二进制碎片 | `BINARY_DEBRIS` 过滤控制字符与 U+FFFD |
| WEE EP.01–03 / 11 Eyes | 中日英三版并列 | 按场景编号选语言：`0xx` 日、`4xx` 英、`8xx` 中 |
| WEE 开头 | `@macro name=br` 等 TJS 指令 | 跳过 `macro.ks`，过滤 `@` 开头行 |

## 三、按你的要求落实的措辞

- **WEE 只输出中文**：`sc01-801.ks` 系列是繁中版，与 `sc01-001.ks` 日文版同场景。
  选语言后 EP.01 从 33,337 段降到 11,410 段，99% 是中文。
- **Seven Days 保留英日**：确认是英日**并列**（`July 19, Wednesday.` /
  `７月１９日、水曜日。` 交替），已按你的要求不动，CI 也不判它多版本。

## 四、仍未解决：内容级加密

这三部的**文件内容**被 cxdec 过滤器加密，不是索引问题：

```
info: <XP3FileInfo encrypted=True, compressed_size=..., uncompressed_size=...>
```

`krkrxp3` 的 `crypt` 模块只解索引，不做内容解密，所以读出的是密文：

| 书 | 表现 | 证据 |
|---|---|---|
| Swan Song | 全书乱码，12.7 万 U+FFFD | 解压成功但字节无意义；无周期，非简单 XOR |
| 11 Eyes | 6,962 个 U+FFFD | 四个 xp3（含 `11eyes_chs`）内容均加密 |
| 9 Nine / Atri | 完全打不开 | `Expected File chunk after encryption chunk` |

**要解这个需要 cxdec 过滤器的参数**（通常藏在 exe 或 `.tpm` 里）。
子代理调研提到 `xp3-brute` 能恢复 CXDEC 参数，或用 x86 模拟器直接执行
游戏的 filter 回调——这是下一步方向。

## 五、当前 CI 状态

```
22/26 无硬错误
✗ 068-11 Eyes     内容加密
✗ 092-Swan Song   内容加密
✗ 059-Tsukihime-kohaku-true   已修（待复跑）
✗ 059-Tsukihime-tree          已修（待复跑）
```

生肉标记已按实测语言修正：Fatal Twelve / Higanbana ×2 / Dra+Koi 标为生肉，
Seven Days 因英日并列保持熟肉。
