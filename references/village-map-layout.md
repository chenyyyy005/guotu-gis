# 村庄规划底图整理、面积 CSV 与现状图排版

上级入口：[SKILL.md](../SKILL.md)

覆盖村庄规划制图两阶段：阶段一按村码整理现状/规划底图、生成三份面积统计 CSV 并应用用地用海符号；阶段二将已就绪底图与同一批次面积 CSV 导入模板排成土地利用现状图。已就绪底图不重复重建。

## 一、底图整理与面积 CSV（阶段一）

模板与映射资源（只读）：
- `assets/village_map/DLBM_用地用海映射表.csv`（用于渲染映射）与 `assets/village_map/DLBM_用地用海分类映射表.csv`（用于统计分级）——两表用途不同，切勿混用。
- 样式库 `assets/village_map/ydyh.stylx`（若存在）；公开版不含特定地区的 `muban.aprx` 辅助样式工程，缺少时 `village_planning.py` 会自动告警并降级按默认符号加载。
- 参考脚本位于 `scripts/village_map/`（`dlbm_to_ydyh.py`、`area_stats.py`、`run_area_stats.py`、`merge_area_stats.py`、`village_planning.py`、`symbology_helpers.py`）。`village_planning.py` 支持 `--stylx`（缺失时降级警告并跳过 stylx 渲染）、`--mask-buffer`、`--river-where`、`--road-where` 覆盖默认值；后台独立执行时须核对输入口径，并在显式工程副本与独立工作 GDB 中运行。

关键边界：
1. 原调查库只读；按核实过的村码与行政隶属筛选目标村，不用任意空间交集替代。
2. 显示范围缓冲与统计范围分开；实读 CRS 与单位，核查一对多映射、空值与未分类面积并单独列明。
3. 导出三份同口径 CSV：`面积统计_详情.csv`、`面积统计_一级类汇总.csv`、`面积统计_四大类汇总.csv`；现状/规划对比按代码并集对齐分母。
4. 复杂 `.stylx` 符号套用可衔接 `arcgispro-zhitu` 的完整符号流程；缺少图式或字体时不默认着色冒充完成。

## 二、土地利用现状图版排版（阶段二）

布局模板说明：公开版不包含特定地区的 `.pagx` 文件；排版前请在本地工程副本导入自备土地利用现状图 `.pagx` 模板（或新建布局）。

1. 在工程副本调用 `arcgis_project.importDocument("<本地自备土地利用现状图.pagx>")`，对比导入前后布局清单定位新布局，不删除原布局。
2. 先核实底图 CRS、数据源（从 `connectionProperties` 读取真实 dataset）与专题符号，再 `map_frame.map = target_map` 绑定图框。
3. 主图范围由村界确定、区位范围由所在乡镇确定，投影到图框 CRS 后设置相机并检查留边。
4. 精确修改已有 `TextElement.text` 更新真实地名、数据年份、图名与来源，检查 `isOverflowing`；面积数字严格引用阶段一的 3 份 CSV（总面积取四大类总计，耕/林/园/水域取一级类汇总，水田/旱地/宅基地取详情），缺失不填 0，绝不残留样例署名。
5. 保存并复开工程副本，按 `arcgispro-zhitu` 的低分辨草图自检与按交付用途选择分辨率（屏幕预览/打印/出版）的终稿验收流程导出。
