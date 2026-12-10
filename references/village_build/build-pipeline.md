# 村庄规划建库流水线（10 步顺序 + 每步输入输出 + 质检点）

> **来源**：CCTool（开源 LGPL-3.0）`Scripts/Village/ToGDB/VgCreateAll.cs`（总调度）+
> 各 `VgCreate*.cs`（单步触发器）+ `VG.cs`（算法实现）。
> 本文档把建库 SOP 提炼为流程编排，执行时通过 ArcPy 依次完成每一步。

---

## 一、前置：输入数据与目录约定

### 输入数据（建库前必须准备）

| 输入 | 要求 | 必备字段 |
|------|------|----------|
| **现状用地**（面） | 三调或基期地类图斑 | ZLDWDM, ZLDWMC, JQDLBM, JQDLMC, CZCSXM |
| **规划用地**（面） | 规划地类图斑 | GHDLBM, GHDLMC, SSBJLX |
| **现状公服**（点） | 现状公共设施点 | SSLXMC |
| **规划公服**（点） | 规划公共设施点 | GHSSLXMC |
| **永久基本农田**（面） | 选填，缺失只警告 | — |
| **生态保护红线**（面） | 选填，缺失只警告 | — |
| **文保**（面） | 历史文化保护 | LSWHLX, JBDM |

> **坐标系一致性硬要求**：永农/生态红线的 SpatialReference 必须与"现状用地"（三调坐标系）一致。

### 目录约定（CCTool 惯例，可自定义）

```
工程根/
├── 1-输入文件/          # 每个村庄一个 .xlsx(指标项) + 同名 .gdb(现状/规划数据)
│   ├── XX村.xlsx
│   └── XX村.gdb
└── 2-输出文件/          # 建库产物
    ├── XX村数据库/      # 含 村庄规划数据库.gdb + 规划表格.gdb
    └── XX村表格+图集/   # 成果表 + 图
```

### Excel 指标项（建库前必备 7 项）

`1-输入文件/XX村.xlsx` 必须包含：村庄名称、村庄类型、规划期限、现状人口、规划人口、现状自然和文化遗产、规划自然和文化遗产。
其中“村庄名称”在通用模板中常含 市/县/实验区/区 等行政区划字样（具体命名口径按地方规程核对）。

---

## 二、建库 10 步流水线（严格按序，后步依赖前步）

```
Prepare(质检) → Step1-8(空间库 MBNGH/JQXZ/JJYZQ) → Step9-10(表格库)
```

| 步 | 图层 | 数据集/GDB | 几何 | 输入 | 输出 | YSDM |
|----|------|-----------|------|------|------|------|
| **0** | （质检） | — | — | 全部输入数据 | 检查报告 | — |
| 1 | CJDCQ | JJYZQ | 面 | 现状用地 | 村级调查区 | 1000600400 |
| 2 | CJDCQJX | JJYZQ | 线 | CJDCQ | 村级调查区界线 | 1000600500 |
| 3 | JQDLTB | JQXZ | 面 | 现状用地 | 基期地类图斑 | 2003010100 |
| 4 | GGJCSSD | JQXZ | 点 | 现状公服 | 现状公服设施点 | 2003010800 |
| 5 | GHDLTB | MBNGH | 面 | 规划用地 | 规划地类图斑 | 2003020210 |
| 6 | GHGGJCSSD | MBNGH | 点 | 规划公服 | 规划公服设施点 | 2003020810 |
| 7 | **GKBJ** | MBNGH | 面 | 规划用地+永农+生态红线 | 管控边界（含质检） | 2003020710 |
| 8 | LSWHBHQ | MBNGH | 面 | 文保 | 历史文化保护区 | 2003020910 |
| 9 | KJGNJGTZB | 规划表格.gdb | 表 | GHDLTB+JQDLTB | 空间功能结构调整表 | — |
| 10 | GHZBB | 规划表格.gdb | 表 | KJGNJGTZB+GKBJ | 规划指标表 | — |

---

## 三、各步骤详解

### Step 0：建库前质检（Prepare）

执行 `check_village_gdb.py` 或人工核对：
1. **数据完整性**：6 个必备图层是否齐全 + 字段是否齐全 + Excel 指标 7 项
2. **几何质量**：现状/规划用地的自相交、空几何、短段、面层重叠/空隙
3. **坐标系一致性**：永农/生态红线 vs 现状用地

### Step 1：CJDCQ（村级调查区）

- **输入**：现状用地（面）
- **操作**：Dissolve(现状用地, by="ZLDWDM;ZLDWMC") → 单部件 → 追加空库 CJDCQ
- **字段写**：BSM(村庄码+OBJECTID补零)、YSDM=1000600400、JSMJ=round(SHAPE_Area,2)、CZLX=村庄类型

### Step 2：CJDCQJX（村级调查区界线）

- **输入**：CJDCQ（面）
- **操作**：面转线（Polygon to Line）→ 追加空库 CJDCQJX
- **字段写**：BSM、YSDM=1000600500、JXLX/JXXZ/JXSM（界线类型/性质/说明，按业务填）

### Step 3：JQDLTB（基期地类图斑）

- **输入**：现状用地（面）
- **操作**：追加现状用到空库 JQDLTB（字段映射：JQDLBM←现状地类编码、JQDLMC←名称）
- **字段写**：BSM、YSDM=2003010100、TBBH、TBMJ、三调属性字段（QSXZ/KCDLBM/KCXS 等）

### Step 4：GGJCSSD（现状公服设施点）

- **输入**：现状公服（点）
- **操作**：追加到空库 GGJCSSD
- **字段写**：BSM、YSDM=2003010800、SSLXMC/SSLXDM

### Step 5：GHDLTB（规划地类图斑）⭐

- **输入**：规划用地（面）
- **操作**：追加规划用地到空库 GHDLTB（GHDLBM/GHDLMC/SSBJLX 字段映射）
- **字段写**：
  - GHDLMJ = round(SHAPE_Area, 2)（规划地类面积，平方米）
  - TBBH = str(OBJECTID)
  - SSBJLX 处理：`Z`=城镇空间保留；`T`=村庄弹性发展区，**转空**（弹性区不留标识）
  - BSM、YSDM=2003020210

### Step 6：GHGGJCSSD（规划公服设施点）

- **输入**：规划公服（点）
- **操作**：追加到空库 GHGGJCSSD
- **字段写**：BSM、YSDM=2003020810、GHSSLXDM/GHSSLXMC

### Step 7：GKBJ（管控边界）⭐⭐ 最复杂，含质检算法

详见 `quality-rules.md` 的"GKBJ 碎斑+集中区递归算法"。核心步骤：
1. 构建村庄边界（Dissolve 现状用地）
2. Clip 生态红线 / 永农到村庄边界
3. 规划用地通过 `用地用海代码_管控分区.xlsx` 映射管控分区类型（GHDLBM→GKBJLXMC）
4. Update 叠加（生态红线优先、永农次之）
5. 碎斑 Eliminate（默认两级参考阈值：`<16m²` 仅非保护区、`<1m²` 全部；具体阈值按地方规程调整）
6. **集中区面积递归判断**（DissolveGKBJ + ReDissolve，详见质量规则）
7. 追加到空库 GKBJ，写 BSM/YSDM=2003020710/MJ=GKBJLXDM(按名称查代码)

### Step 8：LSWHBHQ（历史文化保护区）

- **输入**：文保（面）
- **操作**：追加到空库 LSWHBHQ
- **字段写**：BSM、YSDM=2003020910、LSWHLX/LSWHLXDM/JBDM

### Step 9：KJGNJGTZB（空间功能结构调整表）

- **输入**：JQDLTB（基期）+ GHDLTB（规划）
- **操作**：按"用地类型编码"分别统计基期/规划面积 → 算比重(‰)与增减
- **字段写**：XZQDM/XZQMC/YDLXBM/YDLXMC/JQXZNMJ(公顷)/JQXZNBZ(‰)/GHMBNMJ/GHMBNBZ/GHQNMJZJ
- **单位换算**：面积 /10000=公顷；比重 = 面积/总面积 × 1000000 = ‰

### Step 10：GHZBB（规划指标表）

- **输入**：KJGNJGTZB + GKBJ
- **操作**：抽取耕地/林地/湿地/公服等指标项（13 项约束性/预期性指标）
- **字段写**：ZBMC/ZBSX/ZBDW/XZJQN/GHMBN

---

## 四、建库后：成果输出

### 成果表（4 张 Excel）

执行 `build_indicator_tables.py`，从 GHDLTB/JQDLTB/GKBJ 统计生成：

| 表 | 来源 | 列结构 |
|----|------|--------|
| 现状指标表.xlsx | JQDLTB | 用地类型(列4) + 基期面积(列5) + 比重(列6) |
| 空间功能结构调整表.xlsx | JQDLTB+GHDLTB | 用地类型(列4) + 基期面积/比重(列5,6) + 规划面积/比重(列7,8) + 增减(列9) |
| 规划指标一览表.xlsx | KJGNJGTZB+GKBJ | 序号/指标/属性/单位(列1-4) + 现状(列5) + 规划(列6) |
| 国土空间管控表.xlsx | GKBJ | 管控类型(列2) + 面积公顷(列3) + 占比%(列4) |

### 成果图（3 张，可选，指向 village-planning-map skill）

- 村域现状图、村域规划图、国土空间管控图（制图样式见 `village-planning-map` skill）

---

## 五、地方版差异（默认通用版，可选）

| 版本 | 差异点 | 文件 |
|------|--------|------|
| 湖北 | 用地功能映射 + 边界内版本 | `Data/Excel/湖北村规/` |
| 山西 | 用地功能映射 | `Data/Excel/【山西】用地用海代码_村庄功能.xlsx` |
| 浙江 | 空间功能结构调整表 | `Data/Excel/【浙江】空间功能结构调整表.xlsx` |
| 青海 | 空间功能结构调整表 | `Data/Excel/【青海】空间功能结构调整表.xlsx` |

默认用通用版 `用地用海代码_村庄功能.xlsx`，地方版作为可选参数切换。
