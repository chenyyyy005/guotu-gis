# 三区三线占用分析与重叠占比

上级入口：[SKILL.md](../SKILL.md)

回答城镇开发边界（`kfbj`）、永久基本农田（`jbnt`）、生态保护红线（`sthx`）对分区、用地或项目的占用面积矩阵，并支持给任意图层追加多面叠加的重叠面积（`<标记>MJ`）与占比（`<标记>ZB`）字段。

深层参考按需读取：
- 算子链与永农扣田坎表达式：[占用计算算法](occupancy/occupancy-algorithm.md)
- 四列标准汇总表与明细结构：[输出表格式](occupancy/output-tables.md)

## 关键算法规则

- **分区汇总必须用 Clip + Identity**：不要直接用 `Intersect`，否则与三线无重叠的分区会从汇总表消失。
- **永农扣田坎系数特例**：仅 `jbnt` 线按 `面积 × (1 - KCXS)` 扣除田坎，且永农图层必须含 `DLMC` 与 `KCXS` 字段，耕地地类（旱地/水田/水浇地）的 `KCXS` 不能为空；`kfbj` 与 `sthx` 不扣田坎。
- **面积口径与单位**：分区与三线图层必须统一坐标系；地理坐标系（4490）必须选 `图斑面积`（椭球面积 `!shape.geodesicarea!`），不能用投影面积。单位换算系数均为除数（公顷 `/10000`、亩 `/666.66667`、平方公里 `/1000000`）。
- **占比计算顺序与空值兜底**：追加字段脚本先按未换算面积算 `ZB` 再按单位换算 `MJ`，并对无重叠要素的 `NULL` 自动补 0（该脚本采用投影面积几何叠加，不扣田坎）。

## 脚本与调用

| 脚本 | 运行环境 | 关键参数与产出 |
| --- | --- | --- |
| `scripts/occupancy/occupancy_unit_factors.py` | 纯 Python 3.10+ 或 ArcPy Python | 单位换算系数与三线定义模块；直接运行执行自检 |
| `scripts/occupancy/calc_line_occupancy.py` | ArcPy Python + openpyxl | `--zone <分区> --zone-field <名称字段> [--kfbj <开发边界>] [--jbnt <永农>] [--sthx <生态红线>] --out <输出xlsx> --area-type 图斑面积 --unit 公顷 [--digit 2]`（自动落盘至 `<输出目录>/表格输出/` 防表格软件占用覆盖） |
| `scripts/occupancy/add_overlap_fields.py` | ArcPy Python | `--origin <目标层> --overlays "<层1>:<标记1>,<层2>:<标记2>" --unit 公顷 --pa 百分数 --mj-digit 2 --zb-digit 2`（原地追加字段，执行前先备份或用副本） |
