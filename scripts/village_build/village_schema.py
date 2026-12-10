# -*- coding: utf-8 -*-
"""
村庄规划建库 GDB 字段 schema 权威定义模块。

数据来源：CCTool(开源 LGPL-3.0) Data/Village/村规空库.rar 解压后的
村庄规划数据库.gdb / 规划表格.gdb，用 arcpy.ListFields 读取后原样固化。
这是字段名/类型/长度/别名的最准来源（比从代码人工提取可靠）。

本模块是纯数据字典（无 arcpy 依赖），被 create_village_gdb.py /
check_village_gdb.py / build_indicator_tables.py import 复用。
"""

# ====================================================================
# 一、GDB 与数据集组织
# ====================================================================

# 村庄规划成果库由两个 GDB 组成
SPATIAL_GDB_NAME = "村庄规划数据库.gdb"   # 空间图层库（含 3 个要素数据集）
TABLE_GDB_NAME = "规划表格.gdb"          # 指标表格库（顶层独立表）

# 三个要素数据集（空间库内）
DATASETS = {
    "JJYZQ": "基期与现状要素集",  # 村级调查区/界线
    "JQXZ":  "基期现状要素集",    # 基期地类图斑/现状公服设施点
    "MBNGH": "目标年规划要素集",  # 规划地类图斑/公服/管控边界/文保
}

# ====================================================================
# 二、各图层字段定义
# 每个 layer：key=图层/表名, value=dict(geometry/dataset/gdb/fields/ysdm/notes)
# fields: 每项 {name, type, length, alias, system}
#   system=True 的是 OBJECTID/SHAPE/SHAPE_Length/SHAPE_Area，CreateFeatureClass 时
#   自动生成，无需手动 AddField；system=False 的需按 schema 创建。
# ====================================================================

LAYERS = {}

LAYERS["CJDCQ"] = {
    "gdb": "spatial",
    "dataset": "JJYZQ",
    "geometry": "Polygon",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "ZLDWDM", "type": "TEXT", "length": 19, "alias": "坐落单位代码", "system": False},
        {"name": "ZLDWMC", "type": "TEXT", "length": 60, "alias": "坐落单位名称", "system": False},
        {"name": "JSMJ", "type": "DOUBLE", "length": 8, "alias": "计算面积", "system": False},
        {"name": "CZLX", "type": "TEXT", "length": 20, "alias": "村庄类型", "system": False},
        {"name": "MSSM", "type": "TEXT", "length": 255, "alias": "描述说明", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "SHAPE_Length", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Length", "system": True},
        {"name": "SHAPE_Area", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Area", "system": True},
    ],
}

LAYERS["CJDCQJX"] = {
    "gdb": "spatial",
    "dataset": "JJYZQ",
    "geometry": "Polyline",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "JXLX", "type": "TEXT", "length": 6, "alias": "界线类型", "system": False},
        {"name": "JXXZ", "type": "TEXT", "length": 6, "alias": "界线性质", "system": False},
        {"name": "JXSM", "type": "TEXT", "length": 100, "alias": "界线说明", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "SHAPE_Length", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Length", "system": True},
    ],
}

LAYERS["GHDLTB"] = {
    "gdb": "spatial",
    "dataset": "MBNGH",
    "geometry": "Polygon",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "TBBH", "type": "TEXT", "length": 8, "alias": "图斑编号", "system": False},
        {"name": "GHDLBM", "type": "TEXT", "length": 6, "alias": "规划地类编码", "system": False},
        {"name": "GHDLMC", "type": "TEXT", "length": 60, "alias": "规划地类名称", "system": False},
        {"name": "GHDLMJ", "type": "DOUBLE", "length": 8, "alias": "规划地类面积", "system": False},
        {"name": "SSBJLX", "type": "TEXT", "length": 5, "alias": "所属边界类型", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "SHAPE_Length", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Length", "system": True},
        {"name": "SHAPE_Area", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Area", "system": True},
    ],
}

LAYERS["GHGGJCSSD"] = {
    "gdb": "spatial",
    "dataset": "MBNGH",
    "geometry": "Point",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "GHSSLXDM", "type": "TEXT", "length": 4, "alias": "公共服务设施和基础设施类型代码", "system": False},
        {"name": "GHSSLXMC", "type": "TEXT", "length": 60, "alias": "公共服务设施和基础设施类型名称", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
    ],
}

LAYERS["GKBJ"] = {
    "gdb": "spatial",
    "dataset": "MBNGH",
    "geometry": "Polygon",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "GKBJLXMC", "type": "TEXT", "length": 60, "alias": "管控边界类型名称", "system": False},
        {"name": "GKBJLXDM", "type": "TEXT", "length": 4, "alias": "管控边界类型代码", "system": False},
        {"name": "MJ", "type": "DOUBLE", "length": 8, "alias": "面积", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "SHAPE_Length", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Length", "system": True},
        {"name": "SHAPE_Area", "type": "DOUBLE", "length": 8, "alias": "SHAPE_Area", "system": True},
    ],
}

LAYERS["LSWHBHQ"] = {
    "gdb": "spatial",
    "dataset": "MBNGH",
    "geometry": "Polygon",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "Shape", "type": "GEOMETRY", "length": 0, "alias": "Shape", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "LSWHLX", "type": "TEXT", "length": 60, "alias": "历史文化保护区类型", "system": False},
        {"name": "LSWHLXDM", "type": "TEXT", "length": 2, "alias": "管控边界类型代码", "system": False},
        {"name": "JBDM", "type": "TEXT", "length": 2, "alias": "级别代码", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "Shape_Length", "type": "DOUBLE", "length": 8, "alias": "Shape_Length", "system": True},
        {"name": "Shape_Area", "type": "DOUBLE", "length": 8, "alias": "Shape_Area", "system": True},
    ],
}

LAYERS["GGJCSSD"] = {
    "gdb": "spatial",
    "dataset": "JQXZ",
    "geometry": "Point",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "SHAPE", "type": "GEOMETRY", "length": 0, "alias": "SHAPE", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "SSLXMC", "type": "TEXT", "length": 60, "alias": "公共服务设施和基础设施类型名称", "system": False},
        {"name": "SSLXDM", "type": "TEXT", "length": 4, "alias": "公共服务设施和基础设施类型代码", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
    ],
}

LAYERS["JQDLTB"] = {
    "gdb": "spatial",
    "dataset": "JQXZ",
    "geometry": "Polygon",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "Shape", "type": "GEOMETRY", "length": 0, "alias": "Shape", "system": True},
        {"name": "BSM", "type": "TEXT", "length": 20, "alias": "标识码", "system": False},
        {"name": "YSDM", "type": "TEXT", "length": 10, "alias": "要素代码", "system": False},
        {"name": "TBBH", "type": "TEXT", "length": 8, "alias": "图斑编号", "system": False},
        {"name": "JQDLBM", "type": "TEXT", "length": 6, "alias": "基期地类编码", "system": False},
        {"name": "JQDLMC", "type": "TEXT", "length": 60, "alias": "基期地类名称", "system": False},
        {"name": "QSXZ", "type": "TEXT", "length": 2, "alias": "权属性质", "system": False},
        {"name": "QSDWDM", "type": "TEXT", "length": 19, "alias": "权属单位代码", "system": False},
        {"name": "QSDWMC", "type": "TEXT", "length": 60, "alias": "权属单位名称", "system": False},
        {"name": "ZLDWDM", "type": "TEXT", "length": 19, "alias": "坐落单位代码", "system": False},
        {"name": "ZLDWMC", "type": "TEXT", "length": 60, "alias": "坐落单位名称", "system": False},
        {"name": "TBMJ", "type": "DOUBLE", "length": 8, "alias": "图斑面积", "system": False},
        {"name": "KCDLBM", "type": "TEXT", "length": 5, "alias": "扣除地类编码", "system": False},
        {"name": "KCXS", "type": "FLOAT", "length": 4, "alias": "扣除地类系数", "system": False},
        {"name": "KCMJ", "type": "DOUBLE", "length": 8, "alias": "扣除地类面积", "system": False},
        {"name": "TBDLMJ", "type": "DOUBLE", "length": 8, "alias": "图斑地类面积", "system": False},
        {"name": "GDLX", "type": "TEXT", "length": 2, "alias": "耕地类型", "system": False},
        {"name": "GDPDJB", "type": "TEXT", "length": 2, "alias": "耕地坡度级别", "system": False},
        {"name": "SJNF", "type": "SHORT", "length": 2, "alias": "数据年份", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
        {"name": "Shape_Length", "type": "DOUBLE", "length": 8, "alias": "Shape_Length", "system": True},
        {"name": "Shape_Area", "type": "DOUBLE", "length": 8, "alias": "Shape_Area", "system": True},
    ],
}

LAYERS["JQJSXMJHB"] = {
    "gdb": "table",
    "dataset": "(顶层表)",
    "geometry": "",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "XZQDM", "type": "TEXT", "length": 12, "alias": "行政区代码", "system": False},
        {"name": "XZQMC", "type": "TEXT", "length": 100, "alias": "行政区名称", "system": False},
        {"name": "XMLX", "type": "TEXT", "length": 20, "alias": "项目类型", "system": False},
        {"name": "XMMC", "type": "TEXT", "length": 100, "alias": "项目名称", "system": False},
        {"name": "YDMJ", "type": "FLOAT", "length": 4, "alias": "用地面积", "system": False},
        {"name": "GDCS", "type": "SHORT", "length": 2, "alias": "高度层数", "system": False},
        {"name": "FMGK", "type": "TEXT", "length": 100, "alias": "风貌管控", "system": False},
        {"name": "JSNX", "type": "TEXT", "length": 20, "alias": "建设年限", "system": False},
        {"name": "TZE", "type": "DOUBLE", "length": 8, "alias": "投资额", "system": False},
        {"name": "JYZJLY", "type": "TEXT", "length": 100, "alias": "建议资金来源", "system": False},
        {"name": "BZ", "type": "TEXT", "length": 255, "alias": "备注", "system": False},
    ],
}

LAYERS["GHZBB"] = {
    "gdb": "table",
    "dataset": "(顶层表)",
    "geometry": "",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "XZQDM", "type": "TEXT", "length": 12, "alias": "行政区代码", "system": False},
        {"name": "XZQMC", "type": "TEXT", "length": 100, "alias": "行政区名称", "system": False},
        {"name": "ZBMC", "type": "TEXT", "length": 100, "alias": "指标名称", "system": False},
        {"name": "ZBSX", "type": "TEXT", "length": 10, "alias": "指标属性", "system": False},
        {"name": "ZBDW", "type": "TEXT", "length": 10, "alias": "指标单位", "system": False},
        {"name": "XZJQN", "type": "DOUBLE", "length": 8, "alias": "现状基期年指标", "system": False},
        {"name": "GHMBN", "type": "DOUBLE", "length": 8, "alias": "规划目标年指标", "system": False},
    ],
}

LAYERS["KJGNJGTZB"] = {
    "gdb": "table",
    "dataset": "(顶层表)",
    "geometry": "",
    "fields": [
        {"name": "OBJECTID", "type": "OID", "length": 4, "alias": "OBJECTID", "system": True},
        {"name": "XZQDM", "type": "TEXT", "length": 12, "alias": "行政区代码", "system": False},
        {"name": "XZQMC", "type": "TEXT", "length": 100, "alias": "行政区名称", "system": False},
        {"name": "YDLXBM", "type": "TEXT", "length": 20, "alias": "用地类型编码", "system": False},
        {"name": "YDLXMC", "type": "TEXT", "length": 60, "alias": "用地类型名称", "system": False},
        {"name": "JQXZNMJ", "type": "DOUBLE", "length": 8, "alias": "基期现状年面积", "system": False},
        {"name": "JQXZNBZ", "type": "FLOAT", "length": 4, "alias": "基期现状年比重", "system": False},
        {"name": "GHMBNMJ", "type": "DOUBLE", "length": 8, "alias": "规划目标年面积", "system": False},
        {"name": "GHMBNBZ", "type": "FLOAT", "length": 4, "alias": "规划目标年比重", "system": False},
        {"name": "GHQNMJZJ", "type": "DOUBLE", "length": 8, "alias": "规划期内面积增减", "system": False},
    ],
}

# ====================================================================
# 三、各图层 YSDM（要素代码）常量 —— 每个图层的 YSDM 字段固定取此值
# ====================================================================
YSDM = {
    "CJDCQ":     "1000600400",  # 村级调查区
    "CJDCQJX":   "1000600500",  # 村级调查区界线
    "JQDLTB":    "2003010100",  # 基期地类图斑
    "GGJCSSD":   "2003010800",  # 现状公共服务设施点
    "GHDLTB":    "2003020210",  # 规划地类图斑
    "GHGGJCSSD": "2003020810",  # 规划公共服务设施点
    "GKBJ":      "2003020710",  # 管控边界
    "LSWHBHQ":   "2003020910",  # 历史文化保护区
}

# ====================================================================
# 四、管控边界类型名称 <-> 代码 映射（来自 CCTool Data/Excel/管控边界表.xlsx）
# ====================================================================
GKBJ_TYPE_TO_CODE = {
    "一般生态空间":     "0101",
    "生态保护红线":     "0102",
    "一般农业空间":     "0201",
    "永久基本农田":     "0202",
    "村庄集中建设区":   "0301",
    "村庄弹性发展区":   "0302",
    "城镇空间":         "0400",
    "其他":             "0900",
}
GKBJ_CODE_TO_TYPE = {v: k for k, v in GKBJ_TYPE_TO_CODE.items()}

# ====================================================================
# 五、标准字段赋值规则（来自 CCTool VG.cs 各 Create* 方法）
# ====================================================================
# BSM 标识码：村庄行政区代码(12位) + OBJECTID 左补零到 8 位 = 20 位定长
# YSDM 要素代码：每图层固定值，见上方 YSDM 字典
# TBBH 图斑编号：= OBJECTID 字符串（GHDLTB/JQDLTB 用）
# GHDLMJ 规划地类面积：= round(SHAPE_Area, 2)（平方米，GHDLTB 用）
# MJ 面积：= round(SHAPE_Area, 2)（平方米，GKBJ 用）
# JSMJ 计算面积：= round(SHAPE_Area, 2)（平方米，CJDCQ 用）
# JQXZNMJ/GHMBNMJ：= round(面积/10000, 6)（公顷，指标表用）
# JQXZNBZ/GHMBNBZ：= round(面积/总面积 * 1000000, 2)（千分比，结构调整表用）
# GHQNMJZJ 规划期内面积增减：= 规划目标 - 基期现状（公顷）

def build_bsm(village_code, object_id):
    """生成 20 位 BSM 标识码：村庄行政区代码(12) + OBJECTID 补零到 8 位。"""
    vid = str(village_code)[:12]
    oid = str(object_id)
    return vid + oid.zfill(8)[-8:]

# ====================================================================
# 六、便捷查询函数
# ====================================================================

def get_user_fields(layer_name):
    """返回某图层的非系统字段（需 AddField 创建的），按 schema 顺序。"""
    info = LAYERS[layer_name]
    return [f for f in info["fields"] if not f["system"]]

def get_field_names(layer_name, include_system=True):
    """返回某图层全部字段名列表。"""
    info = LAYERS[layer_name]
    if include_system:
        return [f["name"] for f in info["fields"]]
    return [f["name"] for f in info["fields"] if not f["system"]]

def all_layer_names():
    """返回全部图层/表名。"""
    return list(LAYERS.keys())

def spatial_layers():
    """空间图层（gdb=spatial，即要素类）。"""
    return [k for k, v in LAYERS.items() if v["gdb"] == "spatial" and v["geometry"]]

def table_layers():
    """表格（gdb=table，即无几何的独立表）。"""
    return [k for k, v in LAYERS.items() if v["gdb"] == "table"]

# ====================================================================
# 七、自检（python village_schema.py 直接运行）
# ====================================================================
if __name__ == "__main__":
    print("=" * 60)
    print("[village schema 自检]")
    print("=" * 60)
    print("全部图层/表数:", len(LAYERS))
    print("  空间图层:", len(spatial_layers()), spatial_layers())
    print("  表格:", len(table_layers()), table_layers())
    print("  数据集:", list(DATASETS.keys()))
    print()
    # 完整性自检：每个空间图层必须有 BSM/YSDM
    print("[1] 标准字段完整性（BSM/YSDM 必须存在于每个空间图层）")
    ok = True
    for ln in spatial_layers():
        names = get_field_names(ln)
        has_bsm = "BSM" in names or "BSM".lower() in [n.lower() for n in names]
        has_ysdm = "YSDM" in names or "YSDM".lower() in [n.lower() for n in names]
        mark = "[OK]" if (has_bsm and has_ysdm) else "[FAIL]"
        if not (has_bsm and has_ysdm):
            ok = False
        print("  %s %-12s BSM=%s YSDM=%s" % (mark, ln, has_bsm, has_ysdm))
    print()
    # 抽样核对：关键字段类型
    print("[2] 关键字段类型抽样核对")
    samples = [
        ("GHDLTB", "GHDLMJ", "DOUBLE"),
        ("GHDLTB", "GHDLBM", "TEXT"),
        ("GHDLTB", "TBBH", "TEXT"),
        ("GKBJ", "MJ", "DOUBLE"),
        ("CJDCQ", "JSMJ", "DOUBLE"),
        ("JQDLTB", "TBMJ", "DOUBLE"),
        ("GHZBB", "XZJQN", "DOUBLE"),
        ("KJGNJGTZB", "JQXZNMJ", "DOUBLE"),
    ]
    for ln, fn, expect in samples:
        fld = None
        for f in LAYERS[ln]["fields"]:
            if f["name"] == fn:
                fld = f
                break
        actual = fld["type"] if fld else "<missing>"
        mark = "[OK]" if actual == expect else "[FAIL]"
        if actual != expect:
            ok = False
        print("  %s %s.%s type=%s (expect %s)" % (mark, ln, fn, actual, expect))
    print()
    # BSM 生成抽样
    print("[3] BSM 生成抽样")
    bsm_cases = [
        ("350524101200", 1, "35052410120000000001"),
        ("350524101200", 12345, "35052410120000012345"),
    ]
    for vid, oid, expect in bsm_cases:
        actual = build_bsm(vid, oid)
        mark = "[OK]" if actual == expect else "[FAIL]"
        if actual != expect:
            ok = False
        print("  %s build_bsm(%s,%d)=%s (expect %s)" % (mark, vid, oid, actual, expect))
    print()
    # YSDM 完整性
    print("[4] YSDM 要素代码完整性（每个空间图层都要有对应常量）")
    for ln in spatial_layers():
        has = ln in YSDM
        mark = "[OK]" if has else "[CHECK]"
        if not has:
            ok = False
        print("  %s %-12s YSDM=%s" % (mark, ln, YSDM.get(ln, "<missing>")))
    print()
    # 逐图层字段数概览
    print("[5] 各图层字段数概览")
    for ln in all_layer_names():
        info = LAYERS[ln]
        total = len(info["fields"])
        user = len([f for f in info["fields"] if not f["system"]])
        print("  %-14s gdb=%-7s geom=%-9s fields=%d(user=%d)" %
              (ln, info["gdb"], info["geometry"] or "(表)", total, user))
    print()
    print("=" * 60)
    print("[RESULT]", "[OK] all checks passed" if ok else "[FAIL] has errors, see above")
    print("=" * 60)
