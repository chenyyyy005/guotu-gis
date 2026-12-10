# 勘测定界报批 TXT 与要素类互转

上级入口：[SKILL.md](../SKILL.md)

支持自然资源部各上报系统的 7 套明文勘测定界 TXT 与 ArcGIS 面要素类双向转换。仅生成明文 TXT，不提供、不打包、不调用闭源加密工具 `GisqTxtEncrypt.exe`。

深层参考按需读取：
- 7 套格式精确字段顺序、分隔符与闭合规则：[报批格式规范](baopi/format-specs.md)
- 部委 `.jmtxt` 加密边界说明：[加密约束说明](baopi/encryption-note.md)

## 格式与坐标顺序速查

| 上报系统 | 格式代号 | 坐标行顺序 | 特征判据 |
| --- | --- | --- | --- |
| 供地 / 建设用地报批 | `gd` / `jsydbp` | **Y 在前, X 在后**（投影米） | 标题行 9 字段（8 逗号），坐标行 4 字段 |
| 自然资源一张图 | `yzt` | **Y 在前, X 在后** | 标题行 5 字段（4 逗号），坐标行 4 字段 |
| 卫片执法 | `zf` | **X 在前, Y 在后**（经纬度度） | 标题行 5 字段，坐标行 4 字段 |
| 增减挂钩 | `zjgg` | **Y 在前, X 在后** | 标题行 9 字段，坐标行 6 字段（含边长） |
| 进出平衡 | `ph` | **X 在前, Y 在后** | 固定英文字段 `areaName`/`areaAtt` |
| 通用勘测定界（默认） | `bptxt` | 文本 YX / JSON 变体 XY | 含 23 项项目信息头 + 8 项属性描述 |

说明：脚本按格式自动设置默认 `--xy-order`，仅当导入几何明显镜像错位时才手动覆盖。文本编码自动探测 GBK/UTF-8，默认输出 UTF-8 无 BOM，系统要求 GBK 时加 `--encoding gbk`。

## 脚本与调用（ArcPy Python）

| 脚本 | 用途 | 关键参数 |
| --- | --- | --- |
| `scripts/baopi/featureclass_to_txt.py` | 面要素类导出为上报明文 TXT（支持 6 套通用格式） | `--gdb <gdb> --layer <图层> --format gd|jsydbp|yzt|zf|zjgg|bptxt --out <输出目录> [--field-name ...] [--zone <带号>] [--area-digit 6] [--encoding gbk]` |
| `scripts/baopi/txt_to_featureclass.py` | 上报 TXT 解析回 ArcGIS 面要素类 | `--txt <文件或目录> --format <代号> --gdb <目标gdb> --layer <新图层> --wkid <坐标系WKID>` |
| `scripts/baopi/ph_txt_convert.py` | 进出平衡 PH 专用双向转换 | `--mode txt2shp|shp2txt --txt <txt> --shp <shp> --field-name <名称> --field-attr <性质> --wkid <4490或投影WKID>` |

导入地理坐标（如 ZF/PH 的 4490）务必传入正确 `--wkid` 以防默认容差合并折点；需补填 6 位项目所在县区代码时调用 [行政区码与 BSM](admin-code.md)。
