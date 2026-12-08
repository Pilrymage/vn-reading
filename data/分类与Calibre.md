# 分类与 Calibre 集成

## 表格的两列

Google Sheet `Galgame.xlsm` / Sheet1 新增：

| 列 | 表头 | 取值 |
|---|---|---|
| D | 分类 | 剧情向 / 中二向 / 泪向 / 其他 / 经典 |
| E | 知名度 | 知名 / 小众（「其他」不分知名度） |

`经典` 是项目开始前已读完的 8 部，不进本次流水线。

## 七个文件夹

```
剧情向-知名   剧情向-小众
中二向-知名   中二向-小众
泪向-知名     泪向-小众
其他
```

## 未完成 87 部的分布

| 文件夹 | 数量 |
|---|---|
| 剧情向-知名 | 21 |
| 剧情向-小众 | 17 |
| 中二向-知名 | 15 |
| 泪向-知名 | 15 |
| 其他 | 8 |
| 中二向-小众 | 6 |
| 泪向-小众 | 5 |
| **合计** | **87** |

## Calibre 库结构

```
F:\Galgame\Calibre\
    中二向-知名\
        063-Kikokugai\
            Kikokugai.epub
            metadata.opf
        064-Hanachirasu\
            Hanachirasu.epub
            metadata.opf
        071-Dra+Koi\
            Dra+Koi.epub
            metadata.opf
```

**导入方法**：Calibre → 添加书籍 → 从目录添加（含子目录）。文件夹名会成为
标签，`metadata.opf` 提供标题、作者、`dc:subject`（分类/知名度）、VNDB 链接和
源脚本说明。

## 七类映射实现

`tools/classify.py`

- 读取表格 D/E 列
- 写入 `data/classification.json` 和 `download_plan.json`
- 系列补卷（虚构行号如 52001）继承母行的分类

`tools/publish.py`

- 按 `folder` 字段落到对应目录
- 生成 EPUB + Calibre OPF sidecar
- 书名采用「英文名 (日文名)」形式

## 熟肉优先规则

用户要求：**不要生肉，有熟肉就转熟肉**。此法已贯穿：

1. `fetch.py` 选包时 `熟肉 > 生肉 > 手机`
2. `extract_nitroplus.py` 选脚本时熟肉优先于文本量更大者

实测结果：

| 作品 | 选用 | 说明 |
|---|---|---|
| 鬼哭街 | 熟肉 `script.chs` | 有中文补丁 |
| 刃鳴散らす | 熟肉 `script/cn_*.nps` | 31 个散装中文脚本 |
| 竜†恋 | 生肉 `script.pak` | **站上标称熟肉，但汉化编进 EXE，无独立中文脚本** |
