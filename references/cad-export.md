# 按渲染符号导出带填充 CAD（DXF/DWG）

上级入口：[SKILL.md](../SKILL.md)

将 ArcGIS Pro 图层按其渲染器分类（唯一值/分级/简单渲染）导出为带 `SOLID` Hatch 填充和真彩色（TrueColor RGB）的 DXF 文件，解决标准 `ExportCAD` 只能按字段分层而丢失颜色与填充的问题。

深层参考按需读取：
- CIM 渲染器颜色提取原理：[渲染器颜色提取](cad_export/renderer-color-extraction.md)
- Hatch 外环/孔洞填充与 DXF 转 DWG 指南：[ezdxf Hatch 指南](cad_export/ezdxf-hatch-guide.md)
- CAD 图层名非法字符清洗规则：[CAD 图层命名规范](cad_export/acad-layer-naming.md)

## 两条技术路线

| 路线 | 适用场景 | 核心脚本与依赖 |
| --- | --- | --- |
| **主路径（ezdxf）** | 审图、汇报交付，要求所见即所得保留分类颜色与填充 | `scripts/cad_export/inspect_renderer.py`（纯标准库预检）→ `scripts/cad_export/export_by_symbols.py`（需克隆 conda 环境安装 `ezdxf`、`geopandas`、`shapely`） |
| **备选路径（ExportCAD）** | 仅需按 `Layer` 字段分层、不要填充的数据交换，直接出 DWG | `scripts/cad_export/export_by_field.py`（ArcPy Python，无额外第三方依赖） |

## 执行要点与避坑

1. **导出 `.lyrx`**：在 ArcGIS Pro 中用 `arcpy.management.SaveToLayerFile(lyr, out_lyrx)` 导出图层文件（`Layer` 对象没有 `saveAsLayerFile` 方法）。
2. **先预检再导出**：运行 `inspect_renderer.py --lyrx <图层.lyrx> --out <报告.json>` 核对分类数和 RGB 真彩色，再运行 `export_by_symbols.py --input <GDB:图层名或shp> --lyrx <图层.lyrx> --output <输出.dxf> --target-crs EPSG:<投影WKID>`。
3. **投影不平移**：经纬度数据（EPSG:4326）导出前必须通过 `--target-crs` 投影到工程坐标系（如 CGCS2000 3 度带），绝不平移坐标破坏绝对位置。
4. **DXF 转 DWG**：ezdxf 输出开放格式 DXF；需 DWG 时使用免费工具 ODA File Converter 批量转换目录或用 CAD 软件另存。
5. **只读默认环境提示**：ArcGIS Pro 默认 `arcgispro-py3` 环境为只读，装 `ezdxf`/`geopandas` 前需先在包管理器克隆 conda 环境并设为默认。
