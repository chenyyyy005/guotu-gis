# guotu-gis（国土规划工具箱）

面向国土空间规划、勘测定界与矢量数据质检转换的本地离线工具箱 Skill，涵盖三调与用地用海统计、勘界地类回推、界址点成果表、部委明文报批 TXT 互转、三区三线占用分析、村庄规划建库成图、矢量几何与动态维护 GDB 质检、离线行政区代码/BSM 查询以及按渲染符号导出 DXF/CAD。不用于常规专题制图排版（见相邻 `arcgispro-zhitu`）或 QGIS。

## 有什么用

将国土空间规划与勘测定界高频且易踩坑的确定性流程沉淀为按需加载的规范字典与可复现 Python/ArcPy 脚本，避免手写重造编码映射、漏扣耕地田坎、误编 BSM 豁免层、错配报批坐标顺序或遗漏几何/拓扑缺陷。

## 最终交付物

按所选业务模块产出对应工程文件与表格（均输出到用户指定目录）：

- **编码与统计汇总**：写入分级字段的 GDB/要素类副本、三调/用地用海/三线占用 Excel 汇总表、村庄规划三份同口径面积 CSV 与 4 张成果表。
- **勘测定界与上报**：西北角起算顺逆时针重排后的界址点成果表 Excel（简洁版/多页版）、7 套部委格式明文报批 TXT 或解析回的要素类、地类回推图层与逐图斑转换明细表。
- **建库与质检**：标准村庄规划空间库与表格库空库、动态维护 GDB 结构/值域/BSM/拓扑/高程质检报告（文本/JSON）、几何检查报告与 `--mode copy` 修复副本。
- **格式与区划工具**：离线行政区查询/回填结果、20 位 BSM 标识码、保留真彩色与 SOLID Hatch 填充的 DXF 文件。

## 安装

1. **让 Agent 安装（推荐）**：向你的 Agent 发送：
   「请帮我安装这个 Skill：`https://github.com/chenyyyy005/guotu-gis`」
2. **使用命令安装**：
   ```text
   npx skills add chenyyyy005/guotu-gis
   ```
   （`npx` 仅作为可选安装入口，需要 Node.js；Node.js 并非本 Skill 运行依赖。）
3. **手动安装**：将仓库目录（命名为 `guotu-gis`）复制到你的 Agent 全局或项目 Skill 目录即可。

> **布局模板说明**：公开仓库不含带特定地区/个人路径的 `.aprx`/`.pagx` 模板文件；村庄规划底图脚本在缺少辅助 `muban.aprx` 时会自动降级按默认符号加载，现状图排版可导入本地自备 `.pagx` 模板（详见 `references/village-map-layout.md`）。

## 配置与密钥

- **无需额外配置、无需初始化、无需任何 API Key**。
- 所有离线编码字典与模板随 Skill 自带，开箱即用；项目级参数（如几何质检阈值、地类回推配置 JSON、地方动态维护容差、带号与小数位）均在运行时通过命令行参数或外部 JSON 传入，不修改 Skill 源码。

## 使用

用自然语言直接描述国土规划、勘测定界或质检任务即可自动触发，例如：

- 给这个三调 DLTB 图层加一级/二级/三大类字段并扣田坎汇总成公顷表
- 把用地用海旧版编码转 2023 新版，或整理湘源控规图层为标准 GHYD
- 按方案 A 做建设用地地类回推并先预检未分类编码
- 把宗地面按西北角起算顺逆时针重排，导出多页界址点成果表 Excel
- 导出供地 GD、卫片执法 ZF 或通用 BPTXT 明文报批坐标文件
- 审查国土空间规划动态维护 GDB 的字段、值域、BSM、拓扑与高程基准合规性
- 查询行政区划代码或构造/解码 20 位 BSM 标识码
- 按 `.lyrx` 渲染符号导出带 SOLID Hatch 填充与真彩色的 DXF

## 兼容性与依赖

| 维度 | 支持状态与依赖说明 |
| --- | --- |
| Windows + ArcGIS Pro 3.x | 主支持平台：支持全部 ArcPy 建库、质检、统计、回推与转换脚本（使用 ArcGIS Pro 内置 `arcgispro-py3` Python） |
| macOS / Linux | 仅支持纯 Python 3.10+ 模块：离线行政区查码（`lookup_admin_code.py`）、BSM 单条编解码（`build_bsm.py`）、三调/用地用海字典自检、界址点重排算法（`reorder_boundary_points.py`）、`.lyrx` 渲染预检（`inspect_renderer.py`）；未在 macOS/Linux 上验证 ArcPy 模块 |
| 可选 Python 包 | Excel 报表生成需 `openpyxl`；按符号导出带填充 DXF（`export_by_symbols.py`）需在克隆 conda 环境中安装 `ezdxf`、`geopandas`、`shapely` |
| 宿主能力要求 | 无需特定宿主专属命令、无需子 Agent、无需 MCP Server；主 Agent 通过命令行直接调用脚本即可 |

## 数据流向与隐私

- **100% 本地离线运行**：所有脚本、字典与模板均在本地执行，**不发起任何外网请求，不向任何第三方服务发送空间数据、属性表或报告**。
- 不包含、不读取、不存储任何个人路径或云端凭据。

## 适用边界与相邻 Skill

- **只读与备份红线**：动态维护库原地修复、字段写入前必须先使用 `arcpy.management.Copy` 备份完整 GDB；几何修复默认 `--mode copy`。
- **BSM 豁免红线**：动态维护库中 `CZKFBJ`、`YJJBNT`、`DLCZJSYD` 沿用基础库旧编码体系，严禁重编其 BSM。
- **不做无依据的几何阈值预设**：几何检查与狭窄部位检查阈值须由用户按项目规程显式传入。
- **报批 TXT 仅产出明文**：不包含也不调用闭源加密程序 `GisqTxtEncrypt.exe`，加密与 DXF 转 DWG（如 ODA File Converter）由用户本地自行完成。
- **离线字典时效**：内置 3601 县级与 39932 乡镇级区划数据约截至 2021–2022（不含港澳台），近年撤并更名区域请对照最新民政区划核实。
- **相邻 Skill 分工**：常规 ArcGIS Pro 专题分析、符号配色、区位图、在线底图与布局导出交给相邻 Skill `arcgispro-zhitu`；本 Skill 聚焦国土规划建库、勘界上报、编码统计与数据质检，不负责 QGIS 操作。
- **许可协议**：本 Skill 采用 **GPL-3.0** 协议发布（详见仓库根目录 `LICENSE`）；算法思路与部分字典源自开源项目 CCTool（LGPL-3.0），对应声明保留在 `assets/` 子目录。

## 测试与排查

### 纯 Python 回归自检（无需 ArcPy）

```text
py -3 -m unittest discover -s <skill-dir>/tests -v
py -3 <skill-dir>/scripts/admin_code/lookup_admin_code.py --mode reverse --code 420921
py -3 <skill-dir>/scripts/jiezhidian/reorder_boundary_points.py
py -3 <skill-dir>/scripts/sandiao/build_dlbm_dict.py
py -3 <skill-dir>/scripts/ydyh/build_ydyh_dict.py
py -3 <skill-dir>/scripts/village_build/village_schema.py
py -3 <skill-dir>/scripts/occupancy/occupancy_unit_factors.py
```

### ArcPy 回归自检（Windows + ArcGIS Pro Python）

```text
"<arcgispro-py3>\python.exe" <skill-dir>/scripts/huitui/test_classify.py
```

### 常见排查

| 现象 | 原因与处理 |
| --- | --- |
| `ModuleNotFoundError: No module named 'arcpy'` | 使用系统 Python 运行了 ArcPy 脚本；改用 ArcGIS Pro 内置 `arcgispro-py3\python.exe` |
| `缺少 ezdxf / geopandas / shapely` | 默认 `arcgispro-py3` 环境为只读；先在 ArcGIS Pro 包管理器克隆 conda 环境后再安装上述包 |
| `check_narrow_part.py` 提示缺少 `--min-width` | 按“不做行业阈值预设”原则该参数必填，请按项目规程显式传入米数（如 `--min-width 1`） |
| 地理坐标系下面积或距离异常 | 距离/面积类几何质检须先投影；三线/界址点/村规面积统计自动走椭球面积，勿用地理坐标系的平面面积 |
| 动态维护库备份后变空壳 | 切勿用普通文件复制命令拷贝正在打开的 GDB，统一使用 `arcpy.management.Copy` 备份 |
