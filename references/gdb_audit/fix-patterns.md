# GDB 字段修复方法与陷阱

## 目录

- [一、字段长度修改](#一字段长度修改)
- [二、改长度前的截断风险检查（必做）](#二改长度前的截断风险检查必做)
- [三、中文别名补设](#三中文别名补设)
- [四、删除冗余几何字段](#四删除冗余几何字段)
- [五、备份方法](#五备份方法)
- [六、几何衍生字段识别（审查时排除）](#六几何衍生字段识别审查时排除)
- [七、常见错误码](#七常见错误码)
- [八、审查报告输出规范](#八审查报告输出规范)
- [九、残留 OID 字段处理（OBJECTID_12 等）](#九残留-oid-字段处理objectid_12-等)
- [十、几何与拓扑修复](#十几何与拓扑修复)
- [十一、启用 Z+M+VCS 高程基准（规程"所有矢量数据采用 1985 国家高程基准"）](#十一启用-zmvcs-高程基准规程所有矢量数据采用-1985-国家高程基准)

## 一、字段长度修改

### 方法A：AlterField 直接改长度（首选）
```python
arcpy.AlterField_management(fc, "BZ", field_length=255)
```
**适用**：单纯改长度，无数据丢失风险（GDB 文本字段可扩展不可截断数据，但缩短前需验数据）。

### 方法B：重建字段（AlterField 失败时）
当 `AlterField` 报 `ERROR 001624: 更改字段长度失败`（字段被索引占用或参与拓扑/关系类）时：

```python
def rebuild_field(fc, field, ftype, target_len, alias):
    tmp = field + "_TMP"
    # 1. 建临时字段（目标长度）
    arcpy.AddField_management(fc, tmp, ftype, field_length=target_len, field_alias=alias)
    # 2. 回填数据
    arcpy.CalculateField_management(fc, tmp, f"!{field}!", "PYTHON3")
    # 3. 删原字段
    arcpy.DeleteField_management(fc, field)
    # 4. 临时字段改名为原字段名
    arcpy.AlterField_management(fc, tmp, new_field_name=field, new_field_alias=alias)
```
**优点**：绕过索引锁定；**注意**：会丢失字段上的索引，必要时重建索引。

## 二、改长度前的截断风险检查（必做）

```python
def max_data_len(fc, field):
    max_len = 0
    with arcpy.da.SearchCursor(fc, [field]) as cur:
        for row in cur:
            if row[0] is not None:
                max_len = max(max_len, len(str(row[0])))
    return max_len

# 缩短字段前：if max_data_len > target: 不能改！
```

## 三、中文别名补设

### 3.1 字段别名（业务字段的中文别名）

```python
arcpy.AlterField_management(fc, "BSM", new_field_alias="标识码")
```
**批量补设**：从同名合规图层读取别名映射，应用到不合规图层。

> 注意区分：**字段别名**用 `AlterField_management(fc, field, new_field_alias=...)`；**图层别名**用 `AlterAliasName(table, alias)`，两者不是同一个 API（见第九节）。

### 3.2 图层别名正确性审查与修复（不止查空值）

**关键**：图层别名检查要分两层——① 是否填写（空值）；② **内容是否正确**（对照规程表3/表4）。空值检查发现不了"内容错误"，例如 `WHCZXCQDLZXX`（道路中心线）别名被误填成"维护层中心城区道路红线"（复制道路红线图层漏改）。

**自动审查**：`audit_full.py` 已内置 `SPEC_LAYER_NAME` 字典 + `check_layer_alias_correctness()`，对照规程自动校验别名内容。比对逻辑：实际别名剥离"维护层/维护前/维护后"前缀后，应等于规程图层名称。

```powershell
python scripts/gdb_audit/audit_full.py --gdb "x.gdb"
# 报错示例：❌ 图层别名内容错误: 实际='维护层中心城区道路红线' 期望≈'中心城区道路中心线'
```

**手动修复**（图层别名用 `AlterAliasName`，不是 `AlterField`）：

```python
import arcpy
arcpy.env.workspace = r"x.gdb"
# 修复中心线图层别名（错误地写成了红线）
arcpy.AlterAliasName("WHCZXCQDLZXX", "维护层中心城区道路中心线")
```

> ⚠️ 两个 API 陷阱（详见第九节）：
> - 函数名是 `AlterAliasName`（**不是** `AlterAlias`），ArcGIS Pro 3.4 实测只有这个名字。
> - `Rename_management` 会重置图层别名为图层名，重命名后必须重新调用 `AlterAliasName`。
>
> 正确答案对照表见 spec-templates.md 第 6·乙 节。

## 四、删除冗余几何字段

### ⚠️ 关键：用 `required` 属性判断，不要靠字段名正则猜测

GDB 中的几何衍生字段分两类，删除规则**完全不同**：

| 字段 | `required` | 能否删除 | 性质 |
|------|-----------|---------|------|
| `Shape`（几何主字段） | **True** | ❌ 删不掉 | GDB 强制保留 |
| `Shape_Length`（GDB原生） | **True** | ❌ 删不掉 | 面/线图层强制，GDB 自动维护 |
| `Shape_Area`（GDB原生） | **True** | ❌ 删不掉 | 面图层强制，GDB 自动维护 |
| `Shape_Leng`（shapefile残留） | **False** | ✅ 可删 | shapefile 导入残留的冗余字段 |

**判断标准**：
```python
field.required == True   # 系统强制字段，DeleteField 会报"参数无效"，删不掉
field.required == False  # 普通字段，可删
```

### 唯一需要删的情况：shapefile 残留版与 GDB 原生版共存

shapefile 导入 GDB 后，原本的 `Shape_Leng` 会保留（required=False），同时 GDB 又自动生成 `Shape_Length`（required=True），造成冗余：

```python
import re
def is_geom_derived(name):
    up = name.upper()
    if up == "SHAPE":
        return True
    return bool(re.match(r'^SHA?PE_?(LEN|AREA|LENGTH|LENG|LENTH)\w*$', up))


def clean_redundant_geom(fc):
    """只删除 required=False 的几何衍生字段（shapefile残留），保留 GDB 原生"""
    fields = arcpy.ListFields(fc)
    # 找出可删除的几何残留（required=False 且名字像几何衍生）
    removable = [f.name for f in fields
                 if not f.required and is_geom_derived(f.name)]
    for name in removable:
        arcpy.DeleteField_management(fc, name)
        print(f"  删除冗余几何字段: {name}")
    if not removable:
        print(f"  无可删除冗余（全部几何字段为系统必需）")
```

### 实测结果（验证过的）

| 图层 | 字段情况 | 处理 |
|------|---------|------|
| 普通面图层 | 仅 `Shape_Length`(req=T) + `Shape_Area`(req=T) | **不删**，都是系统必需 |
| shapefile导入残留 | `Shape_Leng`(req=F) + `Shape_Length`(req=T) + `Shape_Area`(req=T) | **只删 Shape_Leng** |

**误删强制字段的后果**：`DeleteField` 会报错"执行失败。参数无效。"，不会真的删掉，但脚本会中断。务必先 try/except 或用 required 判断。

## 五、备份方法

```python
arcpy.Copy_management(src_gdb, dst_gdb)  # 完整复制 GDB 结构+数据
# 验证
arcpy.env.workspace = dst_gdb
n = len(arcpy.ListFeatureClasses())
```
**不要用 `shutil.copytree`**：GDB 是 ESRI 私有格式，普通文件复制可能损坏。必须用 `arcpy.Copy_management`。
**删除已有 GDB**：用 `arcpy.management.Delete(path)`（能正确释放 schema lock），不要用 `shutil.rmtree`/`os.remove`（会因锁报 WinError 5）。

## 六、几何衍生字段识别（审查时排除）

ArcGIS 自动生成的字段，**不算业务字段，审查时排除**：
- `SHAPE`（几何本身）
- `SHAPE_Length` / `SHAPE_Area`（GDB 原生，面/线）
- `Shape_Leng` / `Shape_Length` / `Shape_Area`（shapefile 残留，大小写不一）
- `OBJECTID` / `FID` / `GLOBALID`

正则识别：
```python
import re
def is_geom_derived(name):
    up = name.upper()
    if up == "SHAPE":
        return True
    return bool(re.match(r'^SHA?PE_?(LEN|AREA|LENGTH|LENG|LENTH)\w*$', up))
```

## 七、常见错误码

| 错误码 | 含义 | 解决 |
|--------|------|------|
| ERROR 001624 | 更改字段长度失败 | 改用重建字段法（方法B） |
| ERROR 000328 | 字段不存在 | 先 ListFields 确认字段名大小写 |
| ERROR 000464 | 数据被锁定 | 关闭 ArcMap/Pro 中打开的图层，或解除 schema lock |

## 八、审查报告输出规范

分级呈现，便于决策：
```
整体结论表（✅/❌/⚠️ 各维度状态）
错误清单（必改）：图层+字段+规程值+实际值
警告清单（建议）：冗余/不一致/缺别名
合规情况：合规图层数 / 总图层数
修复建议：🔴高 / 🟡中 / 🟢待定 + arcpy工具
```

## 九、残留 OID 字段处理（OBJECTID_12 等）

### 现象
shapefile→GDB 追加导入后，会残留第二个 OID 字段，常见名 `OBJECTID_1`、`OBJECTID_12`、`FID_1` 等，与原生 OBJECTID 并存（值域不同，如原生从 1 起、残留从 38672 起）。它不属于任何规程字段表，会导致"业务字段数 > 规程值"，质检可能不通过。

### 识别
```python
import arcpy
fmap = {f.name: f for f in arcpy.ListFields(fc)}
# 找出非原生 OBJECTID 的 OID 类型字段
residual_oid = [n for n, f in fmap.items()
                if f.type == "OID" and n.upper() != "OBJECTID"]
```

### 关键陷阱：删不掉，必须重建要素类
残留 OID 字段 `type=OID, required=True`，`DeleteField` 会报"参数无效"删不掉（和第四节几何衍生字段同理：required 字段受系统保护）。唯一可靠解法是**重建要素类**：用 `field_mapping` 只映射规程规定的业务字段，残留 OID 不在映射列表中即被自然丢弃。

### 重建流程模板
```python
import arcpy

def rebuild_fc_drop_oid(gdb, fc, keep_fields, src_layer_alias=None):
    """重建要素类，丢弃残留 OID 字段，保留指定业务字段。
    keep_fields: 规程规定的业务字段代码列表（如永久基本农田表8 的 45 个）
    src_layer_alias: 原图层的中文别名（重命名后需重新设置）
    """
    full = gdb + "\\" + fc
    src_count = int(arcpy.GetCount_management(full).getOutput(0))
    alias = src_layer_alias or arcpy.Describe(full).aliasName

    # 1. 构造 field_mappings，只映射 keep_fields（含别名/类型/长度）
    fms = arcpy.FieldMappings()
    fmap = {f.name: f for f in arcpy.ListFields(full)}
    for code in keep_fields:
        if code not in fmap:
            continue
        f = fmap[code]
        fm = arcpy.FieldMap()
        fm.addInputField(full, code)
        out_f = fm.outputField
        out_f.name = code
        out_f.aliasName = f.aliasName        # 保留字段别名
        out_f.type = f.type
        if f.type in ("String", "Text"):
            out_f.length = f.length          # 保留文本字段长度
        fm.outputField = out_f
        fms.addFieldMap(fm)

    # 2. 生成临时要素类（OBJECTID/Shape/SHAPE_Length/SHAPE_Area 由 GDB 原生重建）
    tmp = fc + "_NEW"
    tmp_full = gdb + "\\" + tmp
    if arcpy.Exists(tmp_full):
        arcpy.Delete_management(tmp_full)
    # ★ 注意参数名是 field_mapping（单数），不是 field_mappings
    arcpy.conversion.FeatureClassToFeatureClass(full, gdb, tmp, field_mapping=fms)

    # 3. 校验：要素数一致 + 残留 OID 已清 + keep 字段齐
    assert int(arcpy.GetCount_management(tmp_full).getOutput(0)) == src_count
    tmp_fmap = {f.name: f for f in arcpy.ListFields(tmp_full)}
    assert not any(f.type == "OID" and n.upper() != "OBJECTID"
                   for n, f in tmp_fmap.items())
    assert all(c in tmp_fmap for c in keep_fields)

    # 4. 删原 fc，重命名临时层为原名
    arcpy.Delete_management(full)
    arcpy.Rename_management(tmp_full, full)

    # 5. ★ 重命名后必须重新设图层别名（Rename 会把它重置为图层名）
    if alias:
        arcpy.AlterAliasName(full, alias)
    return True
```

### ⚠️ 两个 API 陷阱（实测，务必记牢）

**陷阱1：设置图层别名的函数名是 `AlterAliasName`，不是 `AlterAlias`**
- 不同 arcpy 版本暴露的函数名不一致。ArcGIS Pro 3.4 上**只有** `arcpy.AlterAliasName(table, alias)`，`arcpy.AlterAlias` 和 `arcpy.management.AlterAlias` 都不存在，调用会 `AttributeError`。
- 探测可用 API：`[n for n in dir(arcpy) if 'lias' in n]`
- 注意区分：**图层别名**用 `AlterAliasName(table, alias)`；**字段别名**用 `arcpy.AlterField_management(fc, field, new_field_alias=...)`。

**陷阱2：`Rename_management` 会重置图层别名**
- `arcpy.Rename_management(tmp, target)` 执行后，目标图层的 `aliasName` 会变成图层名（中文别名丢失）。
- 解决：**重命名之后再调用** `AlterAliasName`，不要在重命名前设。

### 处理顺序建议（重要：先备份先测试）
1. `backup_gdb.py` 备份正式 GDB
2. 先在**备份副本**上跑 `rebuild_fc_drop_oid`，校验要素数/字段/别名全对
3. 验证通过后，再对**正式 GDB** 执行同样的重建
4. 重跑 `audit_full.py` 复审，确认残留 OID 已清、WARN=0

### 实测案例
汉川市动态维护 GDB 的永久基本农田维护前/后图层（WHQYJJBNT/WHHYJJBNT）各有残留 `OBJECTID_12`，重建后：业务字段 46→45（精确符合表8）、要素数 0 丢失、图层别名保留、WARN 清零。

## 十、几何与拓扑修复

对应 `audit_topology.py` 发现的问题。**这类修复会改几何，必须先备份、由数据方确认后执行**。

### 10.1 几何质量（自相交/空几何/短段）—— RepairGeometry

`audit_topology.py` 用 `CheckGeometry` 检测 9 类几何问题。修复用 `RepairGeometry`，一次修多类：

```python
import arcpy
# 修复自相交/短段/环方向/重复顶点等（OGC 方法，默认修 ESRI 检测的问题）
arcpy.management.RepairGeometry("图层路径", validation_method="ESRI")
```

⚠️ **RepairGeometry 会修改原图层**，必先备份。**空几何（NULL_GEOMETRY）无法修复**——这类要素几何已丢失，需删除记录或要求数据方补几何。多部件（MULTIPART）是否算错取决于业务，规程"图层多部件检查"可能要求拆分，需数据方判断。

### 10.2 面层要素重叠 —— 拓扑规则识别 + 手工修

`audit_topology.py` 用 `CreateTopology` + `Must Not Overlap (Area)` 规则检测。修复没有一键工具，常见做法：

1. 导出拓扑错误面（`ExportTopologyErrors` 的 `_poly` 输出）
2. 在 ArcGIS Pro 里手工调整重叠图斑边界，或对微小重叠（<1㎡）用 `Integrate` 工具消除
3. 重新跑 `audit_topology.py` 验证

### 10.3 碎面/碎线

规程要求维护后面层无 <200㎡、<1㎡、狭长图斑。修复策略：

- **<1㎡ 碎片**：用 `Eliminate` 工具合并到相邻最大图斑（`expression='"SHAPE_Area" < 1'`，`condition='LENGTH' or 'AREA'`）
- **<200㎡ / 狭长**：多为业务图斑细碎化，需数据方判断是否合并（Dissolve 按相邻地类合并可能改变规划语义）
- **碎线 <0.2m**：用 `Eliminate` 或手工删除

### 10.4 三线重叠（YJJBNT ∩ CZKFBJ ∩ STBHHX）

规程明确禁止三线重叠。这是**业务逻辑错误**（如永农与城开边界重叠），不是几何质量问题。修复必须由数据方按业务核对——通常是维护时未扣除冲突区域，需重新做维护层调入/调出。

### 10.5 图数不一致（图形面积 ≠ 属性 MJ）

MJ 字段规程要求存**椭球面积**，对应公式 `round(!shape.geodesicarea!,2)`。检测用
`round(getArea("GEODESIC","METERS"),2)` 测算（arcobjects 等价），绝对差>1㎡ 且 相对差>0.5% 报错。
超出阈值的两类原因：

1. **属性 MJ 是旧数据未更新**：维护后几何改了但 MJ 没重算 → 用 `--fix-mj` 重算
2. **手工填错**：如 WHQLSWHBHX 实测"椭球 5.69 vs 属性 21723"，差几个数量级 → 数据方核对

**修复（重算 MJ 为椭球面积，即属性 MJ 的原始生成口径）：**
```python
# 推荐：CalculateGeometryAttributes AREA_GEODESIC（桌面"计算几何"底层，与库内其他 MJ 同口径）
arcpy.management.CalculateGeometryAttributes("图层路径", [["MJ", "AREA_GEODESIC"]])
# 等价：字段计算器公式
arcpy.management.CalculateField("图层路径", "MJ", "round(!shape.geodesicarea!,2)", "PYTHON3")
```

> ⚠️ **避坑（实测 Pro 3.4）**：
> - `AREA_GEODESIC` 才是椭球面积；`AREA` 是平面投影面积（Gauss-Kruger 下偏大约 0.007%），**勿用**。
> - **单位字符串规范相反**，极易混：`CalculateGeometryAttributes` 的 `area_unit="SQUARE_METERS"`（下划线大写）；
>   但几何对象 `geom.getArea("GEODESIC", units)` 的 `units` 必须用 `"METERS"`（或 `"SquareMeters"`），
>   写 `"SQUARE_METERS"` 会 `ValueError`。
> - **检测算法 ≠ 官方质检算法**：官方质检系统"实际图形面积"是黑盒，与 ArcPy 椭球面积口径有 1~3% 差异（方向不固定），
>   故阈值必须放宽到 1㎡/0.5% 才不误报。`--fix-mj` 重算后官方复检的极少量微差案例（1~2%）需人工核对图形。

### 10.6 修复后必复审

任何几何/拓扑修复后，重跑 `audit_topology.py` 验证：
```bash
... audit_topology.py --gdb 主库.gdb --gdb2 扩展库.gdb --out 复审.txt
```

## 十一、启用 Z+M+VCS 高程基准（规程"所有矢量数据采用 1985 国家高程基准"）

规程表14/表7 把"高程系统是否采用 1985 国家高程基准"列为"所有矢量数据"必检项。实测发现 GDB 图层分两种：带 Z（hasZ=True，已有 VCS）和无 Z（hasZ=False，无 VCS）。**为统一结构、满足规程，需给无 Z 图层启用 Z+M+VCS**。

### 11.1 判定现状（先扫描混态）

```python
import arcpy, os
for fc in arcpy.ListFeatureClasses():
    d = arcpy.Describe(fc)
    sr = d.spatialReference
    vcs = sr.VCS.datumName if sr.VCS else None
    print(f"{fc}: hasZ={d.hasZ} hasM={d.hasM} VCS={vcs}")
```

带 Z 图层通常 `VCS.datumName = Yellow_Sea_1985`（=1985 国家高程基准，EPSG datumCode=5137）。无 Z 图层 `sr.VCS = None`。

### 11.2 启用 Z+M+VCS 的正确方法（重建法）

ArcGIS **没有"给已有要素类启用 Z"的单一工具**。正确做法是**重建要素类**（与第九节残留 OID 处理同源）：

```python
import arcpy
arcpy.env.outputZFlag = "Enabled"
arcpy.env.outputMFlag = "Enabled"

# 参考一个已带 Z+VCS 的图层，取其 SR（含 VCS=Yellow_Sea_1985）
REF_SR = arcpy.Describe(r"库.gdb\已带Z的图层").spatialReference

def enable_z(gdb, fc):
    full = os.path.join(gdb, fc)
    desc = arcpy.Describe(full)
    if desc.hasZ:  # 已带 Z 跳过
        return
    orig_alias = desc.aliasName or ""    # ⚠️ 必须先记，重建会丢！
    orig_cnt = int(arcpy.GetCount_management(full).getOutput(0))
    geom_type = {"Point":"POINT","Polyline":"POLYLINE","Polygon":"POLYGON"}[desc.shapeType]

    # 1. 原图层改名
    tmp = full + "_orig_noZ"
    arcpy.management.Rename(full, os.path.basename(tmp))
    # 2. 新建 hasZ+hasM 图层（template 复制字段含字段别名，spatial_reference 带 VCS）
    arcpy.management.CreateFeatureclass(
        gdb, fc, geometry_type=geom_type,
        template=tmp, has_m="ENABLED", has_z="ENABLED",
        spatial_reference=REF_SR)
    # 3. 追加数据（Z/M 自动填 0）
    arcpy.management.Append(tmp, full, schema_type="NO_TEST")
    # 4. ⚠️ 恢复图层别名（关键！CreateFeatureclass 不继承图层别名）
    if orig_alias:
        arcpy.AlterAliasName(full, orig_alias)
    # 5. 删临时 + 校验
    arcpy.management.Delete(tmp)
    nd = arcpy.Describe(full)
    assert nd.hasZ and nd.hasM
    assert int(arcpy.GetCount_management(full).getOutput(0)) == orig_cnt
    assert (nd.aliasName or "") == orig_alias
```

完整批量脚本见 `scripts/gdb_audit/enable_z_vcs.py`（含失败自动回滚、逐层校验）。

### 11.3 ⚠️ 三个必踩的坑（实测验证）

**坑 1：备份必须用 `arcpy.management.Copy`，不能用 PowerShell `Copy-Item`**

GDB 是特殊目录型数据库，`Copy-Item` 复制时只拷贝文件外壳，**不复制系统表**，导致 arcpy 打开备份时 `ListFeatureClasses()` 返回空。
```python
# ❌ 失败：备份无效（图层数=0）
# PowerShell: Copy-Item 源.gdb 目标.gdb -Recurse
# ✅ 正确：用 arcpy
arcpy.management.Copy("源.gdb", "备份.gdb")
```

**坑 2：重建要素类会丢图层别名，必须用 `arcpy.AlterAliasName` 恢复**

`CreateFeatureclass(template=...)` 只继承**字段别名**（实测字段别名 100% 保留），但**不继承图层别名**（实测变空字符串）。必须记录原图层别名、重建后用 `arcpy.AlterAliasName` 恢复。

**坑 3：Pro3.4 改图层别名的 API 是 `arcpy.AlterAliasName`（全局），不是 `arcpy.management.AlterAliasName`**

```python
# ❌ 报错: module 'arcpy.management' has no attribute 'AlterAliasName'
arcpy.management.AlterAliasName(fc, alias)
# ✅ 正确：全局函数
arcpy.AlterAliasName(fc, alias)
```

### 11.4 启用后验证（必做）

```python
# 1. 一致性：所有图层 hasZ+hasM+VCS=Yellow_Sea_1985
# 2. 要素数：与启用前一致（无丢失）
# 3. audit_full.py 结构复审：0 错 0 警
```

实测汉川案例：主库 26 + 扩展库 5 = 31 个无 Z 图层启用 Z+M+VCS，全部通过，audit_full 复审 0 错 0 警。

### 11.5 规程依据

- 表14/表7"数据基础"："高程系统是否采用 1985 国家高程基准"，对象"**所有矢量数据**"，方式"自动"
- ESRI 中 `Yellow_Sea_1985`（datumCode=5137，factoryCode=5737）即"1985 国家高程基准"（以青岛黄海平均海水面为零点），规程政策名与 ESRI 地理名是同一基准
- 自动质检通过读取 `sr.VCS.datumName` 判定，无 VCS 的图层会被判不通过
