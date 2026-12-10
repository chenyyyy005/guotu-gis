# 占用计算算子链与永农扣田坎特例

本文件是三区三线占用分析的技术核心。SKILL.md 正文引用，按需读取。
算法来源：CCTool(开源 LGPL-3.0) `Scripts/GHApp/QT/SQSXStatistics.xaml.cs`，重新实现为 Python。

---

## 一、主算子链（分区 × 三线面积矩阵）

对每条线（开发边界 kfbj / 永农 jbnt / 生态红线 sthx）循环执行 4 步：

| 步 | 算子 | 作用 | arcpy 调用 |
|----|------|------|-----------|
| 1 | **Clip** | 把线裁剪到分区范围内（消除分区外的几何） | `arcpy.analysis.Clip(线, 分区, out_clip)` |
| 2 | **Identity** | 标识：让裁剪后的线碎面带上分区名属性 | `arcpy.analysis.Identity(out_clip, 分区, out_zone)` |
| 3 | **CalculateField** | 计算面积字段 mj_sx（永农特例扣田坎） | `arcpy.management.CalculateField(out_zone, "mj_sx", 表达式)` |
| 4 | **Statistics** | 按分区名汇总 mj_sx 的 SUM | `arcpy.analysis.Statistics(out_zone, out_table, "mj_sx SUM", 分区名字段)` |

### 为何用 Clip + Identity 而非直接 Intersect

| 算子 | 行为 | 用在占用分析的后果 |
|------|------|------------------|
| **Intersect** | 只保留几何重叠部分 | 分区里与线无重叠的区域会消失，某些分区可能没有汇总行（漏分区） |
| **Clip + Identity** | Clip 裁到分区，Identity 带回分区属性 | 每个分区都保留几何，汇总表分区行完整 |

**结论**：占用汇总必须用 Clip + Identity 组合，保证每个分区都有汇总行（即便面积=0）。

---

## 二、面积字段表达式（第 3 步核心）

面积字段 `mj_sx` 的 CalculateField 表达式分两种面积类型 × 是否扣田坎：

| 面积类型 | 表达式（!shape 属性） | 适用场景 |
|---------|---------------------|---------|
| 投影面积 | `!shape.area!` | 投影坐标系（如 4547 CGCS2000 3度带）下 ≈ 平方米 |
| 图斑面积 | `!shape.geodesicarea!` | 椭球面积，更接近三调"图斑面积"，多数国空项目要求此值 |

单位换算：表达式末尾 `/ 单位系数`（系数是除数）：

| 单位 | 系数（除数） | 备注 |
|------|------------|------|
| 平方米 | 1 | 默认 |
| 公顷 | 10000 | 国空成果表常用 |
| 平方公里 | 1000000 | |
| 亩 | 666.66667 | 农业口常用，注意是除数不是乘数 |

### 永农扣田坎特例（仅 jbnt 线）

永久基本农田（jbnt）的面积要扣田坎系数 KCXS：

| 线 | 表达式 |
|----|--------|
| 开发边界 kfbj | `!shape.geodesicarea! / 系数` |
| **永久基本农田 jbnt** | `!shape.geodesicarea! * (1 - !KCXS!) / 系数` |
| 生态红线 sthx | `!shape.geodesicarea! / 系数` |

**KCXS 校验硬约束**（来自 SQSXStatistics `CheckData`）：
- 永农图层必须有 `DLMC`（地类名称）和 `KCXS`（田坎系数）字段
- 凡 `DLMC IN ('旱地','水田','水浇地')`（耕地地类）的图斑，`KCXS` 不能为空
- 不满足上述条件应报错中止，不能强行扣田坎（会得到 NaN/0）

> 注意：CCTool 原实现对整个 jbnt 层都乘 `(1-KCXS)`，非耕地地类的 KCXS 若为空会让表达式出错。实际数据里非耕地地类的 KCXS 一般填 0 或不参与，本项目脚本照原逻辑实现并加预检。

---

## 三、汇总字典与 Excel 填充

Statistics 输出表结构（以 zone_field=MC 为例）：

| MC（分区名） | SUM_mj_sx（面积和） |
|------------|-------------------|
| 城镇集中区 | 123.45 |
| 乡村发展区 | 67.89 |
| ... | ... |

读取成字典 `{分区名: 面积}`（含末尾"合计"行）后，按 Excel B 列分区名匹配填入：

| 三线 | 填入 Excel 列 |
|------|-------------|
| 开发边界 kfbj | C 列（第 3 列） |
| 永农 jbnt | D 列（第 4 列） |
| 生态红线 sthx | E 列（第 5 列） |

"合计"行 = 各分区面积求和，填入末行。详见 `output-tables.md`。

---

## 四、辅助算子链（图层 × 多面占比字段，对应 IntersectStatistics）

给目标图层逐个叠加多个面图层，追加 `<标记>MJ`（重叠面积）+ `<标记>ZB`（占比）两字段：

| 步 | 算子 | 作用 |
|----|------|------|
| 1 | AddField + CalculateField | 给 origin 加临时 ID 字段（= OBJECTID） |
| 2 | Intersect([origin, overlay]) | 求交得到重叠几何 |
| 3 | AddField + CalculateField | 算重叠面积 `!shape.area!` |
| 4 | Statistics(SUM 面积标记, by ID) | 按要素 ID 汇总重叠面积 |
| 5 | AlterField / JoinField | 把 SUM 字段改名 `<标记>MJ` 并连回 origin |
| 6 | CalculateField `<标记>ZB` | `round(MJ / Shape.Area * 比例, zb_digit)`，比例=100(百分数)/1(小数) |
| 7 | CalculateField `<标记>MJ` | `round(MJ / 单位系数, mj_digit)`，换算单位 |

**关键顺序**：先算 ZB（占比，用未换算的 MJ），再换算 MJ（单位系数）。顺序反了会让 ZB 用错单位基准。

> 注：这里 Intersect 直接求交是 OK 的——因为目标是为每个 origin 要素算"它被多少 overlay 覆盖"，不需要保留非重叠要素。与主算子链的 Clip+Identity 是不同场景。

---

## 五、面积类型决策点

| 决策 | 选择 | 依据 |
|------|------|------|
| 投影 vs 椭球 | 多数选**椭球**（图斑面积 `!shape.geodesicarea!`） | 国空成果要求与三调图斑面积一致；投影面积在地理坐标系下是平方度，无意义 |
| 地理坐标系(4490)怎么办 | 用 `!shape.geodesicarea!` 或脚本里 `geometry.getArea('GEODESIC','SQUAREMETERS')` | `!shape.area!` 在地理坐标系下是平方度（~0.0000X），会得到≈0 |
| 投影坐标系(4547等) | `!shape.area!` 或 `!shape.geodesicarea!` 都可 | 投影面积 ≈ 椭球面积（差异在投影变形量级） |

---

## 六、常见坑（来自 CCTool 探索 + B1/B2/B3 经验）

1. **不要用直接 Intersect 做分区占用汇总**：会漏分区。用 Clip+Identity。
2. **永农扣田坎仅 jbnt 线**：kfbj/sthx 不扣 KCXS。
3. **亩是除数**：`面积 / 666.66667`，不是 `面积 * 666.67`。
4. **面积类型看项目要求**：地理坐标系必须用椭球面积。
5. **Excel 全程 ws.cell(row,col,value)**：不混用 ws.append()（B1 踩过 openpyxl 游标错位）。
6. **占位符 @@@@**：CCTool 模板表头是 `城镇开发边界面积(@@@@)`，运行时把 `@@@@` 换成实际单位名。本 skill 脚本用 `make_header(前缀, 单位)` 生成。
