# CAD 图层命名约定

> 本文件说明"按渲染导出 CAD"时,CAD 图层(`Layer`)如何命名,以及图层与要素的映射规则。
> 对应 CCTool `Export2CADBySymbols.xaml.cs` 的 `BuildLayerNameGetterAsync` + `SanitizeLayerName`。

---

## 一、为什么要按渲染分层

CAD 交付时,审图方期望"同一类要素在同一图层,方便开关显隐和批量编辑"。ArcGIS 的渲染器
(唯一值/分级)天然就是分类依据 —— **渲染分类 = CAD 图层**,这是"按渲染导出"的核心理念。

对比:
- **标准 `ExportCAD`**:按固定的 `Layer` 字段分层,需用户先算好字段,且不保留渲染填充
- **本 skill 按渲染导出**:直接读渲染器分类,自动建对应 CAD 图层,每层带渲染颜色

---

## 二、三种渲染器的图层命名规则

### 2.1 简单渲染(CIMSimpleRenderer)

所有要素同一图层,图层名 = **ArcGIS 图层名**。

```
ArcGIS 图层名: "建设用地"
→ CAD 图层: 建设用地 (所有要素)
```

### 2.2 唯一值渲染(CIMUniqueValueRenderer)

按分类字段的每个值建一个 CAD 图层,图层名优先用 **class 的 label**(中文标签),无 label 用字段值。

```
渲染字段: DLBM,classes:
  - DLBM=01, label="耕地"    → CAD 图层: 耕地
  - DLBM=02, label="园地"    → CAD 图层: 园地
  - DLBM=03, 无 label        → CAD 图层: 03 (用字段值)
未匹配的要素                   → 兜底图层(用 defaultSymbol 的颜色,图层名 = ArcGIS图层名_值)
```

### 2.3 分级渲染(CIMClassBreaksRenderer)

按每级 break 建图层,图层名用 break 的 label,无 label 用 `"≤上界"`。

```
渲染字段: MJ,breaks:
  - upperBound=100,  label="小" → CAD 图层: 小
  - upperBound=1000, label="中" → CAD 图层: 中
  - upperBound=∞,    label="大" → CAD 图层: 大
```

---

## 三、图层名清洗(CAD 命名限制)

CAD 图层名有字符限制,需清洗(CCTool `SanitizeLayerName` 逻辑):

### 3.1 非法字符替换

CAD 图层名**禁止**以下字符,统一替换为 `_`:

```
< > / \ : " ? * | , ; = [ ] { } ( )
空格
```

```python
def sanitize_layer_name(name):
    if not name or not name.strip():
        return "Layer0"
    invalid = '<>"/\\:*?|,;=[]{}() '
    for c in invalid:
        name = name.replace(c, "_")
    # 长度限制(CAD 图层名上限 255,但实际软件兼容性建议 ≤60)
    if len(name) > 60:
        name = name[:60]
    return name
```

### 3.2 兜底命名

- 空名 → `Layer0`
- 无渲染器 → 用 ArcGIS 图层名
- 渲染器类型不支持 → 用 ArcGIS 图层名

---

## 四、颜色兜底命名(无渲染时)

若要素没匹配到任何渲染分类(如字段值不在 classes 里),且无 defaultSymbol,用**颜色十六进制**作图层名:

```python
col = (255, 0, 0, 255)   # RGB + Alpha
layer_name = f"Fill_{col[0]:02X}{col[1]:02X}{col[2]:02X}"   # Fill_FF0000
```

这样保证"同色要素同层",即使渲染配置不全也能合理分组。

---

## 五、图层与颜色的绑定

每个 CAD 图层建一次,绑定该分类的代表颜色(图层 TrueColor)。同一图层的所有实体默认继承图层颜色
(CAD 的 ByLayer 机制),但本 skill 也给每个实体显式设色,双重保证:

```python
# 建图层(带颜色)
if layer_name not in existing_layers:
    layer = doc.layers.add(layer_name)
    layer.rgb = RGB(*color[:3])
    existing_layers.add(layer_name)

# 实体显式设色(覆盖图层,但与图层同色)
hatch.rgb = RGB(*color[:3])
hatch.dxf.layer = layer_name
```

---

## 六、与标准 ExportCAD 的图层命名对比

| 维度 | 标准 ExportCAD (`--ignore-filed-in-arcgis-pro`) | 本 skill 按渲染导出 |
|------|----------------------------------------------|-------------------|
| 分层依据 | `Layer` 字段(用户预计算) | 渲染器分类(自动) |
| 图层名 | 字段值原文 | class label(中文,可读) |
| 颜色 | 无(默认白) | 渲染色(TrueColor) |
| 填充 | 无 | SOLID Hatch |
| 适用 | 已有 Layer 字段的标准化成果 | 按渲染"所见即所得"交付 |

**建议**:
- **审图/汇报交付**(要颜色和填充)→ 本 skill 按渲染导出
- **数据交换/入库**(要标准 Layer 字段)→ 标准 ExportCAD(`export_by_field.py`)

---

## 七、典型命名示例

### 7.1 用地用海分类(唯一值)

```
渲染字段: YDYHDM
classes:
  - YDYHDM=R1, label="城镇住宅用地"  → 图层: 城镇住宅用地 (色:#E6A6A6)
  - YDYHDM=R2, label="农村宅基地"    → 图层: 农村宅基地   (色:#F0D0A0)
  - YDYHDM=A1, label="机关团体用地"  → 图层: 机关团体用地 (色:#A0C8F0)
```

### 7.2 三调地类(唯一值,字段值作图层名)

```
渲染字段: DLBM
classes:
  - DLBM=0101, label="水田"     → 图层: 水田
  - DLBM=0201, label="果园"     → 图层: 果园
  - DLBM=1001, 无 label        → 图层: 1001
```

### 7.3 面积分级(分级渲染)

```
渲染字段: MJ
breaks:
  - ub=1000,  label="小地块"  → 图层: 小地块
  - ub=10000, label="中地块"  → 图层: 中地块
  - ub=∞,     label="大地块"  → 图层: 大地块
```

---

## 附:CCTool 原始清洗逻辑(参考)

```csharp
// Export2CADBySymbols.xaml.cs:504-515
private static string SanitizeLayerName(string name)
{
    if (string.IsNullOrWhiteSpace(name)) return "Layer0";
    var invalid = new char[] { '<', '>', '/', '\\', ':', '\"', '?', '*', '|', ',', ';', '=', '[', ']', '{', '}', '(', ')' };
    foreach (var c in invalid)
        name = name.Replace(c, '_');
    name = name.Replace(' ', '_');
    if (name.Length > 60)
        name = name.Substring(0, 60);
    return name;
}
```

本 skill 的 Python 实现保持一致(见 `scripts/cad_export/export_by_symbols.py` 的 `sanitize_layer_name`)。
