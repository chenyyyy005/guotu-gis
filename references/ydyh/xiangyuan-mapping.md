# 湘源控规用地数据 → 标准 GHYD 字段映射与整理流程

> **湘源控规**(基于 AutoCAD 的控规编制辅助软件)导出的用地数据使用自有字段命名
> (LANDCODE/LANDNAME/LANDINDEX 等),与国土空间规划**控规用地层 GHYD**的标准字段
> (YDFLDM/YDFLMC/DKBH/RJLSX 等)不一致。本 reference 把这套转换 know-how 固化下来。
>
> 算法思想源自 CCTool `Scripts/GHApp/KG/YDArrange.xaml.cs`(304 行, LGPL-3.0),
> 重新整理为字段映射表 + 处理流程描述,不直接搬运 CCTool 代码。

## 目录

- [一、为什么要单独讲(核心壁垒)](#一为什么要单独讲核心壁垒)
- [二、字段映射表(核心,改名 + 算值)](#二字段映射表核心改名--算值)
- [三、标准处理流程(Clip → Erase → Update → 补道路 → 字段整理)](#三标准处理流程clip--erase--update--补道路--字段整理)
- [四、湘源编码体系核对(最易踩坑)](#四湘源编码体系核对最易踩坑)
- [五、与 B2 现有能力的衔接(并入 B2 的合理性)](#五与-b2-现有能力的衔接并入-b2-的合理性)
- [六、硬编码坑(来自 CCTool YDArrange 源码)](#六硬编码坑来自-cctool-ydarrange-源码)
- [七、脚本化(scripts/ydyh/xiangyuan_to_ghyd.py)](#七脚本化scriptsydyhxiangyuan_to_ghydpy)
- [数据来源与许可](#数据来源与许可)

## 一、为什么要单独讲(核心壁垒)

湘源控规是国内规划行业最常用的控规编制软件之一,产出的用地数据有三大特征 AI 拿不到:

1. **字段命名私有**:LANDCODE/LANDNAME/LANDINDEX/MAXCASRAT/MAXBUDRAT/MINGRNRAT/MAXHEIGHT
   等命名约定,不是国标 schema
2. **控规指标字段特殊**:容积率上限(MAXCASRAT)/建筑密度上限(MAXBUDRAT)/绿地率下限
   (MINGRNRAT)/建筑高度上限(MAXHEIGHT),与 GHYD 的 RJLSX/JZMDSX/LDLXX/JZGDSX 对应
3. **编码体系需核对**:湘源 LANDCODE 可能是旧版字母前缀(S1/R1/B1)、老版数字编码、
   或新版用地用海编码,不能假设一定是新版

## 二、字段映射表(核心,改名 + 算值)

| 湘源字段 | 标准 GHYD 字段 | 中文含义 | 处理方式 |
|---------|---------------|---------|---------|
| LANDINDEX | DKBH | 地块编号 | 直接改名(湘源地块编号 → GHYD 地块编号) |
| LANDCODE | YDFLDM | 用地分类代码 | 直接改名(**需核对编码体系,见第四节**) |
| LANDNAME | YDFLMC | 用地分类名称 | 直接改名 |
| MAXCASRAT | RJLSX | 容积率上限 | 直接改名 |
| MAXBUDRAT | JZMDSX | 建筑密度上限 | 直接改名 |
| MINGRNRAT | LDLXX | 绿地率下限 | 直接改名 |
| MAXHEIGHT | JZGDSX | 建筑高度上限 | 直接改名 |
| SHARESUp | PTSS | 配套设施 | 直接改名(注意湘源字段大小写可能是 SHARESUp/SHARESUP) |
| REMARK | BZXX | 备注 | 直接改名 |
| (新建) | BSM | 标识码 | **算值**:行政区码(6 位)+ OBJECTID 补零到 16 位 |
| (固定) | YSDM | 要素代码 | **固定值**:GHYD 用地用海要素代码 `2090020840` |
| (删除) | - | UNITNAME/LANDAREA/TOTALAREA/BULDAREA/CONTRLTXT/GHQX/ORIG_FID | 不入标准 schema,转换后删除 |
| (重算) | - | BSM/YSDM/XZQDM/XZQMC | 湘源原始值不入库,转 GHYD 后重新计算 |

**字段改名流程(通过 ArcPy 依次 AlterField 即可)**:
```
arcpy.management.AlterField(fc, "LANDINDEX", "DKBH", "DKBH", "地块编号")
arcpy.management.AlterField(fc, "LANDCODE",  "YDFLDM", "YDFLDM", "用地分类代码")
arcpy.management.AlterField(fc, "LANDNAME", "YDFLMC", "YDFLMC", "用地分类名称")
arcpy.management.AlterField(fc, "MAXCASRAT", "RJLSX", "RJLSX", "容积率上限")
arcpy.management.AlterField(fc, "MAXBUDRAT", "JZMDSX", "JZMDSX", "建筑密度上限")
arcpy.management.AlterField(fc, "MINGRNRAT", "LDLXX", "LDLXX", "绿地率下限")
arcpy.management.AlterField(fc, "MAXHEIGHT", "JZGDSX", "JZGDSX", "建筑高度上限")
arcpy.management.AlterField(fc, "SHARESUp",  "PTSS",  "PTSS",  "配套设施")  # 注意大小写
arcpy.management.AlterField(fc, "REMARK",    "BZXX",  "BZXX",  "备注信息")
```

## 三、标准处理流程(Clip → Erase → Update → 补道路 → 字段整理)

湘源导出的用地范围通常超出规划范围,且**规划范围内的道路用地在湘源里往往是空缺**
(湘源只画地块,道路留白)。完整整理流程:

```
输入:
  fc = 湘源用地层(含 LANDCODE/LANDNAME 等字段)
  fw = 规划范围层(用作裁剪边界)

步骤 1: Clip(fc, fw) → clip
  湘源数据按规划范围裁剪,得到范围内的用地

步骤 2: Erase(fw, clip) → erase
  规划范围里没被湘源覆盖的部分(通常是道路红线内、未被画为地块的区域)

步骤 3: Update(clip, erase) → out
  合并 clip 和 erase(Update 会处理重叠:erase 几何覆盖 clip,边界以 erase 为准)
  → out 是一个覆盖整个规划范围的合并图层,但 erase 部分的 LANDCODE/LANDNAME 为空

步骤 4: 补道路用地(erase 部分 LANDCODE/LANDNAME 为空)
  - LANDCODE 为空 → 填 "1207"(城镇村道路用地,新版用地用海 2023 的道路编码)
  - LANDNAME 为空 → 填 "城镇村道路用地"
  - 用字段计算器或 UpdateCursor 处理

步骤 5(可选): 字段整理(改名 + 算 BSM/YSDM + 删旧字段)
  - 删除 BSM/YSDM/XZQDM/XZQMC(若湘源有这些字段,后面重算)
  - 字段改名(见第二节映射表)
  - 新建 BSM 字段:行政区码(6 位)+ OBJECTID 补零到 16 位
  - 新建 YSDM 字段:固定 "2090020840"(GHYD 用地用海要素代码)
  - 删除剩余不入库的湘源字段(UNITNAME/LANDAREA/TOTALAREA/BULDAREA/CONTRLTXT/GHQX/ORIG_FID)
```

**关键坑:补道路用地的编码 1207 是新版用地用海编码**。若用户的湘源数据 LANDCODE 是
旧版字母前缀(S1/R1/B1)或老版数字编码,补道路时**不应**直接填 1207,而应填与数据
编码体系一致的值(详见第四节)。CCTool YDArrange 直接填 1207 是因为它假设湘源数据
已经是新版编码预处理过。

## 四、湘源编码体系核对(最易踩坑)

湘源的 LANDCODE 字段**编码体系不固定**,可能是以下三种之一,转换前必须抽样核对:

### 4.1 三种可能的编码体系

| 体系 | 样例 | 说明 | 处理 |
|------|------|------|------|
| **新版用地用海(2023)** | `1207` `0101` `0701` | 数字编码,与 GHYD YDFLDM 一致 | **直接改名即可**,补道路填 1207 |
| **旧版用地用海(2020前)** | `1207` `0203橡胶园` | 数字编码,但部分名称/归属已变 | **先用 B2 旧版转新版能力**(`old_to_new.py`)处理,再改名 |
| **湘源字母前缀(老控规编码)** | `R1` `B1` `S1` `G1` | R=居住/B=商业/S=道路/G=绿地,控规行业老编码 | **需先映射为用地用海编码**(R→01/B→09/S→12/G→14 等),无现成脚本,AI 需查地类名称人工映射 |

### 4.2 如何抽样判断(执行前必做)

```
1. 打开湘源图层属性表,抽样 5-10 行 LANDCODE/LANDNAME
2. 判断编码体系:
   - 全是数字(2/4/6位) → 用地用海体系(新版或旧版)
   - 含字母前缀(R/B/S/G/M/U/A) → 湘源老控规编码
3. 若是用地用海体系,进一步判断新旧版(查特征码):
   - LANDNAME 含"橡胶园"(非"橡胶园地")/ "乡村道路用地"(非"农村道路")/ "娱乐康体" → 旧版
   - 含"橡胶园地"/"农村道路"/"娱乐用地" → 新版
   详见 references/ydyh/old-to-new-mapping.md 第四节版本识别表
```

### 4.3 旧版字母前缀的常见映射(供 AI 人工映射参考)

| 湘源字母编码 | 对应用地用海(新版) | 说明 |
|------------|-------------------|------|
| R/R1/R2/R3 | 01 居住用地 | R1=一类居住/R2=二类居住/R3=三类居住 |
| B/B1/B2 | 09 商业服务业用地 | B1=商业/B2=商务 |
| S/S1/S2 | 12 交通运输用地(道路) | S1=城市道路/S2=交通枢纽 |
| G/G1/G2/G3 | 14 绿地与开敞空间用地 | G1=公园绿地/G2=防护绿地/G3=广场用地 |
| M/M1/M2/M3 | 10 工矿用地 | M1=一类工业/M2=二类工业/M3=三类工业 |
| U/U1/U2 | 13 公用设施用地 | U1=供应/U2=环境 |
| A/A1-A9 | 15 特殊用地(公共管理) | 行政/教育/医疗等 |
| E/E1/E2/E9 | 16-17 陆地水域/其他土地 | E1=水域/E2=农林用地 |

**注意**:湘源字母编码体系在不同地区/版本有差异(有的用 R/B/S,有的用 R1/B1/S1),
**没有统一标准字典**。AI 遇到字母前缀编码时,应:
1. 先列出数据中出现的所有 LANDCODE + LANDNAME 组合
2. 按 LANDNAME 中文名称(如"二类居住用地")反查用地用海编码
3. 与用户确认映射关系后再批量转换

## 五、与 B2 现有能力的衔接(并入 B2 的合理性)

本 reference 并入 `yongdiyonghai-classify` 是因为湘源数据整理的**核心前置步骤**正是
B2 已有的能力:

```
湘源数据(旧版编码) ──[B2: old_to_new.py 旧版转新版]──> 新版编码
       │
       └──[本 reference: 字段改名 + 补道路 + 整理]──> 标准 GHYD
                                                       │
                                                       └──[B2: classify_ydyh.py 分级]
                                                           → DLBM_1/2/3 分级字段
                                                           → summary_ydyh.py 面积汇总
```

即:湘源数据整理 → B2 旧版转新版 → B2 分级/汇总,是一条完整的链路,无需另起 skill。

## 六、硬编码坑(来自 CCTool YDArrange 源码)

### 6.1 行政区码硬编码(必须替换)

CCTool YDArrange 源码里 BSM 计算硬编码了 `'350524'`(福建省泉溪县/安溪县示例):

```csharp
// CCTool 原码(示例,勿照搬)
row["BSM"] = "350524" + oid.ToString().PadLeft(10, '0');  // 6位行政区码 + 10位OID
```

**正确做法**:行政区码必须用用户实际的行政区码(6 位,从 XZQDM 字段或用户指定取),
不要照搬 350524。BSM 格式 = 行政区码(6 位)+ OBJECTID 补零到 10 位,合计 16 位。

### 6.2 YSDM 固定值(GHYD 专用)

GHYD 图层的 YSDM 固定 `2090020840`(用地用海面要素的要素代码)。不同图层 YSDM 不同
(如 GHDLTB 总体规划用地层 YSDM 是另一个值),不要跨图层套用。

### 6.3 控规空库模板(CCTool 内嵌资源,不可搬)

CCTool 用 `Data.gdb.控规空库.gdb.rar`(内嵌二进制资源)作字段模板,从模板 GDB 复制
GHYD 的完整字段结构到输出图层。本 skill **不能搬这个 rar**(二进制 + LGPL 协议纠缠)。

**替代方案**:
- 让用户提供已有的控规空库模板 GDB(行业通用,规划单位都有)
- 或让 AI 按 GHYD 标准 schema(YDFLDM/YDFLMC/DKBH/RJLSX/JZMDSX/LDLXX/JZGDSX/PTSS/BZXX/BSM/YSDM)
  用 AddField 逐个建字段(字段清单见本 reference 第二节映射表右列)
- 字段类型参考:YDFLDM/YDFLMC/DKBH/PTSS/BZXX/BSM/YSDM = TEXT(60),
  RJLSX/JZMDSX/LDLXX/JZGDSX = DOUBLE(控规指标,小数)

## 七、脚本化(scripts/ydyh/xiangyuan_to_ghyd.py)

本 skill 提供 `scripts/ydyh/xiangyuan_to_ghyd.py` 脚本,固化了完整的整理流程
(Clip + Erase + Update + 补道路 + 字段改名 + 删旧字段),用 ArcGIS Pro 内置 ArcPy Python 运行:

```powershell
python scripts/ydyh/xiangyuan_to_ghyd.py --fc "<湘源图层>" --fw "<规划范围>" --out "<输出GHYD>" --admin-code 350524 [--skip-add-fields]
```

脚本参数:
- `--fc`:湘源用地图层(必填,含 LANDCODE/LANDNAME 等字段)
- `--fw`:规划范围图层(必填,裁剪边界)
- `--out`:输出 GHYD 图层路径(必填)
- `--admin-code`:行政区码(6 位,用于 BSM 计算,必填,不要用 CCTool 默认的 350524)
- `--skip-add-fields`:跳过字段整理步骤(只做 Clip/Erase/Update/补道路,不改名)

若用户数据是旧版/字母编码,**先调 B2 的 `old_to_new.py` 转新版,再用本脚本**。

## 数据来源与许可

- 字段映射规则源自 CCTool `Scripts/GHApp/KG/YDArrange.xaml.cs`(LGPL-3.0)
- 湘源字母编码 → 用地用海映射参考行业通用控规编码约定(无统一国标)
- 算法思想借鉴 CCTool,代码重新实现为 Python,无直接代码搬运
- 本 skill 以 GPL-3.0 协议发布（本包 `assets/admin_code/lgpl-notice.txt` 已保留 CCTool 的 LGPL-3.0 声明）
