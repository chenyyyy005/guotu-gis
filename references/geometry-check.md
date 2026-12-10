# 矢量几何质量检查与修复

上级入口：[SKILL.md](../SKILL.md)

覆盖面/线矢量图层上报前的单要素几何错误（自相交/空几何/坏折点）、形态阈值问题（锐角/短段/狭长面/狭窄部位/内空洞/重叠点/弧段/多部件/碎图斑）以及要素间拓扑问题（面重叠/面缝隙/线悬挂/线伪节点）。

深层参考按需读取：
- 阈值含义、形状指数公式与命令行传参：[阈值说明](geometry/check-thresholds.md)
- 问题类型到 GP 工具映射与 ArcPy 范例：[GP 工具映射](geometry/gp-tool-mapping.md)
- 6 条核心拓扑规则与检查 SOP：[拓扑规则指南](geometry/topology-rules.md)

## 关键原则与约束

- **不做行业规程预设**：所有形态阈值必须由用户按项目规程通过命令行参数显式传入（`--hole-area`、`--narrow-width`、`--overlap-digit`、`--acute-angle`、`--short-len`、`--narrow-index`、`--mini-area`、`--densify-deviation`）；未传项自动跳过并在报告中标明。
- **必须投影坐标系**：距离与面积类阈值在地理坐标系（经纬度）下失真，检查前需确认或先投影；线图层自动跳过面专属项。
- **副本模式优先**：修复不可逆，`fix_geometry.py` 默认 `--mode copy` 输出 `<原图层名>_几何修复`，核对问题数下降后再决定是否替换；锐角切分属破坏性编辑，务必用副本模式。
- **拓扑工作流**：涉及面重叠/缝隙、线悬挂/伪节点时，读 [拓扑规则指南](geometry/topology-rules.md)，在临时要素数据集内建拓扑、验证并导出错误。

## 脚本与调用（ArcPy Python）

| 脚本 | 用途 | 关键参数 |
| --- | --- | --- |
| `scripts/geometry/check_geometry_all.py` | 全量几何检查并输出 JSON + 文本 OID 报告 | `--gdb <gdb> --layer <图层> --out <报告路径> [--hole-area ...] [--acute-angle ...] [--short-len ...] [--mini-area ...] [--overlap-digit ...] [--narrow-index ...]` |
| `scripts/geometry/fix_geometry.py` | 按报告定向修复几何问题 | `--gdb <gdb> --layer <图层> --fix selfintersect,hole,overlap-point,arc,acute --mode copy [--hole-area ...] [--overlap-digit ...]` |
| `scripts/geometry/check_narrow_part.py` | 狭窄部位（细颈面）检查，缺 Production Mapping 扩展时自动回退形状指数粗筛 | `--gdb <gdb> --layer <图层> --min-width <米，必填> [--fallback-index 0.3] --out <报告目录>` |
