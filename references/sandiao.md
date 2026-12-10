# 三调地类分级与面积统计

上级入口：[SKILL.md](../SKILL.md)

适用于含 `DLMC` 或 `DLBM` 字段的三调（第三次全国国土调查）地类图斑（`DLTB`）要素类，覆盖 13 个一级类、4 位编码、三大类归属与耕地田坎扣除。若目标为国土规划用途分类（24 个一级类含海域），改用 [用地用海与湘源](ydyh.md)。

深层参考按需读取：
- 编码体系与特殊三大类归属：[三调编码体系](sandiao/dlbm-coding-system.md)
- 一二调转三调与平差规则：[转换与统计规范](sandiao/transition-and-statistics.md)

## 核心规则

- **特殊归属不可按直觉**：盐田归建设用地、农村道路归农用地、水库和坑塘水面归农用地、河湖水面归未利用地。
- **K 后缀可调整地类**：统一归入农用地及对应父一级类，不单列。
- **耕地田坎扣除**：耕地（旱地/水田/水浇地）的 `KCXS` 不得为空，统计净面积需扣田坎；非耕地自动忽略。
- **面积源与单位**：优先用椭球面积（`TBMJ` 字段或 `!shape.geodesicarea@squaremeters!`）；面积换算在计算阶段一次性除系数完成（公顷 `/10000`、亩 `/666.66667`、平方公里 `/1000000`）。

## 脚本与调用

| 脚本 | 用途 | 关键参数 |
| --- | --- | --- |
| `scripts/sandiao/build_dlbm_dict.py` | 编码字典模块与纯 Python 自检 | 直接运行打印字典统计 |
| `scripts/sandiao/classify_land.py` | 写入 `YJL`/`EJL`/`SDL` 分级字段（需 ArcPy） | `--fc <图层> --dl-field DLMC [--use-code] [--overwrite] [--list-only]` |
| `scripts/sandiao/summary_statistics.py` | 输出土地利用现状汇总 Excel（需 ArcPy + openpyxl） | `--fc <图层> --out <汇总.xlsx> --area-field TBMJ --unit 公顷 --digit 2 --group-field SDL [--admin-field ZLDWMC] [--no-admin]` |

## 标准流程

1. 核对数据使用 `DLMC` 还是 `DLBM`，先读 [三调编码体系](sandiao/dlbm-coding-system.md) 确认特殊归类。
2. 运行 `classify_land.py` 添加分级字段，检查控制台输出的未知地类清单并排查脏数据。
3. 确认面积源、单位、汇总粒度（`SDL`/`YJL`/`EJL`/`DLMC`）及是否按行政单位分村，运行 `summary_statistics.py` 生成 Excel。
4. 若需一二调转三调或控制面积平差，读 [转换与统计规范](sandiao/transition-and-statistics.md)，先备份再以 ArcPy 执行字段映射或控制面平差（无控制面时不强行平差）。
