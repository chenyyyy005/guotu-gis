---
name: guotu-gis
description: "国土空间规划、勘测定界与矢量数据专项工具箱：三调与用地用海统计、地类回推、界址点表、报批 TXT 互转、三线占用、村规建库成图、几何与 GDB 质检、行政区码及符号导 CAD。当用户需要国土规划建库、勘界上报、编码转换或数据质检时触发；不用于常规专题制图、QGIS 或网页地图。"
license: GPL-3.0
compatibility: "Windows + ArcGIS Pro 3.x 内置 ArcPy Python（多数脚本需 arcpy，表格统计需 openpyxl，CAD 渲染导出需 ezdxf/geopandas/shapely）；离线行政区查询、字典自检与界址点纯算法支持标准 Python 3.10+。"
metadata:
  version: "1.0.0"
---

# 国土空间规划与勘测定界工具箱

按业务任务直接路由到对应专项说明与脚本，只加载当前环节需要的参考资料和字典，避免在系统上下文常驻十余个独立技能描述。

## 专项路由表

### 地类统计、勘测定界与三线占用

| 业务场景 | 必读模块说明 | 对应脚本 |
| --- | --- | --- |
| 三调 DLTB 分级（一/二/三大类）、扣田坎汇总、一二调转三调 | [三调地类统计](references/sandiao.md) | `scripts/sandiao/` |
| 用地用海 24 类分级、旧转 2023 新版、三调转用地用海、湘源转 GHYD | [用地用海与湘源](references/ydyh.md) | `scripts/ydyh/` |
| 勘测定界地类回推（双方案、历史 DLTB 追溯、2009 兜底） | [勘界地类回推](references/huitui.md) | `scripts/huitui/` |
| 宗地界址点西北角起算顺逆时针重排、界址点成果表 Excel | [界址点与成果表](references/jiezhidian.md) | `scripts/jiezhidian/` |
| 部委上报勘界 TXT（GD/JSYDBP/YZT/ZF/ZJGG/PH/BPTXT）互转 | [报批 TXT 互转](references/baopi-txt.md) | `scripts/baopi/` |
| 三区三线占用面积矩阵、永农扣田坎、图层重叠面积与占比 | [三区三线占用](references/sanxiansanxian.md) | `scripts/occupancy/` |

### 村庄规划、数据质检与格式转换

| 业务场景 | 必读模块说明 | 对应脚本与资产 |
| --- | --- | --- |
| 村庄规划空库创建、10 步入库、GKBJ 碎斑集中区、4 张成果表 | [村庄规划建库](references/village-build.md) | `scripts/village_build/` |
| 村庄规划底图筛选分类、面积 CSV 与土地利用现状图排版 | [村规底图与现状图版](references/village-map-layout.md) | `scripts/village_map/`、`assets/village_map/` |
| 矢量几何检查与修复（自相交/锐角/短段/狭长/空洞/重叠点/拓扑） | [几何检查与修复](references/geometry-check.md) | `scripts/geometry/` |
| 国土空间规划动态维护 GDB 结构、值域、BSM、拓扑与高程质检 | [动态维护 GDB 质检](references/gdb-audit.md) | `scripts/gdb_audit/` |
| 离线行政区代码（GB/T 2260）查询回填与 20 位 BSM 构造解码 | [行政区码与 BSM](references/admin-code.md) | `scripts/admin_code/`、`assets/admin_code/` |
| 按 ArcGIS 渲染器导出带 SOLID Hatch 填充与真彩色的 DXF/CAD | [按符号导出 CAD](references/cad-export.md) | `scripts/cad_export/`、`assets/cad_export/` |

## 共用执行流程

1. **定模块与读文档**：按上表定位唯一主模块，只读取对应的模块参考文档；需要详细字典、字段表或算法时再读其链接的深层文档。
2. **核对前置与口径**：确认输入 GDB/图层、坐标系（距离与面积阈值需投影坐标系；地理坐标系下面积必须使用椭球面积）、地类编码版本、面积单位与规程阈值。政策或业务分叉点（如回推方案 A/B、几何阈值、上报格式）由用户确认后再跑。
3. **写前备份与只读保护**：涉及原库修改、字段写入或几何修复时，优先用 `--mode copy` 或独立工作 GDB 输出；确需原地修复（如动态维护库修复）前必须提醒用户自行用 `arcpy.management.Copy` 备份完整 GDB。
4. **调用确定性脚本**：所有脚本通过本机 ArcGIS Pro 内置 ArcPy Python（纯逻辑或查码脚本可用标准 Python 3.10+）执行，不手写重造已有脚本逻辑。涉及 ArcGIS Pro 工程副本或成图时，遵守显式工程副本路径、禁用 `CURRENT` 与 `activeView` 的边界。
5. **结果核对与交付**：核对未知编码清单、合计闭合、面积单位换算（公顷/亩/平方公里均为除数）与输出文件路径，区分已实测结果与需人工复核项。

## 全局红线

- **动态维护 BSM 豁免图层不可重编**：`CZKFBJ`、`YJJBNT`、`DLCZJSYD` 沿用基础库旧编码体系，严禁重编其 BSM。
- **不做无依据的行业阈值预设**：几何质检阈值一律由用户按项目规程显式传入，未传项跳过并标明。
- **不打包或调用加密闭源程序**：报批 TXT 仅产出明文，部委 `GisqTxtEncrypt.exe` 加密由用户自行完成。
- **离线行政区字典时效声明**：内置 3601 县与 39932 乡镇数据约截至 2021–2022（不含港澳台），近年调整区划需核对。
- **不越界接管常规专题制图**：通用专题图分析排版交给 `arcgispro-zhitu`（目录 `ArcGIS_Pro制图`）。

## 阶段完成后的下一步

当本轮完成数据汇总、建库或质检并交付中间成果，且用户未指定后续步骤时，在回复末尾按实际需要给出最多三条可选下一步：

| 当前完成状态 | 候选下一步 | 说明与代价 |
| --- | --- | --- |
| 统计/质检/建库成果已输出 | 制作专题图或成果图版（推荐） | 衔接 `arcgispro-zhitu` 创建工程副本出图，不改动原统计数据 |
| 检查报告发现几何或字段问题 | 按报告执行副本模式修复 | 生成修复副本并复跑检查，不覆盖原图层 |
| 导出明文报批 TXT 或 DXF | 按需本地加密或转 DWG | 需用户本地调用部委加密工具或 ODA File Converter |
