# 行政区代码查询与 BSM 标识码构造

上级入口：[SKILL.md](../SKILL.md)

离线提供 GB/T 2260 行政区代码查询、名称互转、省市县乡镇级联、图层批量回填（`XJBM`/`XJMC`/`XZBM`/`XZMC`），以及 20 位 BSM 标识码构造与解码。内置字典位于 `assets/admin_code/`（3601 县级、39932 乡镇级，数据约截至 2021–2022，不含港澳台）。

深层参考按需读取：
- 6/9/12/20 位代码结构及直辖市、兵团、省直辖县级市特例：[行政区与 BSM 编码规范](admin_code/code-format-spec.md)
- 字典覆盖度与缺漏说明：`assets/admin_code/coverage-note.md`

## 脚本与调用

| 任务 | 脚本与参数 | 运行环境 |
| --- | --- | --- |
| 代码查名称 | `scripts/admin_code/lookup_admin_code.py --mode reverse --code 420921` | 纯 Python 3.10+ |
| 名称查代码（支持模糊） | `scripts/admin_code/lookup_admin_code.py --mode forward --name 孝昌县` | 纯 Python 3.10+ |
| 级联列下级区划 | `scripts/admin_code/lookup_admin_code.py --mode cascade --province 湖北` 或 `--county 420921` | 纯 Python 3.10+ |
| 批量回填图层行政区字段 | `scripts/admin_code/lookup_admin_code.py --mode fields --input <图层> --code-field XZQDM` | ArcPy Python |
| 单条 BSM 构造或解码 | `scripts/admin_code/build_bsm.py --mode single --village <12位村庄码> --oid 1` 或 `--mode decode --bsm <20位码>` | 纯 Python 3.10+ |
| 图层按村庄分组批量写 BSM | `scripts/admin_code/build_bsm.py --mode batch --input <图层> --village-field VILLAGE --bsm-field BSM` | ArcPy Python |

## 边界提示

- 查不到港澳台代码（710000/810000/820000）或近年新设撤并乡镇属离线字典时效限制，须提示用户核对最新民政区划。
- 直辖市（11/12/31/50）与省直辖县级市（3–4 位为 90）无地级市层级，脚本会自动标记。
