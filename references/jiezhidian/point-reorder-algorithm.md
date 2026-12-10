# 界址点标准化重排算法（西北角起算 + 外环顺时针/内环逆时针）

> 对应 CCTool `GisExtension.cs` 的 `ReshotMapPoint`（行 90-149）+ `NWPointsFromPolygon`（行 514-545）+ `IsColckwise`（行 548-577）+ `ReversePoint`（行 580-585）。
> 本 skill 的 `scripts/jiezhidian/reorder_boundary_points.py` 是该算法的纯 Python 重写。

## 目录

- [1. 算法全景（一图看懂）](#1-算法全景一图看懂)
- [2. 关键步骤详解](#2-关键步骤详解)
- [3. 完整伪代码](#3-完整伪代码)
- [4. 验证用例（自检基准）](#4-验证用例自检基准)
- [5. 与 arcpy 几何读取的对接](#5-与-arcpy-几何读取的对接)

---

## 1. 算法全景（一图看懂）

```
输入：面要素 → 取所有 ring（外环 + 内环）
        │
        ▼
对每个 ring j：
   ┌─ 1. 取折点列表 vertices（每个 segment 的 StartPoint，不含闭合末点）
   ├─ 2. 算西北角 (XMin, YMax) = ring 的 bounding box 左上角
   ├─ 3. 找起始折点 = vertices 里距 (XMin, YMax) 欧氏距离最近的点 → targetIndex
   ├─ 4. 重排：newVertices = vertices[targetIndex:] + vertices[:targetIndex]
   ├─ 5. 鞋带公式判向：
   │      有符号面积 > 0 → 逆时针
   │      有符号面积 < 0 → 顺时针
   ├─ 6. 方向校正：
   │      外环(j==0)：要求顺时针，逆时针则反转
   │      内环(j>0)：要求逆时针，顺时针则反转
   └─ 7. 闭合：newVertices.append(newVertices[0])
        │
        ▼
输出：list[list[(x,y)]]，每子列表一个标准化后的环（闭合）
```

---

## 2. 关键步骤详解

### 2.1 取折点（MapPointsFromPolygon）

面要素的每个 ring 由若干 segment 组成，每个 segment 有 StartPoint 和 EndPoint。
取折点 = 取每个 segment 的 **StartPoint**（不含末尾闭合点，因为末 segment 的 EndPoint = 首 segment 的 StartPoint）。

| ring 类型 | segment 数 | 折点数 |
|-----------|-----------|--------|
| 三角形外环 | 3 | 3 |
| 四边形外环 | 4 | 4 |
| 带一个方形洞的外环 | 外环 4 + 内环 4 | 4 + 4 |

> 注意：ArcGIS 的 Polygon 几何里，闭合 ring 的末点 = 首点，但 `MapPointsFromPolygon` 只取 StartPoint，所以折点列表**不含重复的闭合末点**。

### 2.2 西北角（NWPointsFromPolygon）★ 最易踩坑

```
对 ring 的每个折点 (x, y)：
    XMin = min(所有 x)
    YMax = max(所有 y)
西北角 = (XMin, YMax)   # bounding box 左上角
```

**易错点**：
- ❌ 西北角 = `max(x+y)` 的点（这是常见误解）
- ✅ 西北角 = bounding box 的 (XMin, YMax)，**通常不是真实折点**

### 2.3 起始折点（距西北角最近的真实折点）

```
targetIndex = 0
minDist = +∞
for i, (x, y) in enumerate(vertices):
    dist = sqrt((x - XMin)² + (y - YMax)²)
    if dist < minDist:
        targetIndex = i
        minDist = dist
```

因为西北角本身通常不是折点（除非数据恰好对齐到 bounding box），所以要找 **最近的** 真实折点作为起点。

### 2.4 重排顺序

```
newVertices = vertices[targetIndex:] + vertices[:targetIndex]
```

把起始折点移到列表开头，其余按原相对顺序跟在后面。

### 2.5 鞋带公式判向（IsColckwise）

```
area = 0
n = len(newVertices)
for i in range(n):
    x1, y1 = newVertices[i]
    x2, y2 = newVertices[(i+1) % n]   # 末点连回首点
    area += x1 * y2 - x2 * y1

if area > 0:  → 逆时针 (return False)
if area < 0:  → 顺时针 (return True)
```

> 注意：这是 **有符号面积**（2 倍实际面积，符号表示方向）。CCTool 原始实现里 `area > 0` 判为逆时针。

### 2.6 方向校正（外环顺时针 / 内环逆时针）

| ring | 要求方向 | 实际方向 | 动作 |
|------|---------|---------|------|
| 外环 (j==0) | 顺时针 | 逆时针 | 反转 |
| 外环 (j==0) | 顺时针 | 顺时针 | 不变 |
| 内环 (j>0) | 逆时针 | 顺时针 | 反转 |
| 内环 (j>0) | 逆时针 | 逆时针 | 不变 |

### 2.7 反转保持首点不变（ReversePoint）

直接 `list.reverse()` 会把首点翻到末尾，破坏"西北角起算"的语义。CCTool 的 `ReversePoint` 做了特殊处理：

```
list.reverse()                       # 先整体反转
list.insert(0, list[-1])             # 把新末尾(=原首点)复制到开头
list.pop()                           # 删掉末尾的重复
```

效果：**首点不变，其余反序**。例如 `[A,B,C,D]` → `[A,D,C,B]`。

> 在本 skill 的 Python 实现里，由于重排后首点已是西北角起点，反转时用同样的"保持首点"逻辑，确保西北角起算的语义不丢失。

### 2.8 闭合（追加首点）

```
newVertices.append(newVertices[0])
```

每个环重排 + 校向后，在末尾追加首点形成闭合。界址点表里首点会出现两次（开头和结尾），边长最后一行 = 末点回到首点的距离。

---

## 3. 完整伪代码

```python
def reorder_polygon_rings(rings, outer_cw=True, close=True):
    """
    rings: list[list[(x,y)]]，每子列表一个环的折点（不含闭合末点）
    outer_cw: 外环是否要求顺时针（True=顺时针，行业默认）
    close: 是否在末尾追加首点闭合
    返回: list[list[(x,y)]]，标准化后的环
    """
    result = []
    for j, vertices in enumerate(rings):
        if len(vertices) < 3:
            result.append(vertices[:] + ([vertices[0]] if close else []))
            continue

        # 1. 西北角
        xmin = min(p[0] for p in vertices)
        ymax = max(p[1] for p in vertices)

        # 2. 起始折点（距西北角最近）
        target = 0
        best = float('inf')
        for i, (x, y) in enumerate(vertices):
            d = ((x - xmin) ** 2 + (y - ymax) ** 2) ** 0.5
            if d < best:
                target, best = i, d

        # 3. 重排
        reordered = vertices[target:] + vertices[:target]

        # 4. 判向 + 校向
        cw = is_clockwise(reordered)
        is_outer = (j == 0)
        want_cw = outer_cw if is_outer else (not outer_cw)
        if cw != want_cw:
            # 反转但保持首点不变（西北角起算语义）
            reordered = [reordered[0]] + list(reversed(reordered[1:]))

        # 5. 闭合
        if close:
            reordered = reordered + [reordered[0]]

        result.append(reordered)
    return result
```

---

## 4. 验证用例（自检基准）

本 skill 的 `reorder_boundary_points.py` 内置以下自检，作为算法正确性的基准：

| 用例 | 输入（折点，逆时针录入） | 期望输出（西北角起算，顺时针） |
|------|------------------------|------------------------------|
| 正方形（左下角录入） | (1,1),(5,1),(5,5),(1,5) | (1,5),(5,5),(5,1),(1,1),(1,5) |
| 不规则四边形 | (2,1),(6,2),(5,6),(1,5) | 找距(1,6)最近的点起算 |

**正方形用例详解**：
- 录入顺序 (1,1)→(5,1)→(5,5)→(1,5) 是逆时针
- 西北角 = (XMin=1, YMax=5)
- 距 (1,5) 最近的折点 = (1,5) 本身（恰好对齐），target=3
- 重排：(1,5),(1,1),(5,1),(5,5) —— 但这是逆时针，需反转
- 反转（保持首点）：(1,5),(5,5),(5,1),(1,1) —— 顺时针 ✓
- 闭合：(1,5),(5,5),(5,1),(1,1),(1,5)

---

## 5. 与 arcpy 几何读取的对接

CCTool 用 `Polygon.Parts` → 每个 `ReadOnlySegmentCollection` → 每个 `Segment.StartPoint`。
arcpy 等价：

```python
with arcpy.da.SearchCursor(fc, ["SHAPE@"]) as cur:
    for row in cur:
        polygon = row[0]
        rings = []
        for part in polygon:              # 每个 part
            pts = [(p.X, p.Y) for p in part if p is not None]
            # part 末点=首点（闭合），去重
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts = pts[:-1]
            rings.append(pts)
        reordered = reorder_polygon_rings(rings)
```

> **带洞面（多部件面）注意**：arcpy 的 `for part in polygon` 里，外环和内环都在同一个 part 迭代里，内环用 `None` 分隔或直接作为独立 part。处理时要区分外环（第一个）和内环（其余）。详见 `export_boundary_points.py` 的 `_read_rings_from_polygon`。
