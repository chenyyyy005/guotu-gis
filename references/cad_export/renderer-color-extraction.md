# CIM 渲染器解析与颜色/填充提取(核心壁垒)

## 目录

- [一、三种主流面渲染器](#一三种主流面渲染器)
- [二、Python 取渲染器的三条路径](#二python-取渲染器的三条路径)
- [三、CIM 渲染器 JSON 结构(路径 A 详解)](#三cim-渲染器-json-结构路径-a-详解)
- [四、符号取色:`CIMPolygonSymbol` → RGB](#四符号取色cimpolygonsymbol--rgb)
- [五、颜色查找表构建(完整流程)](#五颜色查找表构建完整流程)
- [六、CIM 符号 Hatch 图案识别(进阶)](#六cim-符号-hatch-图案识别进阶)
- [七、自检清单](#七自检清单)
- [附:与 CCTool C# 实现的对应关系](#附与-cctool-c-实现的对应关系)

> 本文件是 `cad-export-by-symbols` skill 的核心知识:如何从 ArcGIS Pro 图层的渲染器
> (Renderer)中提取每个要素对应的**填充颜色**和**CAD 图层名**,用于"按渲染导出 CAD"。
> 对应 CCTool `Scripts/LayerExport/Export2CADBySymbols.xaml.cs` 的 `BuildColorGetterAsync` /
> `BuildLayerNameGetterAsync` 逻辑(Python 化重写)。

---

## 一、三种主流面渲染器

ArcGIS Pro 的 CIM 模型里,面图层的渲染器(`CIMFeatureLayer.Renderer`)主要有三种:

| 渲染器类型 | CIM 类名 | 适用场景 | 数据结构 |
|-----------|---------|---------|---------|
| **简单渲染** | `CIMSimpleRenderer` | 全图层同一符号 | `Symbol`(单一) |
| **唯一值渲染** | `CIMUniqueValueRenderer` | 按某字段分类(如用地代码) | `Groups[].Classes[]`,每个 Class 有 `Values[]`(字段值)+ `Symbol` |
| **分级渲染** | `CIMClassBreaksRenderer` | 按数值字段分级(如面积) | `Breaks[]`,每个 Break 有 `UpperBound` + `Symbol` |

**核心任务**:给定一个要素(Row),返回它应渲染的**填充色(RGB)+ Alpha**和**CAD 图层名**。

---

## 二、Python 取渲染器的三条路径

Pro SDK(C#)用 `featureLayer.GetRenderer()` 直接拿 CIM 对象。Python 侧没有等价 API,有三条替代路径,**按可靠性从高到低选**:

### 路径 A(推荐):读 `.lyrx` 的 JSON

`.lyrx` 本质是 CIM 的 JSON 序列化。导出 lyrx 后(Pro 里右键图层 → 导出 → 保存为图层文件 `.lyrx`),用 Python 解析:

```python
import json
with open(layer_lyrx_path, "r", encoding="utf-8") as f:
    lyrx = json.load(f)

# lyrx 结构:layerDefinitions[0].renderer
layer_defs = lyrx.get("layerDefinitions", [])
renderer = layer_defs[0].get("renderer") if layer_defs else None
```

renderer 的 `"type"` 字段区分三类:`"CIMUniqueValueRenderer"` / `"CIMClassBreaksRenderer"` / `"CIMSimpleRenderer"`。

### 路径 B:工程 CIM XML

读 `.aprx` 解包后的 CIM XML(复杂,不推荐除非无 lyrx)。

### 路径 C(简陋):`arcpy.mp` 的 `layer.symbology`

```python
import arcpy
lyr = arcpy.mp.ArcGISProject("current").activeMap.listLayers()[0]
sym = lyr.symbology  # 仅支持简单/唯一值/分级,复杂渲染读不全
```

API 受限,只做兜底。**生产用路径 A**。

---

## 三、CIM 渲染器 JSON 结构(路径 A 详解)

### 3.1 简单渲染 `CIMSimpleRenderer`

```jsonc
{
  "type": "CIMSimpleRenderer",
  "symbol": {
    "type": "CIMPolygonSymbol",
    "symbolLayers": [
      {
        "type": "CIMSolidFill",
        "color": {
          "type": "CIMRGBColor",
          "values": [255, 0, 0, 100]   // [R, G, B, Alpha%]
        }
      }
    ]
  }
}
```

**取色**:所有要素同色 = symbolLayers 里第一个 `CIMSolidFill` 的 `color.values`。

> **⚠ Pro 3.x 嵌套坑**:Pro 3.x 导出的 `.lyrx` 中，`symbol` 字段不是直接的 `CIMPolygonSymbol`，
> 而是被 `CIMSymbolReference` 包裹了一层。实际路径是
> `symbol.symbol.symbolLayers[0].color`（多了中间一层 `.symbol`）。
> 取色函数必须先检测 `"type": "CIMSymbolReference"` 并解包，否则所有颜色都会取不到。
> 旧版 Pro（2.x）可能没有这层包裹，函数需要兼容两种结构。

### 3.2 唯一值渲染 `CIMUniqueValueRenderer`(最常用)

```jsonc
{
  "type": "CIMUniqueValueRenderer",
  "fields": ["DLBM"],                    // 分类字段(通常 1 个)
  "groups": [
    {
      "type": "CIMUniqueValueGroup",
      "classes": [
        {
          "type": "CIMUniqueValueClass",
          "label": "耕地",
          "symbol": { /* CIMPolygonSymbol */ },
          "values": [
            { "fieldValues": ["01"] }    // 对应 fields[0] 的值
          ]
        },
        {
          "label": "园地",
          "symbol": { /* ... */ },
          "values": [{ "fieldValues": ["02"] }]
        }
      ]
    }
  ],
  "useDefaultSymbol": true,
  "defaultSymbol": { /* 兜底符号 */ }
}
```

**取色流程**(给定要素的 `DLBM` 值):
1. 遍历 `groups[].classes[]`
2. 对每个 class,遍历 `values[].fieldValues[0]`,建立 `{字段值 -> (color, label)}` 映射
3. 查表命中返回该 class 的颜色;未命中且有 `defaultSymbol` 返回兜底色

### 3.3 分级渲染 `CIMClassBreaksRenderer`

```jsonc
{
  "type": "CIMClassBreaksRenderer",
  "field": "MJ",                  // 数值字段
  "breaks": [
    {
      "type": "CIMClassBreak",
      "label": "小 (<100)",
      "upperBound": 100,
      "symbol": { /* CIMPolygonSymbol */ }
    },
    {
      "label": "中 (100-1000)",
      "upperBound": 1000,
      "symbol": { /* ... */ }
    }
  ]
}
```

**取色流程**(给定要素的 `MJ` 值):
1. 遍历 `breaks[]`,顺序判断 `value < upperBound`
2. 命中第一个满足的 break,返回其 color

**注意**:Pro SDK 用 `UpperBound` 作分级上界(开区间),低版本可能还有 `LowerBound`。

---

## 四、符号取色:`CIMPolygonSymbol` → RGB

面符号由多个 `symbolLayers` 叠加,常见填充层:

| SymbolLayer 类型 | 说明 | 取色字段 |
|-----------------|------|---------|
| `CIMSolidFill` | 纯色填充(**最常见**) | `color.values` = [R, G, B, Alpha%] |
| `CIMHatchFill` | 图案填充(线阵) | 取 `lineSymbol` 的颜色 |
| `CIMPictureFill` | 图片填充 | 无 RGB,需用兜底色 |
| `CIMGradientFill` | 渐变填充 | 取 `colorRamp` 起始色 |

**取色优先级**(CCTool 用法):第一个 `CIMSolidFill` > 第一个 `CIMHatchFill` 的线色 > 兜底灰 `#C8C8C8`。

### 4.1 CIMRGBColor 解码

```python
def cim_rgb_to_tuple(color_obj):
    """CIMRGBColor -> (R, G, B, A) A=0-255"""
    if not color_obj:
        return None
    ctype = color_obj.get("type")
    if ctype == "CIMRGBColor":
        vals = color_obj.get("values", [])
        # values 可能是 [R, G, B, Alpha%] 或 [R, G, B]
        r = int(round(vals[0])) if len(vals) > 0 else 0
        g = int(round(vals[1])) if len(vals) > 1 else 0
        b = int(round(vals[2])) if len(vals) > 2 else 0
        alpha_pct = vals[3] if len(vals) > 3 else 100  # 0-100
        a = int(round(alpha_pct * 255.0 / 100.0))
        return (max(0,min(255,r)), max(0,min(255,g)), max(0,min(255,b)), max(0,min(255,a)))
    if ctype == "CIMCMYKColor":
        # CMYK -> RGB 简易换算
        c = color_obj.get("values",[0,0,0,0,100])
        C,M,Y,K = c[0]/100.0, c[1]/100.0, c[2]/100.0, c[3]/100.0
        r = round(255 * (1-C) * (1-K))
        g = round(255 * (1-M) * (1-K))
        b = round(255 * (1-Y) * (1-K))
        a_pct = c[4] if len(c) > 4 else 100
        return (max(0,min(255,r)), max(0,min(255,g)), max(0,min(255,b)), int(a_pct*2.55))
    return None
```

### 4.2 从 PolygonSymbol 取色

```python
def get_fill_color(polygon_symbol):
    """CIMPolygonSymbol -> (R,G,B,A) 或 None"""
    if not polygon_symbol:
        return None
    # Pro 3.x 导出的 .lyrx 中，symbol 被 CIMSymbolReference 包裹一层
    # 结构: CIMSymbolReference.symbol.symbolLayers[0].color (而非直接 symbolLayers)
    if polygon_symbol.get("type") == "CIMSymbolReference":
        polygon_symbol = polygon_symbol.get("symbol", {})
    layers = polygon_symbol.get("symbolLayers") or []
    # 优先 SolidFill
    for sl in layers:
        if sl.get("type") == "CIMSolidFill":
            c = cim_rgb_to_tuple(sl.get("color"))
            if c:
                return c
    # 次 HatchFill 的线色
    for sl in layers:
        if sl.get("type") == "CIMHatchFill":
            ls = sl.get("lineSymbol", {})
            for sub in ls.get("symbolLayers", []):
                if sub.get("type") == "CIMSolidStroke":
                    c = cim_rgb_to_tuple(sub.get("color"))
                    if c:
                        return c
    return None  # 无可取色,调用方用兜底
```

---

## 五、颜色查找表构建(完整流程)

```python
def build_color_lookup(renderer):
    """
    返回 (lookup_fn, field_name, default_color)
    lookup_fn(field_value) -> (R,G,B,A) 或 None
    """
    rtype = renderer.get("type")
    default_gray = (200, 200, 200, 255)

    if rtype == "CIMSimpleRenderer":
        col = get_fill_color(renderer.get("symbol"))
        return (lambda v: col, None, col or default_gray)

    if rtype == "CIMUniqueValueRenderer":
        field = (renderer.get("fields") or [None])[0]
        mapping = {}  # {value: (R,G,B,A)}
        labels = {}   # {value: label}
        for g in renderer.get("groups", []):
            for cls in g.get("classes", []):
                col = get_fill_color(cls.get("symbol"))
                label = cls.get("label")
                for val in cls.get("values", []):
                    fv = (val.get("fieldValues") or [None])[0]
                    if fv is not None:
                        mapping[str(fv)] = col
                        labels[str(fv)] = label
        default = get_fill_color(renderer.get("defaultSymbol")) if renderer.get("useDefaultSymbol") else None
        def uv_lookup(v):
            return mapping.get(str(v), default)
        return (uv_lookup, field, default or default_gray, labels)

    if rtype == "CIMClassBreaksRenderer":
        field = renderer.get("field")
        breaks = []  # [(upper_bound, color, label)]
        for b in renderer.get("breaks", []):
            col = get_fill_color(b.get("symbol"))
            breaks.append((b.get("upperBound"), col, b.get("label")))
        def cb_lookup(v):
            try:
                d = float(v)
            except (TypeError, ValueError):
                return None
            for ub, col, _ in breaks:
                if ub is None or d < ub:
                    return col
            return None
        return (cb_lookup, field, default_gray, None)

    return (lambda v: None, None, default_gray, None)
```

---

## 六、CIM 符号 Hatch 图案识别(进阶)

若符号层是 `CIMHatchFill`(线阵图案),理论上可以转成 CAD 的图案 Hatch(`ANSI31` 等)。但 CIM 的 HatchFill 定义(线角度/间距)与 CAD `.pat` 图案**不是 1:1 映射**,转换复杂。

**实用策略**(CCTool 也没做这步,它把所有 Hatch 都当 SOLID 实体填充):
- **默认全部转 SOLID 填充**(用取到的颜色),保留"颜色分类"的视觉效果
- 高级用户可手动指定 CAD 图案名(见 `ezdxf-hatch-guide.md` 的 `--pattern` 参数)

---

## 七、自检清单

实现渲染器解析后,用以下要点核对:

- [ ] 唯一值渲染:`fields[0]` 字段名正确读取,`groups[].classes[].values[].fieldValues[0]` 遍历完整
- [ ] 分级渲染:`upperBound` 开区间比较(`value < ub`),按 breaks 顺序命中第一个
- [ ] 简单渲染:所有要素返回同色
- [ ] CMYK 颜色能换算成 RGB(部分老符号库用 CMYK)
- [ ] 缺失值/空符号有兜底(灰 `#C8C8C8`,Alpha=255)
- [ ] lyrx JSON 读取指定 `encoding='utf-8'`(中文 label 不乱码)
- [ ] **Pro 3.x 嵌套**:`symbol` 字段检测 `CIMSymbolReference` 并解包(`symbol.symbol.symbolLayers`)，否则取色全部失败
- [ ] **ezdxf API**:SOLID 填充用 `hatch.set_solid_fill()`，不要用 `set_pattern_fill("SOLID")`（ezdxf 1.4.x 行为不一致）

---

## 附:与 CCTool C# 实现的对应关系

| CCTool (C#) | 本 skill (Python) |
|-------------|------------------|
| `fl.GetRenderer()` | 读 `.lyrx` 的 `layerDefinitions[0].renderer` |
| `renderer is CIMUniqueValueRenderer` | `renderer["type"] == "CIMUniqueValueRenderer"` |
| `cls.Symbol.Symbol as CIMPolygonSymbol` | `cls["symbol"]`(已是 dict) |
| `sf.Color as CIMRGBColor` | `sl["color"]["type"] == "CIMRGBColor"` |
| `rgb.Values[0..2]` | `color["values"][0..2]` |
| `row.FindField(field)` | `gdf.columns` 查字段名 |
