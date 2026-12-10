# 问题类型 → GP 工具 → 参数 映射表

本文件给出每类几何问题对应的 GP 工具（arcpy 调用）及关键参数。修复脚本 `scripts/geometry/fix_geometry.py` 按此映射分发。

## 目录

- [一、映射总表](#一映射总表)
- [二、各 GP 工具详解与 arcpy 调用范例](#二各-gp-工具详解与-arcpy-调用范例)
- [三、无直接 GP 的问题（需游标自定义实现）](#三无直接-gp-的问题需游标自定义实现)
- [四、修复脚本 `--fix` 参数对应](#四修复脚本---fix-参数对应)

---

## 一、映射总表

| 问题类型 | 检查手段 | 修复 GP 工具 | arcpy 模块 | 关键参数 |
|---------|---------|------------|-----------|---------|
| 自相交 / 自重叠 / 空几何 / 坏折点 / 短线段（GP 内置） | `CheckGeometry` | `RepairGeometry` | `arcpy.management` | `validate_method="ESRI"` |
| 内空洞 | 自定义（顺逆时针判定） | `EliminatePolygonPart` | `arcpy.management` | `condition="CONTAINED_ONLY"`, `area`/`part_option` |
| 碎图斑（整面太小） | 自定义（面积阈值） | `Eliminate` | `arcpy.management` | `selection="AREA"`, `exclusion` 可选 |
| 弧段 | 自定义（SegmentType 判定） | `Densify` | `arcpy.editing` | `densification_method="OFFSET"`, `max_deviation` |
| 重叠点 | 自定义（坐标容差 GroupBy） | （无直接 GP）游标重建几何 | `arcpy.da.InsertCursor` | 容差阈值 |
| 短段 | 自定义（Segment.Length 阈值） | （无直接 GP）游标重建几何 | `arcpy.da.InsertCursor` | 长度阈值 |
| 锐角 | 自定义（atan2 角度计算） | （无直接 GP）编辑切分 | `arcpy.da.Editor` + 几何运算 | 角度阈值 + 移动距离 |
| 狭长面 | 自定义（形状指数 `4πA/L²`） | （报告为主，修靠 Eliminate/Merge） | — | 形状指数阈值 |
| 狭窄部位 | `IdentifyNarrowPolygons`（需扩展） | （报告为主） | `arcpy.topographic` | `min_width`, `min_length`, `taper` |

---

## 二、各 GP 工具详解与 arcpy 调用范例

### 2.1 CheckGeometry / RepairGeometry（标准，最常用）

**CheckGeometry**：检测要素类的几何问题，输出到表。检测项（ESRI 方法）：
- `Short segment` 短线段
- `Null geometry` 空几何
- `Self-intersection` 自相交（环自交）
- `Incorrect ring ordering` 环顺序错误
- `Self overlap` 自重叠
- `Incorrect segment orientation` 段方向错误
- `Duplicate vertex` 重复折点
- `Unclosed ring` 未闭合环
- `Empty part` 空部件

```python
import arcpy
# 检查（输出到表）
out_table = r"D:/x.gdb/check_result_table"
arcpy.management.CheckGeometry(in_features=r"D:/x.gdb/地块面", out_table=out_table)
# 结果表字段：FEATURE_ID（要素OID）, PROBLEM（问题类型）

# 修复（直接改原图层，谨慎！建议先备份）
arcpy.management.RepairGeometry(in_features=r"D:/x.gdb/地块面", delete_null=True, validate_method="ESRI")
```

> **注意**：`RepairGeometry` 默认 `delete_null=True`（删除空几何要素），不可逆。修复脚本默认 `--mode copy`（先复制再修）。

### 2.2 EliminatePolygonPart（消除内空洞）

消除面内的空洞（内环），按面积或百分比阈值。

```python
import arcpy
# 消除 < 100 平方米的内空洞
arcpy.management.EliminatePolygonPart(
    in_features=r"D:/x.gdb/地块面",
    out_feature_class=r"D:/x.gdb/地块面_消除空洞",
    condition="AREA",               # 按面积消除（ArcGIS Pro 3.x 参数名）
    part_area=100,                  # < 此面积（平方米）的部分被消除
    part_option="CONTAINED_ONLY"    # 只消除完全包含的洞（CONTAINED_ONLY 或 ANY）
)
```

> **注意**：ArcGIS Pro 3.x 的 `EliminatePolygonPart` 参数名为 `part_area` / `part_area_percent` / `part_option`（不是旧版的 `area`/`percentage`/`length`）。`condition` 取值为 `AREA`/`PERCENT`/`AREA_AND_PERCENT`/`AREA_OR_PERCENT`。

### 2.3 Eliminate（消除碎图斑）

把碎面（小面积）并入相邻的、面积最大的面。

```python
import arcpy
# 消除面积 < 100 平方米的碎图斑（并入相邻最大面）
arcpy.management.Eliminate(
    in_features=r"D:/x.gdb/地块面",   # 需先 Select 出碎面，或整个图层
    out_feature_class=r"D:/x.gdb/地块面_消碎",
    selection="AREA",              # 按面积选碎面
    ex_expression="AREA < 100",    # 排除条件（保留大于此值的）
    ex_values=None,
    # 2.x: 也可不写 ex_expression，直接靠 selection
)
```

> **注意**：`Eliminate` 要求输入是要素图层（Layer）且通常需先 Select。脚本会自动处理。

### 2.4 Densify（加密弧段）

把弧段（EllipticArc）加密为短直线段（折线），上报系统通常要求折线。

```python
import arcpy
# 按偏移偏差 0.1 米加密
arcpy.editing.Densify(
    in_features=r"D:/x.gdb/地块面",
    densification_method="OFFSET",  # OFFSET=按偏移偏差
    max_deviation=0.1              # 最大偏差（米）
)
```

### 2.5 IdentifyNarrowPolygons（狭窄部位，需扩展）

> 属 `arcpy.topographic` 模块（Defense Mapping / Production Mapping 扩展）。标准 ArcGIS Pro 不一定带。

```python
import arcpy
# 探测扩展可用性
def has_topographic():
    try:
        # 尝试访问 topographic 工具箱的 IdentifyNarrowPolygons
        arcpy.topographic.IdentifyNarrowPolygons(
            in_features=r"D:/x.gdb/地块面",
            out_feature_class=r"D:/x.gdb/地块面_狭窄部位",
            minimum_width="1 Meters",       # 最小宽度（线性单位）
            minimum_length="1 Meters",      # 最小长度
            taper_length="0 Meters"         # 锥化长度
        )
        return True
    except Exception:
        return False
```

> **无扩展回退**：用形状指数 `4πA/L²` 近似（见 `check-thresholds.md` §2.2 与 §2.6）。

---

## 三、无直接 GP 的问题（需游标自定义实现）

### 3.1 重叠点清除（清重复折点）

arcpy 无直接"清重复点"GP，需用游标重建几何：

```python
import arcpy
tolerance = 0.001  # 容差（米），相当于 3 位小数
in_fc = r"D:/x.gdb/地块面"

with arcpy.da.UpdateCursor(in_fc, ["OID@", "SHAPE@"]) as cur:
    for oid, geom in cur:
        if geom is None or geom.isEmpty:
            continue
        new_parts = []
        for part in geom:  # 遍历每个部件
            new_pts = []
            prev = None
            for pt in part:  # 遍历折点
                if pt is None:
                    continue
                if prev is not None:
                    dx = pt.X - prev.X
                    dy = pt.Y - prev.Y
                    if (dx*dx + dy*dy) ** 0.5 < tolerance:
                        continue  # 跳过重复点
                new_pts.append(pt)
                prev = pt
            if new_pts:
                new_parts.append(arcpy.Array(new_pts))
        if new_parts:
            new_geom = arcpy.Polygon(arcpy.Array(new_parts), geom.spatialReference)
            cur.updateRow([oid, new_geom])
```

### 3.2 短段清除（合并近点）

与重叠点清除算法相同，只是阈值用短段长度（如 0.5m）而非小数容差。

### 3.3 锐角切分（编辑操作）

CCTool 的锐角修复（削尖切分 + 可选合并）较复杂，核心步骤（Python 可等价实现）：

```python
import arcpy, math

def calc_inner_angle(p1, p2, p3):
    """三点内角（度），p2 是顶点"""
    a1 = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
    a2 = math.atan2(p3.Y - p2.Y, p3.X - p2.X)
    ang = abs((a2 - a1) * 180 / math.pi)
    if ang > 180:
        ang = 360 - ang
    return abs(180 - ang)

def point_on_line(from_pt, to_pt, distance):
    """从 from_pt 沿 to_pt 方向走 distance 的点"""
    dx = to_pt.X - from_pt.X
    dy = to_pt.Y - from_pt.Y
    d = (dx*dx + dy*dy) ** 0.5
    if d <= 0:
        return None
    return arcpy.Point(from_pt.X + distance * dx / d, from_pt.Y + distance * dy / d)

# 锐角切分流程：
# 1. 复制图层（--mode copy）
# 2. 开编辑会话（arcpy.da.Editor）
# 3. 遍历每个面，找内角 < 阈值的折点 P2
# 4. 取相邻 P1/P3，算 d_min = min(dist(P1,P2), dist(P3,P2), moveDistance)
# 5. 在 P2→P1 方向距 P2 为 d_min 处取 C1，P2→P3 方向取 C2
# 6. 用 C1-C2 连线切分（Split）该面
# 7.（可选）切下的小块并入相邻最大面（按空间相交 + 面积最大者）
```

> **注意**：锐角切分是破坏性操作，务必 `--mode copy`。完整实现见 `scripts/geometry/fix_geometry.py` 的 `fix_acute_angle` 函数。

---

## 四、修复脚本 `--fix` 参数对应

`fix_geometry.py` 的 `--fix` 接受逗号分隔的问题类型，按本表映射分发：

| `--fix` 值 | 对应修复 | GP/方法 |
|-----------|---------|---------|
| `selfintersect` | 自相交/坏折点/空几何/短段(GP) | `RepairGeometry` |
| `hole` | 内空洞 | `EliminatePolygonPart` |
| `minipolygon` | 碎图斑 | `Eliminate` |
| `arc` | 弧段 | `Densify` |
| `overlap-point` | 重叠点 | 游标重建几何 |
| `short-segment` | 短段（自定义阈值） | 游标重建几何 |
| `acute-angle` | 锐角 | 编辑切分（`move-distance` 参数） |

示例：`--fix selfintersect,hole,overlap-point` 修三类问题。
