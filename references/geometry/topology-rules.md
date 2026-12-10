# 拓扑规则集与检查 SOP

本文件给出 arcpy 拓扑检查的标准规则清单与执行 SOP（标准操作流程），供通过 ArcPy 按需生成拓扑检查代码。拓扑规则组合多变，不适合固化成单一脚本。

---

## 一、支持的拓扑规则（6 条）

来自 CCTool `TopologySet.xaml.cs` 的 `ChangeRule` 映射，按几何类型分组：

### 面图层（Polygon）

| 规则中文名 | arcpy 规则名 | 检测什么 |
|-----------|-------------|---------|
| 不能重叠（面） | `Must Not Overlap (Area)` | 面与面之间有重叠区域 |
| 不能有空隙 | `Must Not Have Gaps (Area)` | 面图层整体有缝隙（未铺满） |

### 线图层（Polyline）

| 规则中文名 | arcpy 规则名 | 检测什么 |
|-----------|-------------|---------|
| 不能重叠（线） | `Must Not Overlap (Line)` | 线与线重叠 |
| 不能相交 | `Must Not Intersect (Line)` | 线与线相交（非端点处） |
| 不能有悬挂点 | `Must Not Have Dangles (Line)` | 线端点未连接到其他线（悬挂） |
| 不能有伪结点 | `Must Not Have Pseudo-Nodes (Line)` | 线端点只连接一条线（伪节点，应合并） |

---

## 二、拓扑检查 SOP（标准操作流程）

来自 CCTool `PolygonTopology.cs` / `PolylineTopology.cs` 的工作流，arcpy 等价实现：

### 步骤 1：建要素数据集 + 导入数据

拓扑规则要求数据在同一要素数据集（Feature Dataset）内，且共享坐标系。

```python
import arcpy

gdb = r"D:/x.gdb"
dataset_name = "Top2Check"
fc_name = "top_fc"
sr = arcpy.Describe(r"D:/x.gdb/地块面").spatialReference

# 建要素数据集（用源数据坐标系）
arcpy.management.CreateFeatureDataset(gdb, dataset_name, sr)
dataset_path = f"{gdb}/{dataset_name}"
fc_path = f"{dataset_path}/{fc_name}"

# 把待检数据复制进数据集
arcpy.management.CopyFeatures(r"D:/x.gdb/地块面", fc_path)
```

### 步骤 2：建拓扑 + 加规则

```python
top_name = "Topology"
top_path = f"{dataset_path}/{top_name}"

# 建拓扑（无需指定集群容差，用默认）
arcpy.management.CreateTopology(dataset_path, top_name)
# 把要素类加入拓扑
arcpy.management.AddFeatureClassToTopology(top_path, fc_path)

# 加规则（按需选）
rules_to_add = [
    "Must Not Overlap (Area)",   # 面重叠
    # "Must Not Have Gaps (Area)",  # 面缝隙（按需）
    # 线图层用：
    # "Must Not Have Dangles (Line)",       # 悬挂
    # "Must Not Have Pseudo-Nodes (Line)",  # 伪节点
    # "Must Not Overlap (Line)",            # 线重叠
    # "Must Not Intersect (Line)",          # 线相交
]
for rule in rules_to_add:
    arcpy.management.AddRuleToTopology(top_path, rule, fc_path)
```

### 步骤 3：验证拓扑 + 导出错误

```python
# 验证拓扑（在整个范围内）
arcpy.management.ValidateTopology(top_path)

# 导出拓扑错误（生成 _point / _line / _poly 三个错误要素类）
arcpy.management.ExportTopologyErrors(top_path, gdb, "TopErr")
# 结果：TopErr_point（点错误）、TopErr_line（线错误）、TopErr_poly（面错误）
```

### 步骤 4：解析错误

```python
# 面重叠错误通常在 TopErr_poly，含字段 IsViolation / Origin
# 悬挂/伪节点错误在 TopErr_point
point_err = f"{gdb}/TopErr_point"
line_err = f"{gdb}/TopErr_line"
poly_err = f"{gdb}/TopErr_poly"

for err_fc in [point_err, line_err, poly_err]:
    if arcpy.Exists(err_fc):
        count = int(arcpy.GetCount_management(err_fc)[0])
        print(f"{err_fc}: {count} 个错误")
```

### 步骤 5：面缝隙（空隙）特殊处理

`Must Not Have Gaps` 规则导出的面错误会把"空隙"作为单独的面输出，但 CCTool 用了额外的 `GetCave` 方法（自定义实现）把缝隙提取为独立要素类。arcpy 等价：

```python
# 方案 A：直接用 ExportTopologyErrors 的 poly 输出（含缝隙面）
# 方案 B：用 SymDiff（对称差异）找未覆盖区域
#   1. 把所有面 Merge 成一个 Dissolve 后的大面
#   2. 建一个覆盖范围的"外包框"面
#   3. Erase（擦除）大面，剩下的就是缝隙
arcpy.management.Dissolve(fc_path, f"{gdb}/dissolved_all")
# （需构造范围框，此处略）
```

### 步骤 6：清理临时数据

```python
# 删除中间要素
for tmp in ["TopErr_point", "TopErr_line", "TopErr_poly"]:
    tmp_path = f"{gdb}/{tmp}"
    if arcpy.Exists(tmp_path):
        arcpy.management.Delete(tmp_path)
# 删除数据集（含拓扑和要素类）
if arcpy.Exists(dataset_path):
    arcpy.management.Delete(dataset_path)
```

---

## 三、规则名速查（arcpy 完整列表）

`AddRuleToTopology` 的 `rule_type` 参数支持的全部规则（节选，常用的标 [常用]）：

**面规则**：
- `Must Not Overlap (Area)` [常用] - 不能重叠
- `Must Be Covered By Feature Class Of (Area)` - 必须被另一面类覆盖
- `Must Cover Each Other (Area)` - 必须相互覆盖
- `Must Not Overlap With (Area)` - 不能与另一面类重叠
- `Must Be Covered By (Area)` - 必须被面覆盖
- `Boundary Must Be Covered By (Area)` - 边界必须被线覆盖
- `Area Boundary Must Be Covered By Boundary Of (Area)` - 面边界必须被另一面边界覆盖
- `Contains Point (Area)` - 必须包含点
- `Contains One Point (Area)` - 必须恰包含一个点
- `Must Not Overlap (Area)` [常用] - 不能重叠
- `Must Not Have Gaps (Area)` [常用] - 不能有空隙

**线规则**：
- `Must Not Overlap (Line)` [常用] - 不能重叠
- `Must Not Intersect (Line)` [常用] - 不能相交
- `Must Not Intersect Or Touch Interior (Line)` - 不能相交或内部接触
- `Must Not Have Dangles (Line)` [常用] - 不能有悬挂点
- `Must Not Have Pseudo-Nodes (Line)` [常用] - 不能有伪结点
- `Must Not Overlap With (Line)` - 不能与另一线类重叠
- `Must Be Covered By Feature Class Of (Line)` - 必须被另一线类覆盖
- `Must Not Self-Overlap (Line)` - 不能自重叠
- `Must Not Self-Intersect (Line)` - 不能自相交
- `Endpoint Must Be Covered By (Line)` - 端点必须被点覆盖

**点规则**（本 skill 拓扑场景较少用）：
- `Must Be Coincident With (Point)` - 必须重合
- `Must Be Disjoint (Point)` - 必须不相交
- `Must Be Covered By Boundary Of (Point)` - 必须被面边界覆盖
- `Must Be Inside (Point)` - 必须在面内

---

## 四、拓扑检查注意事项

1. **集群容差（Cluster Tolerance）**：验证时会把距离小于容差的折点 snap 到一起。默认用 XY 容差（通常很小，如 0.001m）。若需指定，在 `CreateTopology` 时传 `cluster_tolerance` 参数。
2. **要素数据集要求**：所有参与拓扑的要素类必须在**同一个要素数据集**，且坐标系一致。不同坐标系不能建拓扑。
3. **性能**：拓扑验证在大数据集上较慢，建议先 Select 出问题区域（如按属性或空间范围）再验证。
4. **错误的不可逆性**：`ValidateTopology` 不改源数据（只生成错误要素）。但修复拓扑错误（如 Eliminate 重叠面、Merge 伪节点）会改数据，需 `--mode copy`。
5. **与几何检查的关系**：拓扑检查查"要素之间"的关系（面重叠/缝隙、线悬挂/伪节点），几何检查查"单要素内部"的问题（自相交/锐角/短段）。**两者互补，都做才能全面覆盖**。
