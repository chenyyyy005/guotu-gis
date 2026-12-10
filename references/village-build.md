# 村庄规划数据库建库与成果表

上级入口：[SKILL.md](../SKILL.md)

创建符合标准的村庄规划双库（`村庄规划数据库.gdb` 含 3 个数据集 8 个要素类 + `规划表格.gdb` 含 3 张表），完成建库前后质检、10 步入库流水线与 4 张标准 Excel 成果表生成。村规底图渲染与现状图排版见 [村规底图与现状图版](village-map-layout.md)。

深层参考按需读取：
- 11 个图层/表完整字段定义：[村规 GDB 字段 schema](village_build/village-gdb-schema.md)
- 10 步入库流水线顺序与赋值规则：[建库流水线 SOP](village_build/build-pipeline.md)
- GKBJ 碎斑消除与集中区递归收敛规则：[质检与管控边界算法](village_build/quality-rules.md)

## 核心字段与规程红线

- **20 位定长 BSM**：`12位村庄码 + OBJECTID 补零到 8 位`；各图层 `YSDM` 按固定常量赋值。
- **面积单位区分**：图层内 `GHDLMJ`/`MJ`/`JSMJ` 为平方米，成果表与指标表内为公顷（`/10000`）。
- **严格按 10 步顺序入库**：`CJDCQ → CJDCQJX → JQDLTB → GGJCSSD → GHDLTB → GHGGJCSSD → GKBJ → LSWHBHQ → KJGNJGTZB → GHZBB`，不可跳步。
- **关键业务处理**：`GHDLTB` 中 `SSBJLX="T"`（弹性发展区）转空，仅保留 `"Z"`；`GKBJ` 碎斑默认按两级阈值参考消除（如 `<16㎡` 非保护区、`<1㎡` 全部，具体阈值按项目/地方规程调整），集中建设区面积占建设用地比例需经递归收敛满足 80%–100% 指标要求（递归步长可按规程调整）。地方版映射（湖北/山西/浙江/青海）按项目地核对。

## 脚本与调用

| 脚本 | 运行环境 | 关键参数与产出 |
| --- | --- | --- |
| `scripts/village_build/village_schema.py` | 纯 Python 3.10+ | 11 个图层/表 schema 定义模块；直接运行执行字段完整性自检 |
| `scripts/village_build/create_village_gdb.py` | ArcPy Python | `--out-dir <输出目录> --srid <4490或投影WKID> --village-code <12位村庄码>`，创建双空库 |
| `scripts/village_build/check_village_gdb.py` | ArcPy Python | `--gdb <空间库> [--table-gdb <表格库>] [--gdb-dir <目录>] [--sliver-area 1.0] [--check-gaps]`，输出 `[OK]/[WARN]/[FAIL]` 报告 |
| `scripts/village_build/build_indicator_tables.py` | ArcPy Python + openpyxl | `--gdb <村庄规划数据库.gdb> --out-dir <目录> --village-name <村名> [--digit 2]`，生成现状指标表、空间功能结构调整表、规划指标一览表、国土空间管控表 |
