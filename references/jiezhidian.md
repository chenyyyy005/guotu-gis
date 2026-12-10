# 界址点界址线标准化与成果表

上级入口：[SKILL.md](../SKILL.md)

把宗地或图斑面要素折点按“西北角起算 + 外环顺时针 / 内环逆时针”标准化重排，并生成勘测定界、不动产登记或用地报批用的界址点成果表 Excel。

深层参考按需读取：
- 西北角定义与鞋带公式判向算法：[折点重排算法](jiezhidian/point-reorder-algorithm.md)
- 简洁版与多页版成果表列结构：[成果表格式规范](jiezhidian/output-tables.md)

## 关键算法与防错要点

- **西北角精确定义**：不是 `X+Y` 最大点，而是面要素外接矩形左上角 `(XMin, YMax)` 欧氏距离最近的真实折点。
- **环向与闭合**：用鞋带公式算有符号面积（`<0` 顺时针，`>0` 逆时针），强制外环顺时针、内环（孔洞）逆时针，每环末尾追加首点闭合。
- **多部件面按部件独立重排**：每个部件都有独立外环，必须使用 `reorder_polygon_parts()`，禁止把多部件全部环塞进单部件 `reorder_polygon_rings()` 导致后续部件外环被误反转。
- **坐标顺序与面积类型**：投影坐标（如 CGCS2000 3 度带）常用 `--coord-order yx`（纵在前）；地理坐标（4490）用 `xy`，且面积强制椭球（`!shape.geodesicarea!`）、边长自动采用测地线距离（米）。面积单位换算均为除数（亩 `/666.66667`）。
- **点号与序号语义**：点号列跨环全局连续（环末闭合行写回该环首点号），`--j-prefix` 统一控制简洁版与多页版 J 前缀；`--sequence` 仅控制多页版的序号列（按点号排序或按部件号排序）。

## 脚本与调用

| 脚本 | 运行环境 | 关键参数与产出 |
| --- | --- | --- |
| `scripts/jiezhidian/reorder_boundary_points.py` | 纯 Python 3.10+ 或 ArcPy Python | 纯算法模块；直接运行执行内置回归自检（含多部件面用例） |
| `scripts/jiezhidian/export_boundary_points.py` | ArcPy Python + openpyxl | `--polygons <面> --label-field ZDH --out <输出目录> --unit 公顷 --area-type 椭球面积 --coord-order yx --xy-digit 3 --dist-digit 2 [--area-digit 3] [--rows-per-page 36] --j-prefix [--style simple|multi] [--sequence 按点号排序|按部件号排序] [--points <点图层>]` |

点面结合模式传入 `--points` 时，按 3 位小数坐标匹配点图层并读取 `JZXZL`（`J` 界址点 / `Z` 宗地内点）写入备注列；确保点面坐标精度一致。
