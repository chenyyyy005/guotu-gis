# 村庄规划建库质检规则

> **来源**：CCTool（开源 LGPL-3.0）`Scripts/Village/Prepare/VgCheckData.cs`、
> `VgCheckGeometry.cs` + `VG.cs` 的 GKBJ 质检算法（碎斑 Eliminate + 集中区递归）。
> 对应脚本：`scripts/village_build/check_village_gdb.py`（字段完整性+几何质量+图数一致）。

## 目录

- [一、质检三段式总览](#一质检三段式总览)
- [二、A. 数据完整性检查](#二a-数据完整性检查)
- [三、B. 几何质量检查](#三b-几何质量检查)
- [四、C. GKBJ 管控边界专项质检（核心算法）⭐](#四c-gkbj-管控边界专项质检核心算法)
- [五、图数一致性检查](#五图数一致性检查)
- [六、常用质检命令](#六常用质检命令)
- [七、质检通过标准（验收）](#七质检通过标准验收)

---

## 一、质检三段式总览

| 阶段 | 检查内容 | 对应 CCTool | 严重度 |
|------|----------|-------------|--------|
| **A. 数据完整性**（建库前） | 图层/字段/Excel 指标项是否齐全 | VgCheckData.cs | 红/橙 |
| **B. 几何质量**（建库前/后） | 自相交/空几何/短段/拓扑 | VgCheckGeometry.cs | 红 |
| **C. GKBJ 专项**（建库中） | 碎斑 Eliminate + 集中区面积占比 | VG.cs:581-923 | 关键 |

---

## 二、A. 数据完整性检查

### 2.1 文件级（红色=必须）

- 缺少文件夹 `1-输入文件` → 红
- 缺少村规 Excel（指标项表）→ 红
- 缺少村规 GDB（现状/规划数据）→ 红

### 2.2 Excel 指标项（必备 7 项）

| 指标项 | 缺失/为空 |
|--------|-----------|
| 村庄名称 | 红（通用模板通常含 市/县/实验区/区 行政区划字样，按地方规程核对） |
| 村庄类型 | 红 |
| 规划期限 | 红 |
| 现状人口 | 红 |
| 规划人口 | 红 |
| 现状自然和文化遗产 | 红 |
| 规划自然和文化遗产 | 红 |

### 2.3 要素类必备（6 个图层）

| 图层 | 缺失 |
|------|------|
| 现状用地 | 红 |
| 规划用地 | 红 |
| 现状公服 | 红 |
| 规划公服 | 红 |
| 永久基本农田 | 橙（弱提示） |
| 生态保护红线 | 橙（弱提示） |

### 2.4 字段必备（按图层）

| 图层 | 必备字段 |
|------|----------|
| 现状用地 | ZLDWDM, ZLDWMC, JQDLBM, JQDLMC, CZCSXM |
| 规划用地 | GHDLBM, GHDLMC, SSBJLX |
| 现状公服 | SSLXMC |
| 规划公服 | GHSSLXMC |
| 文保 | LSWHLX, JBDM |

### 2.5 坐标系一致性

永久基本农田 / 生态保护红线的 SpatialReference **必须与"现状用地"（三调坐标系）一致**。

---

## 三、B. 几何质量检查

### 3.1 按图层检查项

| 图层 | 几何 | 检查项 |
|------|------|--------|
| 现状用地（Polygon） | 面 | 要素类型 + 几何错误 + 拓扑（重叠/空隙） |
| 规划用地（Polygon） | 面 | 要素类型 + 几何错误 + 拓扑 |
| 现状公服（Point） | 点 | 仅要素类型 |
| 规划公服（Point） | 点 | 仅要素类型 |
| 文保（Polygon） | 面 | 要素类型 + 几何错误 + 拓扑 |

### 3.2 几何错误（CheckGeometry）

用 `arcpy.CheckGeometry_management` 检查：
- 自相交（self intersection）
- 空几何（empty geometry）
- 短段（short segment）
- 其他几何异常

### 3.3 面层拓扑规则

| 规则 | 说明 |
|------|------|
| `Must Not Overlap (Area)` | 面层不能重叠（TopErr_poly） |
| `Must Not Have Gaps (Area)` | 面层不能有空隙（TopErr_line，>1 即报错） |

> 实现提示：拓扑检查需先建拓扑（CreateTopology）→ AddFeatureClass → AddRule → Validate。

---

## 四、C. GKBJ 管控边界专项质检（核心算法）⭐

GKBJ（管控边界）是村规建库**最复杂**的图层，质检算法分三段。

### 4.1 边界类型构建

```
1. Dissolve(现状用地) → 村庄边界 tem_bj
2. Clip(生态保护红线, tem_bj) → tem_sthx     # 生态红线裁到村内
   Clip(永久基本农田, tem_bj) → tem_jbnt      # 永农裁到村内
   （缺失则用空要素占位）
3. 规划用地 通过 "用地用海代码_管控分区.xlsx" 映射：
   GHDLBM → GKBJLXMC（管控分区类型名）
4. Update 叠加：
   Update(规划用地, 生态红线) → tem_gk1   # 生态红线优先擦除
   永农的 BSM 清空
   Update(tem_gk1, 永农) → tem_gk2        # 永农次之
5. 逐行读 SSBJLX：
   "Z" → GKBJLXMC = "城镇空间"
   "T" → GKBJLXMC = "村庄弹性发展区"
```

### 4.2 碎斑融合（Eliminate 两级默认参考阈值）

> 下述 `16㎡` / `1㎡` 为 CCTool 通用版默认参考阈值，非全国统一强制值；实际执行时应按所在省/市村规质检细则调整。

```
Dissolve(tem_gk2 → tem_gk3, by="GKBJLXMC")          # 按边界类型融合
MultipartToSinglepart(tem_gk3 → tem_gk4)            # 转单部件

# 第一级：默认参考 16 m² 以下碎斑（可按地方规程调整），仅对非保护区处理
Eliminate(tem_gk4 → tem_gk5,
    selection="SHAPE_Area < 16",
    exclude="GKBJLXMC IN ('生态保护红线','永久基本农田')")

# 第二级：默认参考 1 m² 以下全部碎斑（可按地方规程调整）
Eliminate(tem_gk5 → tem_gk6, selection="SHAPE_Area < 1")
```

> **Eliminate 语义**：把选中的小图斑合并到面积最大的相邻图斑（按 GKBJLXMC 分组）。
> arcpy 实现：`arcpy.management.Eliminate(in_fc, out_fc, selection_condition, condition)`。

### 4.3 集中区面积 80%-100% 递归判断（最难）

**业务规则**：村庄集中建设区面积必须控制在"村庄建设用地总面积"的 80%-100% 之间。

**算法**（`DissolveGKBJ` + `ReDissolve`，VG.cs:887-923）：

```
# 第一步：算 mark_area（村庄建设用地总面积 = 集中区上限，对应 100%）
CalculateYD(规划用地, GHDLBM)              # 按村庄功能汇总
筛选 12 类建设用地（居住/公服/商服/工业/仓储/道路/交通场站/
                    其他交通/公用设施/绿地开敞/留白/空闲）
Statistics 求和 → mark_area

# 第二步：递归消除，直到集中区面积 ≤ mark_area
def ReDissolve(fc, mark_area, increase_area=50):
    area = Statistics(fc, "GKBJLXMC='村庄集中建设区'", "SUM(Shape_Area)")
    if area <= mark_area:
        return                              # 已合规（≤100%，反向满足≥80%）
    # 把集中区里小于阈值的碎斑并入相邻保护区
    Eliminate(fc,
        select="GKBJLXMC='村庄集中建设区' AND Shape_Area < increase_area",
        exclude="GKBJLXMC IN ('生态保护红线','永久基本农田')")
    ReDissolve(fc, mark_area, increase_area + 50)   # 阈值每次 +50 递归
```

**算法本质**：
- `mark_area` = 村庄建设用地总面积（集中区的合规上限，对应占比 100%）
- 集中区面积若超过 mark_area，就按可调步长（CCTool 默认 `+50㎡`：50→100→150→200…，可按项目尺度调整）递增 Eliminate 面积阈值，
  把集中区里的小碎斑并入相邻生态/永农，使集中区面积逐步收敛到 ≤ mark_area
- "80%"是规划指标质检下限（集中区占建设用地不低于 80%），代码用 ≤100% 的上限控制反向满足

### 4.4 GKBJ 最终字段写

```
Append(tem_gk6 → GKBJ)                       # 追加到空库 GKBJ
属性映射 管控边界表.xlsx：GKBJLXMC → GKBJLXDM  # 名称查代码
逐行写：BSM、YSDM=2003020710、MJ=round(SHAPE_Area,2)
```

---

## 五、图数一致性检查

- 每个要素类的记录数 > 0（空图层警告）
- 有记录但几何为空（警告）
- 表与要素类数量是否匹配（如 GHZBB 应有指标行）

---

## 六、常用质检命令

### 快速字段+几何质检（本 skill 的脚本）

```powershell
python scripts/village_build/check_village_gdb.py --gdb "<村庄规划数据库.gdb 全路径>" --table-gdb "<规划表格.gdb 全路径>"
```

### ArcGIS Pro 内置质检（通过 ArcPy 执行）

```python
# 几何检查
arcpy.management.CheckGeometry(in_features, out_table)

# 建拓扑查重叠/空隙
arcpy.CreateTopology_management(...)
arcpy.AddFeatureClassToTopology_management(...)
arcpy.AddRuleToTopology_management(..., "Must Not Overlap (Area)")
arcpy.ValidateTopology_management(...)
```

---

## 七、质检通过标准（验收）

- [ ] 6 个必备图层齐全（永农/生态红线可选）
- [ ] 各图层必备字段齐全（名称/类型正确）
- [ ] 现状/规划用地几何无错误（CheckGeometry = 0）
- [ ] 现状/规划用地无重叠/空隙（拓扑通过）
- [ ] GKBJ 碎斑已按项目/地方规程阈值完成 Eliminate（默认参考：`<1m²` 全清、`<16m²` 非保护区清）
- [ ] GKBJ 集中区面积 ≤ 建设用地总面积（占比 ≤100%）
- [ ] 4 张成果表生成且数值合理（总计行 = 各类求和）
