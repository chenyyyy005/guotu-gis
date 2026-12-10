<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="guotu-gis — 100% 离线国土空间规划、勘测定界与数据质检工具箱">
</p>

**100% 本地离线**的国土空间规划、勘测定界与矢量数据质检 Agent Skill：将三调与用地用海统计、地类回推、界址点成果表、7 套部委明文报批 TXT、三区三线占用、村庄规划建库、动态维护 GDB 质检与按符号导 DXF 收敛为可复现脚本，避免漏扣耕地田坎、误编 BSM 豁免层、错配报批坐标顺序或遗漏拓扑缺陷。

## 快速安装

1. **让 Agent 安装（推荐）**：向你的 Agent 发送：
   > 请帮我安装这个 Skill：`https://github.com/chenyyyy005/guotu-gis`
2. **命令行安装**：
   ```text
   npx skills add chenyyyy005/guotu-gis
   ```
   （`npx` 为可选安装方式，需要 Node.js；Node.js 并非本 Skill 运行依赖。）
3. **手动安装**：将仓库目录（命名为 `guotu-gis`）复制到 Agent 全局或项目 Skill 目录即可。

> **布局模板说明**：公开仓库不含带特定地区或个人路径的 `.aprx`/`.pagx` 文件；村庄规划脚本在缺辅助 `muban.aprx` 时自动告警并降级按默认符号加载，现状图排版可导入本地自备 `.pagx`（详见 `references/village-map-layout.md`）。

## 离线架构与交付流程

<p align="center">
  <img src="./assets/readme/workflow.gif" width="100%" alt="guotu-gis 离线三通道架构：原库备份副本输入、编码统计与勘界报批及建库质检三通道、离线规范交付">
</p>

<sub>静态可编辑源文件：<a href="./assets/readme/workflow.svg"><code>assets/readme/workflow.svg</code></a></sub>

## 交付成果与触发示例

| 业务模块 | 最终交付物（写入用户指定目录） | 自然语言触发示例 |
| --- | --- | --- |
| 编码与统计 | 分级字段副本、三调/用地用海/三线 Excel、村规三份面积 CSV | 「给三调 DLTB 加分级字段并扣田坎汇总成公顷表」「把用地用海旧码转 2023 新版」 |
| 勘界与上报 | 西北角顺逆时针重排界址点表、7 套明文报批 TXT、地类回推明细 | 「按方案 A 做建设用地地类回推」「导出供地 GD、卫片执法 ZF 或通用 BPTXT」 |
| 建库与质检 | 村规空间库与表格库空库、动态维护 GDB 质检报告、`--mode copy` 修复副本 | 「审查动态维护 GDB 的字段、值域、BSM、拓扑与高程基准合规性」 |
| 区划与 CAD | 离线行政区查码/回填、20 位 BSM、保留真彩色与 SOLID Hatch 的 DXF | 「查询行政区划代码或构造 20 位 BSM」「按 `.lyrx` 符号导出带填充的 DXF」 |

## 配置、密钥与数据隐私

- **零配置、零 API Key**：内置 3,601 县级与 39,932 乡镇级离线行政区字典（约截至 2021–2022，不含港澳台）及地类映射表，开箱即用；项目阈值、回推 JSON、带号与小数位均通过命令行参数传入。
- **100% 本地离线，零外网请求**：所有脚本与字典均在本地执行，不向任何第三方服务发送空间数据、属性表或质检报告。

## 兼容平台与依赖

| 维度 | 支持状态与依赖说明 |
| --- | --- |
| Windows + ArcGIS Pro 3.x | **主支持平台**：支持全部 ArcPy 建库、质检、统计、回推与转换脚本（ArcGIS Pro 内置 `arcgispro-py3`） |
| macOS / Linux | 仅支持纯 Python 3.10+ 模块：离线查码、BSM 编解码、三调/用地用海字典自检、界址点重排算法、`.lyrx` 渲染预检（ArcPy 模块未在非 Windows 验证） |
| 可选 Python 包 | Excel 报表需 `openpyxl`；按符号导 DXF（`export_by_symbols.py`）需在克隆 conda 环境安装 `ezdxf`、`geopandas`、`shapely` |
| 宿主能力 | 宿主中立，无需特定宿主命令、子 Agent 或 MCP Server |

## 硬红线与适用边界

- **只读与备份**：动态维护库原地修复或写字段前必须用 `arcpy.management.Copy` 备份完整 GDB；几何修复默认 `--mode copy`。
- **BSM 豁免锁**：动态维护库中 `CZKFBJ`、`YJJBNT`、`YJJBNTBHHX`、`DLCZJSYD` 严禁重编 BSM。
- **不做无依据阈值预设**：几何与狭窄部位检查阈值须由用户按项目规程显式传入（如 `--min-width`）。
- **明文与相邻 Skill**：报批 TXT 仅产出明文（不含闭源加密程序 `GisqTxtEncrypt.exe`）；常规 ArcGIS Pro 专题制图排版由相邻 Skill [`arcgispro-zhitu`](https://github.com/chenyyyy005/arcgispro-zhitu) 负责，不用于 QGIS。

## 测试与排查

```text
# 纯 Python 回归自检（无需 ArcPy，32 条纯标准库属性测试）
py -3 -m unittest discover -s tests -v
py -3 scripts/admin_code/lookup_admin_code.py --mode reverse --code 420921
py -3 scripts/jiezhidian/reorder_boundary_points.py

# Windows + ArcGIS Pro ArcPy 回归
"<arcgispro-py3>\python.exe" scripts/huitui/test_classify.py
```

<details>
<summary>常见问题排查（点击展开）</summary>

| 现象 | 原因与处理 |
| --- | --- |
| `No module named 'arcpy'` | 使用系统 Python 运行了 ArcPy 脚本；改用 `arcgispro-py3\python.exe` |
| 缺少 `ezdxf` / `geopandas` | 默认 `arcgispro-py3` 只读；在 ArcGIS Pro 包管理器克隆 conda 环境后安装 |
| `check_narrow_part.py` 缺 `--min-width` | 按不做行业阈值预设原则必填，请按项目规程显式传入米数（如 `--min-width 1`） |
| 地理坐标系面积或距离异常 | `EPSG:4490` 下统计与拓扑已自动改走椭球大地面积/长度，距离类修复建议先投影 |
| 动态维护库备份后变空壳 | 勿用普通文件复制拷贝打开中的 GDB，统一用 `arcpy.management.Copy` |

</details>

## 许可协议

- 本 Skill 采用 **GNU GPL-3.0** 协议发布（详见 [LICENSE](./LICENSE)）。
- 算法思路与行政区字典源自开源项目 CCTool（LGPL-3.0），对应来源声明保留在 [assets/admin_code/lgpl-notice.txt](./assets/admin_code/lgpl-notice.txt) 与 [assets/cad_export/lgpl-notice.txt](./assets/cad_export/lgpl-notice.txt)。

---

如果这个离线工具箱在国土规划或勘界项目里用着顺手，欢迎点个 Star 收藏；碰到地方规程差异或脚本报错，直接提 Issue 就行。
