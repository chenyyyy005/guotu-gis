# 村庄规划建库 GDB 完整 Schema（逐图层逐字段）

> **数据来源**：CCTool（开源 LGPL-3.0）`Data/Village/村规空库.rar` 解压后的
> `村庄规划数据库.gdb` / `规划表格.gdb`，用 `arcpy.ListFields` 读取后原样固化。
> 本表是字段名/类型/长度/别名的**最准来源**（比从代码人工提取可靠）。
> 对应脚本：`scripts/village_build/village_schema.py`（`LAYERS` 字典）。

## 目录

- [一、GDB 与数据集组织](#一gdb-与数据集组织)
- [二、标准字段约定（全库通用）](#二标准字段约定全库通用)
- [三、各图层逐字段表](#三各图层逐字段表)
- [四、规划表格库（规划表格.gdb）— 3 个独立表](#四规划表格库规划表格gdb-3-个独立表)
- [五、管控边界类型 ↔ 代码 映射（来自管控边界表.xlsx）](#五管控边界类型--代码-映射来自管控边界表xlsx)

---

## 一、GDB 与数据集组织

村庄规划成果库由**两个 GDB** 组成：

| GDB | 别名 | 内容 |
|-----|------|------|
| `村庄规划数据库.gdb` | 空间库 | 3 个要素数据集 + 8 个空要素类（点/线/面） |
| `规划表格.gdb` | 表格库 | 3 个独立表（无几何） |

空间库内的 3 个要素数据集（Feature Dataset，需统一空间参考）：

| 数据集 | 含义 | 包含图层 | 几何 |
|--------|------|----------|------|
| `JJYZQ` | 基期与现状要素集 | CJDCQ（村级调查区）、CJDCQJX（村级调查区界线） | 面/线 |
| `JQXZ` | 基期现状要素集 | JQDLTB（基期地类图斑）、GGJCSSD（现状公服设施点） | 面/点 |
| `MBNGH` | 目标年规划要素集 | GHDLTB、GHGGJCSSD、GKBJ、LSWHBHQ | 面/点 |

---

## 二、标准字段约定（全库通用）

| 字段 | 类型 | 长度 | 别名 | 赋值规则 | 单位 |
|------|------|------|------|----------|------|
| `BSM` | Text | 20 | 标识码 | 村庄行政区代码(12位) + OBJECTID 左补零到 8 位 = 20 位定长 | — |
| `YSDM` | Text | 10 | 要素代码 | 每图层固定常量（见下方 YSDM 表） | — |
| `TBBH` | Text | 8 | 图斑编号 | = OBJECTID 字符串（GHDLTB/JQDLTB 用） | — |
| `GHDLMJ` | Double | — | 规划地类面积 | = round(SHAPE_Area, 2)（GHDLTB 用） | 平方米 |
| `MJ` | Double | — | 面积 | = round(SHAPE_Area, 2)（GKBJ 用） | 平方米 |
| `JSMJ` | Double | — | 计算面积 | = round(SHAPE_Area, 2)（CJDCQ 用） | 平方米 |
| `JQXZNMJ` | Double | — | 基期现状年面积 | = round(面积/10000, 6) | **公顷** |
| `GHMBNMJ` | Double | — | 规划目标年面积 | = round(面积/10000, 6) | **公顷** |
| `JQXZNBZ` | Single | — | 基期现状年比重 | = round(面积/总面积 × 1000000, 2) | ‰（千分比） |
| `GHMBNBZ` | Single | — | 规划目标年比重 | = round(面积/总面积 × 1000000, 2) | ‰ |
| `GHQNMJZJ` | Double | — | 规划期内面积增减 | = 规划目标 - 基期现状 | 公顷 |
| `XZQDM` | Text | 12 | 行政区代码 | = 村庄行政区代码 | — |
| `XZQMC` | Text | 100 | 行政区名称 | = 村庄名 | — |

> **BSM 生成函数**：`build_bsm(village_code, object_id)` = `village_code[:12] + str(object_id).zfill(8)[-8:]`
> 例：`build_bsm("350524101200", 1)` = `"35052410120000000001"`

### YSDM 要素代码常量表（每图层固定）

| 图层 | YSDM |
|------|------|
| CJDCQ（村级调查区） | `1000600400` |
| CJDCQJX（村级调查区界线） | `1000600500` |
| JQDLTB（基期地类图斑） | `2003010100` |
| GGJCSSD（现状公服设施点） | `2003010800` |
| GHDLTB（规划地类图斑） | `2003020210` |
| GHGGJCSSD（规划公服设施点） | `2003020810` |
| GKBJ（管控边界） | `2003020710` |
| LSWHBHQ（历史文化保护区） | `2003020910` |

---

## 三、各图层逐字段表

### 3.1 CJDCQ（村级调查区）— 数据集 JJYZQ / Polygon

| 字段 | 类型 | 长度 | 别名 | 系统? |
|------|------|------|------|-------|
| OBJECTID | OID | — | OBJECTID | 是 |
| SHAPE | Geometry | — | SHAPE | 是 |
| BSM | Text | 20 | 标识码 | 否 |
| YSDM | Text | 10 | 要素代码 | 否 |
| ZLDWDM | Text | 19 | 坐落单位代码 | 否 |
| ZLDWMC | Text | 60 | 坐落单位名称 | 否 |
| JSMJ | Double | — | 计算面积 | 否 |
| CZLX | Text | 20 | 村庄类型 | 否 |
| MSSM | Text | 255 | 描述说明 | 否 |
| BZ | Text | 255 | 备注 | 否 |
| SHAPE_Length | Double | — | SHAPE_Length | 是 |
| SHAPE_Area | Double | — | SHAPE_Area | 是 |

**创建逻辑**：融合"现状用地"（按 ZLDWDM;ZLDWMC）→ 追加到空库 CJDCQ → 写 BSM/YSDM=1000600400/JSMJ/CZLX。

### 3.2 CJDCQJX（村级调查区界线）— 数据集 JJYZQ / Polyline

| 字段 | 类型 | 长度 | 别名 | 系统? |
|------|------|------|------|-------|
| OBJECTID | OID | — | OBJECTID | 是 |
| SHAPE | Geometry | — | SHAPE | 是 |
| BSM | Text | 20 | 标识码 | 否 |
| YSDM | Text | 10 | 要素代码 | 否 |
| JXLX | Text | 6 | 界线类型 | 否 |
| JXXZ | Text | 6 | 界线性质 | 否 |
| JXSM | Text | 100 | 界线说明 | 否 |
| BZ | Text | 255 | 备注 | 否 |
| SHAPE_Length | Double | — | SHAPE_Length | 是 |

**YSDM** = `1000600500`。

### 3.3 JQDLTB（基期地类图斑）— 数据集 JQXZ / Polygon

字段最多（23 个，含三调地类属性）。YSDM = `2003010100`。

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID | OID | — | OBJECTID |
| SHAPE | Geometry | — | SHAPE |
| BSM | Text | 20 | 标识码 |
| YSDM | Text | 10 | 要素代码 |
| TBBH | Text | 8 | 图斑编号 |
| JQDLBM | Text | 6 | 基期地类编码 |
| JQDLMC | Text | 60 | 基期地类名称 |
| QSXZ | Text | 2 | 权属性质 |
| QSDWDM | Text | 19 | 权属单位代码 |
| QSDWMC | Text | 60 | 权属单位名称 |
| ZLDWDM | Text | 19 | 坐落单位代码 |
| ZLDWMC | Text | 60 | 坐落单位名称 |
| TBMJ | Double | — | 图斑面积 |
| KCDLBM | Text | 5 | 扣除地类编码 |
| KCXS | Single | — | 扣除地类系数 |
| KCMJ | Double | — | 扣除地类面积 |
| TBDLMJ | Double | — | 图斑地类面积 |
| GDLX | Text | 2 | 耕地类型 |
| GDPDJB | Text | 2 | 耕地坡度级别 |
| SJNF | SmallInteger | — | 数据年份 |
| BZ | Text | 255 | 备注 |
| Shape_Length | Double | — | Shape_Length |
| Shape_Area | Double | — | Shape_Area |

**创建逻辑**：追加"现状用地"到空库 JQDLTB → 写 BSM/YSDM=2003010100。

### 3.4 GGJCSSD（现状公服设施点）— 数据集 JQXZ / Point

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID / SHAPE | — | — | 系统 |
| BSM | Text | 20 | 标识码 |
| YSDM | Text | 10 | 要素代码 |
| SSLXMC | Text | 60 | 公共服务设施和基础设施类型名称 |
| SSLXDM | Text | 4 | 公共服务设施和基础设施类型代码 |
| BZ | Text | 255 | 备注 |

**YSDM** = `2003010800`。

### 3.5 GHDLTB（规划地类图斑）— 数据集 MBNGH / Polygon

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID / SHAPE / SHAPE_Length / SHAPE_Area | — | — | 系统 |
| BSM | Text | 20 | 标识码 |
| YSDM | Text | 10 | 要素代码 |
| TBBH | Text | 8 | 图斑编号 |
| GHDLBM | Text | 6 | 规划地类编码 |
| GHDLMC | Text | 60 | 规划地类名称 |
| GHDLMJ | Double | — | 规划地类面积 |
| SSBJLX | Text | 5 | 所属边界类型 |
| BZ | Text | 255 | 备注 |

**YSDM** = `2003020210`。**SSBJLX** 取值：`Z`=城镇空间、`T`=村庄弹性发展区（为 T 时转空，不留标识）。
**创建逻辑**：追加"规划用地"→ 写 GHDLMJ=round(SHAPE_Area,2)、TBBH=OBJECTID、SSBJLX 处理。

### 3.6 GHGGJCSSD（规划公服设施点）— 数据集 MBNGH / Point

| BSM/YSDM/BZ | 同标准 | | |
| GHSSLXDM | Text | 4 | 公共服务设施和基础设施类型代码 |
| GHSSLXMC | Text | 60 | 公共服务设施和基础设施类型名称 |

**YSDM** = `2003020810`。

### 3.7 GKBJ（管控边界）— 数据集 MBNGH / Polygon ⭐ 核心质检图层

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID / SHAPE / SHAPE_Length / SHAPE_Area | — | — | 系统 |
| BSM | Text | 20 | 标识码 |
| YSDM | Text | 10 | 要素代码 |
| GKBJLXMC | Text | 60 | 管控边界类型名称 |
| GKBJLXDM | Text | 4 | 管控边界类型代码 |
| MJ | Double | — | 面积 |
| BZ | Text | 255 | 备注 |

**YSDM** = `2003020710`。**GKBJLXMC/GKBJLXDM** 8 类（见质量规则文档的管控边界类型映射）。
**创建逻辑**：最复杂，含碎斑 Eliminate + 集中区面积递归判断（详见 `quality-rules.md`）。

### 3.8 LSWHBHQ（历史文化保护区）— 数据集 MBNGH / Polygon

| BSM/YSDM/BZ | 同标准 | | |
| LSWHLX | Text | 60 | 历史文化保护区类型 |
| LSWHLXDM | Text | 2 | 管控边界类型代码 |
| JBDM | Text | 2 | 级别代码 |

**YSDM** = `2003020910`。

---

## 四、规划表格库（规划表格.gdb）— 3 个独立表

### 4.1 GHZBB（规划指标表）— Table

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID | OID | — | — |
| XZQDM | Text | 12 | 行政区代码 |
| XZQMC | Text | 100 | 行政区名称 |
| ZBMC | Text | 100 | 指标名称 |
| ZBSX | Text | 10 | 指标属性 |
| ZBDW | Text | 10 | 指标单位 |
| XZJQN | Double | — | 现状基期年指标 |
| GHMBN | Double | — | 规划目标年指标 |

### 4.2 KJGNJGTZB（空间功能结构调整表）— Table

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID | OID | — | — |
| XZQDM | Text | 12 | 行政区代码 |
| XZQMC | Text | 100 | 行政区名称 |
| YDLXBM | Text | 20 | 用地类型编码 |
| YDLXMC | Text | 60 | 用地类型名称 |
| JQXZNMJ | Double | — | 基期现状年面积（公顷） |
| JQXZNBZ | Single | — | 基期现状年比重（‰） |
| GHMBNMJ | Double | — | 规划目标年面积（公顷） |
| GHMBNBZ | Single | — | 规划目标年比重（‰） |
| GHQNMJZJ | Double | — | 规划期内面积增减（公顷） |

### 4.3 JQJSXMJHB（基期建设项目用地汇总表）— Table

| 字段 | 类型 | 长度 | 别名 |
|------|------|------|------|
| OBJECTID | OID | — | — |
| XZQDM | Text | 12 | 行政区代码 |
| XZQMC | Text | 100 | 行政区名称 |
| XMLX | Text | 20 | 项目类型 |
| XMMC | Text | 100 | 项目名称 |
| YDMJ | Single | — | 用地面积 |
| GDCS | SmallInteger | — | 高度层数 |
| FMGK | Text | 100 | 风貌管控 |
| JSNX | Text | 20 | 建设年限 |
| TZE | Double | — | 投资额 |
| JYZJLY | Text | 100 | 建议资金来源 |
| BZ | Text | 255 | 备注 |

---

## 五、管控边界类型 ↔ 代码 映射（来自管控边界表.xlsx）

| 管控边界类型名称 | 代码 |
|------------------|------|
| 一般生态空间 | 0101 |
| 生态保护红线 | 0102 |
| 一般农业空间 | 0201 |
| 永久基本农田 | 0202 |
| 村庄集中建设区 | 0301 |
| 村庄弹性发展区 | 0302 |
| 城镇空间 | 0400 |
| 其他 | 0900 |

> 建库时 GKBJ 图层的 `GKBJLXMC`（名称）按业务逻辑赋值后，`GKBJLXDM`（代码）通过本表查得。
