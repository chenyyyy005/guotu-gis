# ezdxf 写 Hatch 填充 + DXF→DWG 转换

## 目录

- [一、为什么用 ezdxf](#一为什么用-ezdxf)
- [二、安装与环境](#二安装与环境)
- [三、DXF 版本支持](#三dxf-版本支持)
- [四、基础实体写入](#四基础实体写入)
- [五、Hatch 填充写入(核心)](#五hatch-填充写入核心)
- [六、面要素几何 → Hatch 边界(关键转换)](#六面要素几何--hatch-边界关键转换)
- [七、保存 DXF](#七保存-dxf)
- [八、DXF → DWG 转换](#八dxf--dwg-转换)
- [九、坐标系处理](#九坐标系处理)
- [十、性能与上限](#十性能与上限)
- [附:与 ACadSharp(CCTool)的 API 对应](#附与-acadsharpcctool的-api-对应)

> 本文件是 `cad-export-by-symbols` skill 的技术手册:用 `ezdxf` 库(纯 Python)写带 Hatch
> 填充的 DXF 文件,以及把 DXF 转 DWG 的方法。
> 替代 CCTool 的 ACadSharp(C# NuGet)方案 —— Python 侧无 ACadSharp 等价物。

---

## 一、为什么用 ezdxf

| 维度 | ACadSharp(CCTool 用) | ezdxf(本 skill 用) |
|------|---------------------|--------------------|
| 语言 | C#(.NET) | Python |
| 输出格式 | DWG + DXF | **仅 DXF** |
| Hatch 填充 | 支持 | 支持 |
| 真彩色(TrueColor) | 支持 | 支持 |
| 跨平台 | 仅 .NET | 纯 Python,跨平台 |
| 安装 | NuGet | `pip install ezdxf` |
| 协议 | LGPL(需 OpenDWG 联盟的 DWG 写入有版权限制) | MIT |

**核心取舍**:ezdxf 只能写 DXF,不能直接写 DWG。但 DXF 是 AutoCAD 的开放交换格式,
所有 CAD 软件(AutoCAD / CAXA / 中望 / 浩辰 / BricsCAD)都能打开和另存为 DWG。

---

## 二、安装与环境

```bash
pip install ezdxf   # 纯 Python,系统默认环境装即可(非 arcpy 环境)
```

**当前验证版本**:ezdxf 1.4.4(Python 3.13)。

**与 arcpy 共存**:arcpy conda 环境(`<your-arcpy-conda-env>`)也能装 ezdxf
(依赖 numpy/fonttools 已满足)。若脚本要同时读 GDB(用 arcpy)和写 DXF(用 ezdxf),
可在 arcpy 环境里 `pip install ezdxf` 一站式搞定。
**或**用 geopandas(pyogrio 后端,系统 Python 自带)读 GDB,完全绕开 arcpy。

---

## 三、DXF 版本支持

ezdxf 通过 `ezdxf.new(version)` 指定版本,与 CCTool 的下拉框一致:

| 显示名 | ezdxf 版本参数 | DWG 版本代号 | 备注 |
|--------|--------------|-------------|------|
| AutoCAD 2010 | `"R2010"` | AC1024 | 基础版,兼容性最好 |
| AutoCAD 2013 | `"R2013"` | AC1027 | |
| AutoCAD 2018 | `"R2018"` | AC1032 | **推荐默认**(复杂 Hatch 支持最好) |

```python
import ezdxf
doc = ezdxf.new("R2018")   # 创建 R2018 版 DXF
```

低版本(R2000 及更早)对复杂 Hatch 支持差,**建议默认 R2018**,允许用户降级。

---

## 四、基础实体写入

### 4.1 创建文档与模型空间

```python
import ezdxf
doc = ezdxf.new("R2018")
msp = doc.modelspace()   # 模型空间,所有实体加这里
```

### 4.2 边界多段线(LWPolyline,闭合)

```python
# 面要素的外环点序列 [(x1,y1), (x2,y2), ...]
ring = [(0, 0), (10, 0), (10, 6), (0, 6)]
pl = msp.add_lwpolyline(
    ring,
    dxfattribs={"layer": "FILL_RED", "closed": True}
)
```

**注意**:`closed=True` 自动闭合,不要再把首点重复加到末尾。

### 4.3 图层与真彩色(TrueColor)

CAD 的 ACI 颜色只有 256 索引色,无法精确表达 RGB。ezdxf 支持真彩色:

```python
from ezdxf.colors import RGB

# 建图层(可设 ACI 兜底色 1-255)
layer = doc.layers.add("FILL_FF0000")
layer.rgb = RGB(255, 0, 0)   # 真彩色(覆盖 ACI)

# 实体级真彩色(优先于图层)
pl.rgb = RGB(255, 0, 0)
hatch.rgb = RGB(255, 0, 0)
```

**建议**:图层和实体都设 `rgb`,保证颜色精确。CIM 颜色是 RGB(0-255 × 3),直接用 TrueColor
保留,**不要硬映射 ACI**(会失真)。

---

## 五、Hatch 填充写入(核心)

### 5.1 SOLID 实体填充(最常用)

```python
ring = [(0, 0), (10, 0), (10, 6), (0, 6)]

hatch = msp.add_hatch(color=1, dxfattribs={"layer": "FILL_FF0000"})
hatch.set_solid_fill()                                   # 实体填充（注意不是 set_pattern_fill("SOLID")）
hatch.paths.add_polyline_path(ring, is_closed=True)     # 闭合边界
hatch.rgb = RGB(255, 0, 0)
```

> **⚠ API 坑**：ezdxf 1.4.x 中 SOLID 填充的正确方法是 `set_solid_fill()`（无参数），
> **不是** `set_pattern_fill("SOLID")`。后者虽然不报错，但 Hatch 填充效果可能不正确
> （部分 CAD 软件打开后看不到填充色）。这是一个容易踩的坑。

### 5.2 带洞的 SOLID 填充(外环 + 内环)

```python
outer = [(20, 0), (30, 0), (30, 6), (20, 6)]
hole  = [(22, 1.5), (28, 1.5), (28, 4.5), (22, 4.5)]   # 内环(洞)

hatch = msp.add_hatch(color=3, dxfattribs={"layer": "FILL_GREEN"})
hatch.set_solid_fill()
hatch.paths.add_polyline_path(outer, is_closed=True)               # 外环(flags=1 默认)
hatch.paths.add_polyline_path(hole,  is_closed=True, flags=0)      # 内环(flags=0)
hatch.rgb = RGB(0, 170, 85)
```

**flags 含义**:
- `flags=1` (默认):外环(External)
- `flags=0`:内环/洞

### 5.3 预定义图案填充(ANSI31 斜线等)

```python
ring = [(0, 10), (10, 10), (10, 16), (0, 16)]

hatch = msp.add_hatch(color=5, dxfattribs={"layer": "HATCH_ANSI31"})
hatch.set_pattern_fill("ANSI31", angle=45, scale=1.0)   # 斜线图案
hatch.paths.add_polyline_path(ring, is_closed=True)
```

**常用预定义图案**(AutoCAD 标准):
- `SOLID`:实体填充
- `ANSI31`:斜线(45°)
- `ANSI32`:工程钢断面
- `ANSI37`:点阵(砂土)
- `HOUND`:犬牙
- `AR-CONC`:混凝土

完整列表见 AutoCAD 文档或 `assets/cad_export/hatch-patterns/`。

### 5.4 透明度(Alpha)

```python
# CIM 颜色的 Alpha(0-255) → DXF 透明度(0-90,值越大越透明)
alpha = 200  # CIM Alpha 0-255
transparency_pct = max(0, min(90, 100 - int(alpha * 100 / 255)))
# ezdxf 不直接设 Hatch 透明度字段,通过图层 alpha 或实体颜色 A 分量表达
```

**注意**:DXF 的 Hatch 透明度字段(`Transparency`)支持有限,不同 CAD 软件读取表现不一。
实用做法:Hatch 用不透明色,在图层上设透明度,或在 Pro 里先调好渲染再导出。

---

## 六、面要素几何 → Hatch 边界(关键转换)

shapely / geopandas 的 Polygon 几何结构:

```python
poly = gdf.geometry.iloc[0]   # shapely Polygon
# 外环(必须有)
exterior = list(poly.exterior.coords)   # [(x,y), ...] 已闭合
# 内环/洞(可选)
interiors = [list(interior.coords) for interior in poly.interiors]
```

**完整要素 → Hatch 转换**:

```python
def polygon_to_hatch(msp, poly, color_rgb, layer_name, pattern="SOLID"):
    """shapely Polygon -> ezdxf Hatch(外环 + 内环洞)"""
    if poly.is_empty:
        return None
    hatch = msp.add_hatch(dxfattribs={"layer": layer_name})
    if pattern == "SOLID":
        hatch.set_solid_fill()
    else:
        hatch.set_pattern_fill(pattern, angle=45, scale=1.0)
    hatch.rgb = RGB(*color_rgb[:3])

    # 外环(去掉 shapely 自动闭合的重复末点)
    ext_coords = list(poly.exterior.coords)
    if len(ext_coords) >= 2 and ext_coords[0] == ext_coords[-1]:
        ext_coords = ext_coords[:-1]
    hatch.paths.add_polyline_path(ext_coords, is_closed=True, flags=1)

    # 内环(洞)
    for interior in poly.interiors:
        int_coords = list(interior.coords)
        if len(int_coords) >= 2 and int_coords[0] == int_coords[-1]:
            int_coords = int_coords[:-1]
        hatch.paths.add_polyline_path(int_coords, is_closed=True, flags=0)

    return hatch
```

### 6.1 多部件(MultiPolygon)处理

MultiPolygon 含多个独立 Polygon。每个 Polygon 建独立 Hatch(共享同一图层/颜色):

```python
from shapely.geometry import MultiPolygon
geom = gdf.geometry.iloc[0]
if isinstance(geom, MultiPolygon):
    for part in geom.geoms:
        polygon_to_hatch(msp, part, color_rgb, layer_name, pattern)
else:
    polygon_to_hatch(msp, geom, color_rgb, layer_name, pattern)
```

---

## 七、保存 DXF

```python
doc.saveas(output_dxf_path)
```

**验证生成的 DXF**:

```python
doc2 = ezdxf.readfile(output_dxf_path)
msp2 = doc2.modelspace()
hatches = msp2.query("HATCH")
polylines = msp2.query("LWPOLYLINE")
print(f"HATCH: {len(hatches)}, LWPOLYLINE: {len(polylines)}")
```

---

## 八、DXF → DWG 转换

ezdxf **不能**写 DWG(DWG 是 AutoDesk 专有二进制格式,写入需付费授权)。三种转换方法:

### 方法 1(推荐):ODA File Converter(免费)

**ODA(Open Design Alliance)File Converter** 是免费工具,支持批量 DXF↔DWG 互转。

- 下载:https://www.opendesign.com/guestfiles/oda_file_converter (需注册免费账号)
- 安装后命令行调用:

```bash
# 格式:ODAFileConverter <输入目录> <输出目录> <ACAD版本> <DWG/DXF> <递归> <覆盖>
# ACAD版本:ACAD2018 / ACAD2013 / ACAD2010 等
# DWG/DXF:dwg(转成DWG)或 dxf(转成DXF)
ODAFileConverter "D:\out_dxf" "D:\out_dwg" ACAD2018 dwg 0 1
```

**注意**:ODA File Converter 处理整个目录,不处理单文件。把要转的 DXF 放进独立目录。

### 方法 2:AutoCAD / CAXA / 中望 / 浩辰 另存

在任意 CAD 软件里打开 DXF → 文件 → 另存为 → 选 DWG 格式。适合单文件、临时转换。

### 方法 3:LibreCAD / QCAD(开源)

LibreCAD 可打开 DXF 并另存 DWG(部分版本支持)。功能弱于 ODA,不推荐生产用。

**实用建议**:skill 默认输出 DXF,SKILL.md 正文提示用户"批量转 DWG 用 ODA File Converter"。
对单次交付,用 AutoCAD 另存最快。

---

## 九、坐标系处理

CAD 通常用**工程坐标系**(无 GIS 的 CRS 概念),坐标直接是数值。导出注意:

1. **投影坐标系优先**:GIS 数据若是经纬度(EPSG:4326),先投影到目标工程坐标系
   (如 CGCS2000 投影带 EPSG:4527-4542 视地带而定),否则 CAD 里坐标是小数经纬度,量算失真。

   ```python
   import geopandas as gpd
   gdf = gdf.to_crs("EPSG:4528")   # 投影到 CGCS2000 3度带 38 度
   ```

2. **坐标精度**:CGCS2000 投影带 X 坐标常达 3-4 千万。CAD 双精度够用,但极端大坐标
   可能在部分 CAD 软件里显示精度问题。**不要平移坐标**(会失去绝对位置,与原始成果对不上)。

3. **Y 反转**:CAD 的 Y 轴向上(同 GIS),无需反转。但部分测量坐标系 X/Y 含义与 GIS 颠倒,
   需按成果要求确认。

---

## 十、性能与上限

- 单个 DXF 实体数上限:R2018 理论无上限,但超过 10 万实体后部分 CAD 软件打开慢
- 大量面要素(>1 万)建议:
  - 先 Dissolve 合并同类(同颜色/图层)减少实体数
  - 或分批导出多个 DXF
- ezdxf 写入是同步的,大数据集(>5 万要素)可能耗时几十秒,正常现象

---

## 附:与 ACadSharp(CCTool)的 API 对应

| CCTool (ACadSharp, C#) | 本 skill (ezdxf, Python) |
|------------------------|-------------------------|
| `new CadDocument()` | `ezdxf.new("R2018")` |
| `doc.Header.Version = ACadVersion.AC1032` | `ezdxf.new("R2018")` (创建时指定) |
| `new Polyline2D(verts, true)` | `msp.add_lwpolyline(pts, dxfattribs={"closed": True})` |
| `new Hatch { IsSolid = true }` | `hatch.set_solid_fill()` (注意不是 `set_pattern_fill("SOLID")`) |
| `hatch.Paths.Add(bp)` (BoundaryPath) | `hatch.paths.add_polyline_path(pts, is_closed=True)` |
| `new ACadSharp.Color(r, g, b)` | `RGB(r, g, b)` (ezdxf.colors) |
| `entity.Color = ...` | `entity.rgb = RGB(...)` |
| `doc.Layers.Add(new CadLayer(name))` | `doc.layers.add(name)` |
| `new DwgWriter(path, doc).Write()` | `doc.saveas(path)` (仅 DXF) |
