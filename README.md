# vn-reading

把 galgame 文本抽取成 EPUB 的流水线。当前状态：**87 部作品已定位并验证下载源；
NScripter 与 Nitro+ 两套抽取引擎已跑通；产出按七类文件夹汇入 Calibre 库**。

## 数据来源

| 环节 | 位置 | 说明 |
|---|---|---|
| 原始清单 | Google Sheets `Galgame.xlsm` / Sheet1 | 110 行，未完成 87 部 |
| 凭证 | hermes `google_token.json` | OAuth refresh_token，含 spreadsheets/drive scope |
| VNDB | `data/vndb_resolved.json` | 87/87 全部确定，经用户校对修正 6 处，含 alttitle/aliases |
| 下载源 | shinnku.com | 89 条直链（含系列补卷），4 部站上确实没有 |
| 落盘 | `F:\Galgame\<row>-<title>\` | 熟肉 70 包 / 174 GiB，全部已解压 |
| 分类 | Sheet D/E 列 | 剧情向/中二向/泪向/其他 × 知名/小众 = 7 个文件夹 |
| 产出库 | `F:\Galgame\Calibre\<分类>\<row>-<title>\` | 10 本 EPUB，542 万字 |

## 已确认的事实

- **89/89 直链已验证**：HTTP 200/206，文件头（`Rar!` / `7z`）正确，Content-Length 与索引一致。
- **4 部 shinnku 没有**：死印 (v21976)、シルバー事件 (v20032)、西暦2236年 (v18814)、ENIGMA: (v18315)。
- 索引里的 "3.94 GB" 是四舍五入值，**以 `verified.bytes` 为准**；计划文件的 `bytes` 只是排序提示。
- 两个 sheet 行可能指向同一个包（月姫 / 歌月十夜），下载器按 URL 去重。

## 抽取能力现状

| 引擎 | 样本 | 状态 | 产出 |
|---|---|---|---|
| NScripter | 歌月十夜、Higanbana、narcissu | ✅ 可用 | 9 部中 6 部 |
| Nitro+ `script.pak` | 刃鳴散らす、竜†恋 | ✅ 可用 | 覆盖率 100.7% / 100.6%，含说话人 |
| Nitro+ `SCRIPT.PK2` | 鬼哭街 | ✅ 可用 | 覆盖率 100%，生肉/熟肉双版本 |
| 光盘镜像 | CARTAGRAN | ⏭ 用户决定跳过 | 站上只有 2000 年同名异作 |

NScripter 的说话人：该作使用名字窗口由游戏 UI 绘制，脚本内无 name 字段，故 epub 中
不显示人名（引号内的「」承担对白归属）。这是作品结构决定的，不是抽取遗漏。

## 工具

```
tools/
  gsheet_api.py       Google Sheets 读取（refresh_token → access_token，走 7897 代理）
  gsheet_values.py    导出某个 range 为 json/csv
  vndb.py             VNDB API 客户端（直连/代理自动回退重试）
  vndb_resolve.py     标题变体 + 精确匹配 + 人气排序 → 定 id
  vndb_details.py     按 id 拉全量详情，可续跑
  shinnku_search.py   站内搜索，结果落盘缓存
  shinnku_retry.py    未命中项的第二轮检索（日文名/罗马字/开发商）
  shinnku_grade.py    严格分层匹配（equal/prefix/dominant/weak/variant/junk）
  shinnku_fixup.py    全角、简体译名等人工补丁
  shinnku_resolve.py  落地页 → 真实直链（含 galgamedownload.date 签名 URL）
  make_plan.py        产出 download_plan.json / .tsv
  verify_plan.py      只读 Range 探测，校验可下载性与文件头
  fetch.py            aria2c 断点续传下载到 F:\Galgame
  engine_nscripter.py NScripter 解析（XOR 0x84 / 裸文本行 / define 区过滤）
  extract.py          引擎识别与抽取调度
  make_epub.py        零依赖 EPUB 3 生成
  status.py           汇总进度
```

## 复现

```powershell
cd tools
python gsheet_values.py <sheetId> "Sheet1!A1:Z1000" sheet1
python vndb_resolve.py
python vndb_details.py
python shinnku_search.py
python extract_nitroplus.py "<解压目录>"   # Nitro+（pak/PK2）
python shinnku_retry.py
python shinnku_grade.py
python shinnku_fixup.py
python make_plan.py
python verify_plan.py
python fetch.py 1.5          # 按 GiB 上限取小样本
python extract_nitroplus.py "<解压目录>"   # Nitro+（pak/PK2）
python shinnku_retry.py
python extra_rows.py          # 系列补卷
python vndb_audit.py          # 候选核对
python extract.py "<解压目录>"
python classify.py            # 七类文件夹映射
python publish.py             # 输出到 Calibre 库
python status.py
```

## 作品状态

逐部状态（四类题材 × 中/日/英标题 × Tier × EPUB 链接）见 [STATUS.md](STATUS.md)，由 `python tools/make_status_table.py` 生成（Tier 报告来自 `python tools/report_tiers.py`）。

## 已知问题 / 待办

跨作品的技术卡点与数据债务记在 [Issues](https://github.com/Pilrymage/vn-reading/issues)。每部作品的具体缺陷请用 “Work fix” 模板开单：行号/中英日标题、当前 Tier、问题、受影响文件、完成判据。
