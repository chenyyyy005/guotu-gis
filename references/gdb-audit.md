# 国土空间规划动态维护 GDB 质检与修复

上级入口：[SKILL.md](../SKILL.md)

质检符合国土空间总体规划动态维护规程（自然资源部试行版及地方补充说明）的 ESRI File Geodatabase，涵盖字段结构、属性语义值域、BSM 标识码、空间拓扑/图数一致性与高程基准全维度核查及常见问题修复。

深层参考按需读取：
- 动态维护全套字段表与值域字典：[规程字段模板](gdb_audit/spec-templates.md)
- 常见结构/值/拓扑/高程修复模式：[修复模式手册](gdb_audit/fix-patterns.md)

## 强制前置与两条硬红线

1. **确认输入与备份**：开工前确认主库 GDB（必填）、基础库 GDB（必填，用于几何与 BSM 对照）、扩展库 GDB（可选）。任何修复前必须提醒用户自行用 `arcpy.management.Copy` 备份完整 GDB（禁止用普通文件复制命令导致空壳假备份）。
2. **BSM 豁免红线**：`CZKFBJ`（城镇开发边界）、`YJJBNT`（永久基本农田）、`DLCZJSYD`（独立城镇建设用地）沿用基础库旧编码体系。对这三层只查 BSM 空值，**绝不报长度/中段位错误，绝不重新编码其 BSM**；务必使用已内置 `BSM_EXEMPT_BASES` 豁免的脚本。
3. **结构通过不等于值域通过**：结构、值域、BSM、拓扑与高程五个维度须分别核查。

## 脚本与审查顺序（ArcPy Python）

| 顺序与维度 | 脚本与调用参数 | 检查与修复内容 |
| --- | --- | --- |
| 1. 盘点与结构 | `scripts/gdb_audit/audit_full.py --gdb <主库> [--list]` | 字段缺失、类型、长度、字段别名、图层别名合规性、几何类型 |
| 2. 值域与代码匹配 | `scripts/gdb_audit/audit_values.py --gdb <主库> [--gdb2 <扩展库>]` | YSDM 语义、WHSJ/BHSJ 完整性、永农必填项、WHLX/WHLY 合法性、小数位、代码-名称字典匹配（依赖同目录 `dicts.json`，可用 `build_dicts.py` 重建） |
| 3. BSM 对照 | `scripts/gdb_audit/audit_values.py --gdb <主库> [--gdb2 <扩展库>] --base <基础库> --bsm-only` | 18 位格式（豁免三层除外）、唯一性、前 6 位对齐 XZQDM、WHQ/WHH 与基础库对照 |
| 4. 空间拓扑与图数 | `scripts/gdb_audit/audit_topology.py --gdb <主库> [--gdb2 <扩展库>] [--base <基础库>] [--skip-slow] [--fix-mj] [--sliver-area ... --short-line ...]` | CGCS2000 坐标系、CheckGeometry、面重叠（Must Not Overlap，禁用自相交 Intersect）、面缝隙、碎面碎线、三线不重叠、非简单弧段、MJ 椭球面积一致、基础库调入调出几何一致（8 项阈值均支持 CLI 按地方规程覆盖） |
| 5. 高程基准 | `scripts/gdb_audit/enable_z_vcs.py --gdb <主库> --dry-run`（确认后去 `--dry-run`） | 检查并启用 Z+M+1985 国家高程基准（`Yellow_Sea_1985`），自动恢复图层别名（用 `arcpy.AlterAliasName`） |
| 6. 常见修复与辅助 | `scripts/gdb_audit/fix_common.py`、`backup_gdb.py`、`check_trunc.py` | 备份核查、截断检查，以及经用户确认后的 BZ 长度统一、缺别名补全、冗余字段清理、WHSJ 统一与非豁免层 BSM 重编 |
