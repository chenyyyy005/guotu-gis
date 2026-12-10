# 几何问题阈值规程表

本文件是本 skill 的核心壁垒：每类几何问题"多严重才算问题"的阈值。AI 写得出检查代码，但不知道用什么阈值——本表说明每类阈值的含义与 CCTool 参考值。

阈值来源：CCTool 源码 UI 默认值（`Scripts/DataPross/FeatureCheck/*.xaml.cs` 的 `ReadValueFromReg("xxx", "默认值")`），仅作参考基线。

> **⚠️ 本 skill 不做行业规程预设**：所有阈值由用户根据项目规程自行指定，脚本按传入值执行；未传入阈值的检查项自动跳过并在报告中标明。CCTool 默认值不等于任何现行规程要求，请勿直接照用。

---

## 一、阈值总表（按问题类型）

| 问题类型 | CCTool 默认（参考） | 单位 | 说明 |
|---------|--------------------|------|------|
| **内空洞最小面积** | **100** | 平方米 | 小于此值的空洞建议消除（EliminatePolygonPart） |
| **狭窄部位最小宽度** | **1** | 米 | 面在某处收窄成细颈，宽度小于此值报为狭窄部位。需 IdentifyNarrowPolygons（扩展）或形状指数近似 |
| **重叠点容差** | **3 位小数** | 小数位 | 折点坐标四舍五入到 N 位小数后，相同坐标视为重叠点。投影坐标（米）3 位 = 毫米级精度 |
| **锐角阈值** | 无（UI 填） | 度 | 面折点内角小于此值报为锐角（尖角）。由用户指定 |
| **短段长度** | 无（UI 填） | 米 | 相邻折点间距小于此值报为短段（短边）。由用户指定 |
| **狭长面形状指数** | `4πA/L²` 计算 | 无量纲 | 形状指数 < 此值报为狭长面。圆形=1（最紧凑），越狭长越接近 0。由用户指定 |
| **碎图斑最小面积** | 无（UI 填） | 平方米 | 面积小于此值的整个图斑报为碎图斑。由用户指定 |
| **弧段** | 无阈值 | — | 检测 EllipticArcSegment（椭圆弧段）。存在即报，无阈值（弧段在上报系统中常需加密为折线） |
| **多部件** | 无阈值 | — | 检测面要素是否含多个外环（multipart）。存在即报（上报通常要求单部件） |

---

## 二、各问题详解

### 2.1 内空洞（Hole）

**定义**：面要素内部的"洞"（内环围成的空白区域）。由内环（逆时针）判定。

**判定算法**（来自 CCTool SearchHole）：
1. 取面的所有环（外环 + 内环）。
2. 判定每个环的顺逆时针（`IsClockwise`）：外环顺时针，内环逆时针。
3. 逆时针的环 = 内空洞。计算其面积 `abs(hole.Area)`。
4. 若 `holeArea <= miniArea`（或不过滤面积，报所有空洞），该要素标记为"含空洞"。

**阈值选择**：由用户指定（CCTool 参考值 100㎡）。小空洞（如拓扑运算产生的 1~10㎡ 碎洞）通常必须消除，具体按项目规程。

**修复**：GP `EliminatePolygonPart`（按面积阈值消除内空洞，`condition="CONTAINED_ONLY"`）。

### 2.2 狭窄部位（Narrow Part / 细颈）

**定义**：面在某处"收窄"成细颈（如哑铃形的中间连接部）。比"狭长面"（整体细长）更精细。

**判定算法**（来自 CCTool SearchNarrowPart，两次精筛）：
1. 调 GP `topographic.IdentifyNarrowPolygons`（Defense/Production Mapping 扩展），参数 `minWidth` / `minLength` / `taper=0`。
2. 第一次识别后，按 `split_type IN (0,2)` 筛选狭窄结果。
3. 对第一次结果**再跑一次** IdentifyNarrowPolygons 精筛（消除误判）。
4. 保留源面 FID（`SRC_FID` 字段）以便追溯。

**阈值选择**：由用户指定（CCTool 参考值 1 米）。宽度小于该值的部位报为狭窄。

**扩展依赖与回退**：
- `IdentifyNarrowPolygons` 属 Esri Defense Mapping / Production Mapping 扩展，标准 ArcGIS Pro 不一定带。
- **无扩展时回退**：用狭长面形状指数近似（对每个面算 `4πA/L²`，低于可配置阈值 `--fallback-index` [默认 `0.3`，按项目规程调整] 的视为可能含狭窄部位）。这是粗筛，**可能漏报真正的局部细颈**（整体不狭长但局部收窄的面）；`check_narrow_part.py` 的 `--min-width` 为必填参数（不做静默行业阈值预设）。精确检查必须装扩展。

### 2.3 重叠点（Overlap Point / 重复折点）

**定义**：同一面要素内，折点坐标在容差范围内重复（如两个相邻折点几乎重合）。

**判定算法**（来自 CCTool SearchOverlapPoint）：
1. 取面所有折点坐标，四舍五入到 N 位小数（默认 3 位）。
2. 坐标转字符串 `"x+y"`，`GroupBy` 找 `Count > 1` 的即为重叠点。

**阈值选择**：
- CCTool 参考值 3 位小数。投影坐标（米）3 位 = 毫米级，即"两个折点距离 < 0.0005m 视为重叠"。
- 地理坐标（经纬度）需更多小数位（6 位 ≈ 厘米级）。

**修复**：清除重复点（arcpy 的 `geometry` 对象无直接"清重复点"方法，需用游标重建几何：遍历折点，跳过与前一点距离 < 容差的点，重建 Polygon）。

### 2.4 锐角（Acute Angle / 尖角）

**定义**：面折点的内角小于阈值（如 ≤10°），形成尖刺。

**判定算法**（来自 CCTool FindAcuteAngle / HandleAcuteAngle.EnumerateAngles）：
1. 对每个环，取折点序列，首尾各补一个点（形成闭合三点滑动窗口）。
2. 对每个折点 P2，取前一点 P1、后一点 P3：
   - `angle1 = atan2(P2.Y - P1.Y, P2.X - P1.X)`
   - `angle2 = atan2(P3.Y - P2.Y, P3.X - P2.X)`
   - `angle = abs((angle2 - angle1) * 180 / π)`
   - 若 `angle > 180`，`angle = 360 - angle`
   - **内角 = abs(180 - angle)**
3. 内角 < 阈值（如 10°）→ 该折点为锐角点。

**阈值选择**：CCTool 无默认（UI 让用户填）。由用户指定。

**修复**（来自 CCTool HandleAcuteAngle，可 Python 重实现）：
1. 复制图层（安全，`--mode copy`）。
2. 对每个锐角顶点 P2，取相邻 P1/P3：
   - 计算移动距离 `d_min = min(dist(P1,P2), dist(P3,P2), moveDistance)`。
   - 在 P2→P1 方向距 P2 为 d_min 处取点 C1，P2→P3 方向取点 C2。
   - 用 C1-C2 连线**切分（Split）**该面。
3. 切分后若选择合并（`isDeal=false`），把切下的小块并入相邻的最大面（按空间相交 + 面积最大者）。
4. 若不合并（`isDeal=true`），标记锐角图斑供人工处理。

> **注意**：CCTool 源码 `HandleAcuteAngle.xaml.cs` 虽 `using ArcGIS.Core.Internal.Geometry`，但实际核心用的是公开的 `GeometryEngine.Intersection/Intersects` + `EditOperation.Split/Merge` + `Math.Atan2`，**Python/arcpy 可等价重实现**（用 arcpy 编辑游标 + 几何运算）。"内部 API 不可移植"的担忧在本工具上不成立——那是未清理的 using。

### 2.5 短段（Short Line / 短边）

**定义**：相邻折点间距小于阈值。

**判定算法**（来自 CCTool SearchShortLine）：遍历面的所有 Segment，`segment.Length < len` 即为短段。

**阈值选择**：CCTool 无默认（UI 填）。由用户指定。

**修复**：arcpy 无直接"合并近点"GP，需用游标遍历折点，跳过与前一点距离 < 阈值的点，重建几何（与"清重叠点"类似但用长度阈值）。

### 2.6 狭长面（Narrow Polygon / 整体细长）

**定义**：面整体形状细长（如长条形），用形状指数衡量。

**判定算法**（来自 CCTool SearchNarrow）：
- 形状指数 = `(area * π * 4) / (length²)` = `4πA/L²`
- 写入字段 `XCCS`，用户按值筛选（< 阈值 = 狭长）。

**形状指数含义**：
- 圆形：`4πA/L²` = `4π·πr²/(2πr)²` = 1（最紧凑）。
- 正方形：`4π·a²/(4a)²` = π/4 ≈ 0.785。
- 越狭长越接近 0。

**阈值选择**：由用户指定。

**与"狭窄部位"区别**：狭长面是**整体**细长（形状指数低），狭窄部位是**局部**收窄（整体可能不狭长）。后者需 IdentifyNarrowPolygons 精确检测。

### 2.7 弧段（Arc / 椭圆弧段）

**定义**：面/线的边是 EllipticArcSegment（椭圆弧/圆弧），而非直线段。

**判定**（来自 CCTool SearchArc）：遍历 Segment，`segment.SegmentType == EllipticArc` 即报。

**为何要查**：上报系统通常要求折线（直线段），弧段需先加密（Densify）转成短直线段。

**修复**：GP `Densify`（按偏移偏差把弧段加密为折线）。

### 2.8 多部件（Multipart / 多外环）

**定义**：面要素含多个外环（多个独立的面被打包成一个要素）。

**判定**（来自 CCTool FeatureLayerCheck.CheckPart）：取所有顺时针环（外环），`Count > 1` 即多部件。

**为何要查**：上报通常要求单部件（一个要素 = 一个面）。多部件需炸开（Multipart to Singlepart）。

### 2.9 碎图斑（Mini Area Polygon）

**定义**：整个面要素面积小于阈值（如 <100㎡），是"碎部"。

**判定**（来自 CCTool FeatureLayerCheck.CheckMiniArea）：`polygon.Area < miniArea`。

**阈值**：由用户指定。

**修复**：GP `Eliminate`（把碎面并入相邻最大面，按面积或边长规则）。

---

## 三、阈值传入方式

脚本不做行业规程预设。所有阈值由用户通过命令行显式传入：

| 参数 | 含义 | 单位 |
|------|------|------|
| `--hole-area` | 内空洞面积阈值 | 平方米 |
| `--narrow-width` | 狭窄部位宽度（供 check_narrow_part.py） | 米 |
| `--overlap-digit` | 重叠点容差（坐标四舍五入小数位） | 位 |
| `--acute-angle` | 锐角阈值 | 度 |
| `--short-len` | 短段长度阈值 | 米 |
| `--narrow-index` | 狭长面形状指数阈值 | 无量纲 |
| `--mini-area` | 碎图斑面积阈值 | 平方米 |

- `check_geometry_all.py`：未传入阈值的检查项自动跳过，并在报告中标明。
- `fix_geometry.py`：某修复项所需阈值缺失时，该修复项自动跳过并提示。
- 拿不准阈值时，建议先按项目规程查证，不要直接沿用 CCTool 默认值。

---

## 四、坐标系注意事项

- **距离/面积类阈值**（短段、狭窄宽度、空洞面积、碎图斑）基于**米/平方米**，要求投影坐标系。
- **地理坐标系**（经纬度）下，1° ≈ 111km，上述米级阈值会变成极小的度数，失真严重。脚本检测到地理坐标系会**预警并中止**，要求先投影（GP `Project`）。
- **角度类阈值**（锐角）与坐标系无关（纯几何角度），地理坐标系也能查。
- **重叠点容差**（小数位）与坐标系无关，但投影用 3 位（毫米级），地理建议 6 位（厘米级）。
