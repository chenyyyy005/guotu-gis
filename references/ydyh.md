# 国土空间规划用地用海分类与湘源控规整理

上级入口：[SKILL.md](../SKILL.md)

适用于国土空间规划用地用海体系（24 个一级类：01–17 陆地、18–24 海域；2/4/6 位大中小三级编码）的分级统计、新旧版互转、三调转用地用海，以及湘源控规图层整理为标准 `GHYD`。

深层参考按需读取：
- 24 类编码与补零规则：[用地用海编码体系](ydyh/ydyh-coding-system.md)
- 旧版转 2023 新版与歧义拆分类：[新旧版映射](ydyh/old-to-new-mapping.md)
- 三调跨类映射规则：[三调转用地用海映射](ydyh/sandiao-to-ydyh-mapping.md)
- 湘源控规字段对照与流程：[湘源控规映射](ydyh/xiangyuan-mapping.md)

## 版本识别与避坑

- **先抽样判版本**：查看 `0203`（`橡胶园` = 旧版，`橡胶园地` = 2023 新版）或 `0601`（`乡村道路用地` = 旧版，`农村道路` = 新版）。长度不统一时用 `--version new_long` 兼容 2/4/6 位补零码。
- **跨体系严禁直接套码**：三调与用地用海同码不同义（如三调 `1003` 为公路用地，用地用海 `1003` 为盐田）；三调转用地用海必须加 `--from-sanxiao` 按名称映射。
- **海域开关与不足位**：统计默认排除海域（18–24），涉海项目显式加 `--include-sea`；仅大类码时中/小类留空，不回退大类名。
- **湘源编码核对**：先抽样检查 `LANDCODE` 是否全数字；若含 `R/B/S/G/M/U/A` 老控规字母前缀，须先人工映射再整理。`--admin-code` 必须填真实 6 位县级代码。

## 脚本与调用

| 脚本 | 用途 | 关键参数 |
| --- | --- | --- |
| `scripts/ydyh/build_ydyh_dict.py` | 字典模块与纯 Python 自检 | 直接运行自检 |
| `scripts/ydyh/classify_ydyh.py` | 添加 `DLBM_1/2/3` 与 `DLMC_1/2/3`（支持三调直转） | `--fc <图层> --code-field DLBM --version new --levels 3 [--from-sanxiao --name-field DLMC]` |
| `scripts/ydyh/summary_ydyh.py` | 按大/中/小类输出汇总 Excel | `--fc <图层> --out <汇总.xlsx> --code-field DLBM --area-field MJ --unit 公顷 --level 1 --version new [--include-sea]` |
| `scripts/ydyh/old_to_new.py` | 旧版用地用海批量转 2023 新版 | `--fc <图层> --old-field DLBM --new-field DLBM_NEW --name-field DLMC_NEW [--inplace]`（重点复核 0204/2202 歧义清单） |
| `scripts/ydyh/xiangyuan_to_ghyd.py` | 湘源控规图层整理为标准 `GHYD`（含补路、改名、BSM/YSDM） | `--fc <湘源层> --fw <规划范围> --out <输出GHYD> --admin-code <6位县码>` |
