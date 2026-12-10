# -*- coding: utf-8 -*-
"""
村庄规划成果表生成器（4 张 Excel 表）。

读取村规数据库（GHDLTB 规划地类图斑 + JQDLTB 基期地类图斑 + GKBJ 管控边界），
按用地用海编码分类统计，生成 4 张标准成果表：
  1. 现状指标表.xlsx            (基期年各类用地面积+比重)
  2. 空间功能结构调整表.xlsx    (基期年/目标年各类用地面积+比重+增减)
  3. 规划指标一览表.xlsx        (13 项约束性/预期性指标)
  4. 国土空间管控表.xlsx        (8 类管控边界面积+占比)

单位约定：GDB 中 SHAPE_Area 为平方米，成果表用公顷（/10000），比重用百分比。

用法：
    python build_indicator_tables.py --gdb <村庄规划数据库.gdb> \
        --out-dir <输出目录> [--village-name <村名>]

依赖：arcpy + openpyxl（ArcGIS Pro 内置 ArcPy Python）
算法来源：CCTool(开源 LGPL-3.0) VG.cs 的 CreateExcelXZTZB/KJGNJGTZB/GHZBB/GKFQ 方法，
         重新实现为 Python。表格布局参照 Data/Excel/【模板】*.xlsx。
许可：本脚本 GPL-3.0。
"""
import os
import sys
import math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import arcpy
    HAS_ARCPY = True
except ImportError:
    HAS_ARCPY = False

try:
    from openpyxl import Workbook
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

# ====================================================================
# CONFIG（AI 可改）
# ====================================================================
GDB = r""                          # 村庄规划数据库.gdb（含 GHDLTB/JQDLTB/GKBJ）
OUT_DIR = r".\village_tables"      # 成果表输出目录
VILLAGE_NAME = ""                  # 村庄名（写表头用）
DIGIT = 2                          # 面积小数位（公顷）
# ====================================================================

SQM_TO_HA = 1.0 / 10000.0  # 平方米 -> 公顷


# ====================================================================
# 一、用地用海编码 -> 成果表用地类型 的映射
#     来源：CCTool Data/Excel/用地用海代码_村庄功能.xlsx（177条）。
#     这里固化"成果表需要的分类键"（与 4 个【模板】*.xlsx 的行序一致）。
#     每个键对应一组用地用海编码前缀（GHDLBM/JQDLBM 前缀匹配）。
# ====================================================================

# 成果表行序与用地用海编码前缀（按【模板】现状指标表/空间功能结构调整表 R4-R35）
INDICATOR_ROWS = [
    # (显示名, [用地用海编码前缀列表], 层级)  层级: 'top'=一级, 'sub'=明细
    ("耕地（01）", ["01"], "top"),
    ("园地（02）", ["02"], "top"),
    ("林地（03）", ["03"], "top"),
    ("草地（04）", ["04"], "top"),
    ("湿地（05）", ["05"], "top"),
    ("农业设施建设用地（06）", ["06"], "top"),
    # 村庄建设用地明细
    ("居住用地（0703-0704）", ["0703", "0704"], "sub"),
    ("公共管理与公共服务用地（08）", ["08"], "sub"),
    ("商业服务业用地（09）", ["09"], "sub"),
    ("工业用地（1001）", ["1001"], "sub"),
    ("仓储用地（11）", ["11"], "sub"),
    ("城镇村道路用地（1207）", ["1207"], "sub"),
    ("交通场站用地（1208）", ["1208"], "sub"),
    ("其他交通设施用地（1209）", ["1209"], "sub"),
    ("公用设施用地（1301-1310,1312）",
     ["1301", "1302", "1303", "1304", "1305", "1306", "1307", "1308", "1309", "1310", "1312"], "sub"),
    ("绿地与开敞空间用地（14）", ["14"], "sub"),
    ("留白用地（16）", ["16"], "sub"),
    ("空闲地（2301）", ["2301"], "sub"),
    # 其他建设
    ("城镇用地（0701-0702）", ["0701", "0702"], "sub"),
    ("区域基础设施用地（1201-1206,1311）",
     ["1201", "1202", "1203", "1204", "1205", "1206", "1311"], "sub"),
    ("其他建设用地（15,1002,1003）", ["15", "1002", "1003"], "sub"),
    # 水域与海域
    ("陆地水域（17）", ["17"], "top"),
    ("渔业用海（18）", ["18"], "top"),
    ("工矿通信用海（19）", ["19"], "top"),
    ("交通运输用海（20）", ["20"], "top"),
    ("游憩用海（21）", ["21"], "top"),
    ("特殊用海（22）", ["22"], "top"),
    ("其他土地（2302-2307）", ["2302", "2303", "2304", "2305", "2306", "2307"], "top"),
    ("其他海域（24）", ["24"], "top"),
]

# 规划指标一览表的 13 项指标（按【模板】规划指标一览表 R3-R16）
# (序号, 指标名, 属性, 单位, 用地前缀或特殊键)
INDICATOR_TABLE_ROWS = [
    (1, "村域建设用地总面积", "约束性", "公顷", "village_build_total"),
    (2, "村域城乡建设用地面积", "约束性", "公顷", "urban_rural_build"),
    (3, "村庄建设用地规模", "预期性", "公顷", "village_build"),
    (4, "公共管理与公共服务用地规模", "预期性", "公顷", "08"),
    (5, "公用设施用地规模", "预期性", "公顷", "13"),
    (6, "人均村庄建设用地面积", "预期性", "平方米/人", "per_capita"),
    (7, "生态保护红线面积", "约束性", "公顷", "gkbj:生态保护红线"),
    (8, "永久基本农田保护面积", "约束性", "公顷", "gkbj:永久基本农田"),
    (9, "耕地保有量", "约束性", "公顷", "01"),
    (10, "林地保有量", "约束性", "公顷", "03"),
    (11, "湿地面积", "约束性", "公顷", "05"),
    (12, "大陆自然海岸线保有率", "约束性", "%", "coastline"),
    (13, "自然和文化遗产", "预期性", "处", "heritage"),
]

# 国土空间管控表的 8 类（按【模板】国土空间管控表 R4-R11）
GKBJ_TABLE_TYPES = [
    "城镇空间", "村庄集中建设区", "村庄弹性发展区", "一般农业空间",
    "一般生态空间", "永久基本农田", "生态保护红线", "其他",
]


# ====================================================================
# 二、统计函数
# ====================================================================

def _code_match(code, prefixes):
    """用地编码前缀匹配（code 去空格，前缀左匹配）。"""
    if not code or not prefixes:
        return False
    code = str(code).strip()
    return any(code.startswith(p) for p in prefixes)


def _is_geographic_fc(fc_path):
    """判断要素类空间参考是否为地理坐标系（地理坐标系 SHAPE@AREA 为平方度，须用椭球面积）。"""
    try:
        sr = arcpy.Describe(fc_path).spatialReference
        return sr is not None and getattr(sr, "type", "") == "Geographic"
    except Exception:
        return False


def collect_area_by_code(fc_path, code_field="GHDLBM"):
    """对要素类的某编码字段做面积统计，返回 {code_prefix_or_full: total_sqm}。
    地理坐标系自动用椭球面积（平方米），投影坐标系用 SHAPE@AREA。
    同时返回总面积和记录数。
    """
    stats = {}
    total = 0.0
    cnt = 0
    if not HAS_ARCPY:
        return stats, total, cnt
    use_geodesic = _is_geographic_fc(fc_path)
    fields = [code_field, "SHAPE@" if use_geodesic else "SHAPE@AREA"]
    with arcpy.da.SearchCursor(fc_path, fields) as cur:
        for row in cur:
            code, val = row[0], row[1]
            if code is None:
                continue
            code = str(code).strip()
            if use_geodesic:
                area = abs(float(val.getArea("GEODESIC", "SQUAREMETERS"))) if val is not None else 0.0
            else:
                area = float(val) if val is not None else 0.0
            stats[code] = stats.get(code, 0.0) + area
            total += area
            cnt += 1
    return stats, total, cnt


def aggregate(stats, prefixes):
    """按前缀列表累加统计。"""
    s = 0.0
    for code, area in stats.items():
        if _code_match(code, prefixes):
            s += area
    return s


def collect_gkbj_area(fc_path):
    """统计 GKBJ 管控边界按 GKBJLXMC 的面积，返回 {type_name: sqm}。"""
    stats = {}
    if not HAS_ARCPY:
        return stats
    type_field = "GKBJLXMC"
    # 兼容字段名大小写
    fnames = {f.name for f in arcpy.ListFields(fc_path)}
    if type_field not in fnames:
        # 尝试小写变体
        for cand in ("GKBJLXMC", "gkbjlxmc"):
            if cand in fnames:
                type_field = cand
                break
    use_geodesic = _is_geographic_fc(fc_path)
    geom_fld = "SHAPE@" if use_geodesic else "SHAPE@AREA"
    with arcpy.da.SearchCursor(fc_path, [type_field, geom_fld]) as cur:
        for row in cur:
            tn, val = row[0], row[1]
            if tn is None:
                continue
            tn = str(tn).strip()
            if use_geodesic:
                area = abs(float(val.getArea("GEODESIC", "SQUAREMETERS"))) if val is not None else 0.0
            else:
                area = float(val) if val is not None else 0.0
            stats[tn] = stats.get(tn, 0.0) + area
    return stats


def round_safe(v, d=None):
    """安全四舍五入（处理 None/NaN）。d 未指定时使用当前 DIGIT。"""
    if d is None:
        d = DIGIT
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return 0.0
    return round(float(v), d)


# ====================================================================
# 三、Excel 写入（全程 ws.cell 定位，照 B2 铁律）
# ====================================================================

def _style_header(ws, row, cols):
    """简单表头加粗。"""
    from openpyxl.styles import Font
    for c in range(1, cols + 1):
        cell = ws.cell(row=row, column=c)
        if cell.value is not None:
            cell.font = Font(bold=True)


def write_xztzb(ws, jq_stats, jq_total):
    """现状指标表：R4-R35 面积+比重。面积列=5, 比重列=6。"""
    ws.cell(row=1, column=1, value="单位：公顷、%")
    ws.cell(row=2, column=1, value="用地类型名称及编码")
    ws.cell(row=2, column=5, value="规划基期年")
    ws.cell(row=3, column=5, value="面积")
    ws.cell(row=3, column=6, value="比重")
    start = 4
    row_idx = start
    # 写明细行
    sub_indices = []  # 村庄建设用地的明细行（R11-R22），用于算小计
    rural_build_indices = []
    for i, (name, prefixes, lvl) in enumerate(INDICATOR_ROWS):
        r = start + i
        ws.cell(row=r, column=4, value=name)  # 显示名放 D 列（最细列）
        if lvl == "top" or lvl == "sub":
            area = aggregate(jq_stats, prefixes) if prefixes else 0.0
            ws.cell(row=r, column=5, value=round_safe(area * SQM_TO_HA))
            pct = (area / jq_total * 100.0) if jq_total else 0.0
            ws.cell(row=r, column=6, value=round_safe(pct, d=2))
        if lvl == "sub" and name not in ("城镇用地",):
            sub_indices.append(r)
        if name in ("区域基础设施用地（1201-1206,1311）", "其他建设用地（15,1002,1003）"):
            rural_build_indices.append(r)
    _style_header(ws, 2, 6)
    _style_header(ws, 3, 6)


def write_kjgnjgtzb(ws, jq_stats, jq_total, gh_stats, gh_total):
    """空间功能结构调整表：基期年(列5,6) + 目标年(列7,8) + 增减(列9)。"""
    ws.cell(row=1, column=1, value="单位：公顷、%")
    ws.cell(row=2, column=1, value="用地类型名称及编码")
    ws.cell(row=2, column=5, value="规划基期年")
    ws.cell(row=2, column=7, value="规划目标年")
    ws.cell(row=2, column=9, value="规划期内面积增减")
    ws.cell(row=3, column=5, value="面积")
    ws.cell(row=3, column=6, value="比重")
    ws.cell(row=3, column=7, value="面积")
    ws.cell(row=3, column=8, value="比重")
    start = 4
    for i, (name, prefixes, lvl) in enumerate(INDICATOR_ROWS):
        r = start + i
        ws.cell(row=r, column=4, value=name)
        if lvl in ("top", "sub") and prefixes:
            xz = aggregate(jq_stats, prefixes)
            gh = aggregate(gh_stats, prefixes)
            ws.cell(row=r, column=5, value=round_safe(xz * SQM_TO_HA))
            ws.cell(row=r, column=6, value=round_safe(xz / jq_total * 100 if jq_total else 0, 2))
            ws.cell(row=r, column=7, value=round_safe(gh * SQM_TO_HA))
            ws.cell(row=r, column=8, value=round_safe(gh / gh_total * 100 if gh_total else 0, 2))
            ws.cell(row=r, column=9, value=round_safe((gh - xz) * SQM_TO_HA))
    _style_header(ws, 2, 9)
    _style_header(ws, 3, 9)


def write_ghzbb(ws, jq_stats, gh_stats, gkbj_stats, population=None):
    """规划指标一览表：序号/指标/属性/单位/现状(列5)/规划(列6)。"""
    headers = ["序号", "指标", "属性", "单位", "现状基期年", "规划目标年"]
    for c, h in enumerate(headers, start=1):
        ws.cell(row=1, column=c, value=h)
    # 分类标题行
    ws.cell(row=2, column=1, value="一、村庄发展性指标")
    dev_keys = ["village_build_total", "urban_rural_build", "village_build", "08", "13", "per_capita"]
    prot_keys = ["gkbj:生态保护红线", "gkbj:永久基本农田", "01", "03", "05", "coastline", "heritage"]
    r = 3
    for seq, name, attr, unit, key in INDICATOR_TABLE_ROWS:
        ws.cell(row=r, column=1, value=seq)
        ws.cell(row=r, column=2, value=name)
        ws.cell(row=r, column=3, value=attr)
        ws.cell(row=r, column=4, value=unit)
        # 计算
        xz_val = _calc_indicator(key, jq_stats, gkbj_stats, population)
        gh_val = _calc_indicator(key, gh_stats, gkbj_stats, population)
        if key == "per_capita":
            # 人均 = 村庄建设用地面积(平方米) / 规划人口
            pass
        ws.cell(row=r, column=5, value=round_safe(xz_val) if "%" not in unit else round_safe(xz_val, 2))
        ws.cell(row=r, column=6, value=round_safe(gh_val) if "%" not in unit else round_safe(gh_val, 2))
        if seq == 6:
            ws.cell(row=r + 1, column=1, value="二、村庄保护性指标")
            r += 1
        r += 1
    _style_header(ws, 1, 6)


def _calc_indicator(key, stats, gkbj_stats, population=None):
    """根据指标 key 计算数值。"""
    if key.startswith("gkbj:"):
        tn = key.split(":", 1)[1]
        return gkbj_stats.get(tn, 0.0) * SQM_TO_HA
    if key in ("01", "02", "03", "04", "05", "08", "13"):
        return aggregate(stats, [key]) * SQM_TO_HA
    if key == "village_build":
        prefixes = ["0703", "0704", "08", "09", "1001", "11", "1207", "1208", "1209",
                    "1301", "1302", "1303", "1304", "1305", "1306", "1307", "1308", "1309", "1310", "1312",
                    "14", "16", "2301"]
        return aggregate(stats, prefixes) * SQM_TO_HA
    if key == "urban_rural_build":
        prefixes = ["07", "08", "09", "1001", "11", "1207", "1208", "1209",
                    "1301", "1302", "1303", "1304", "1305", "1306", "1307", "1308", "1309", "1310", "1312",
                    "14", "16", "2301"]
        return aggregate(stats, prefixes) * SQM_TO_HA
    if key == "village_build_total":
        prefixes = ["07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "2301"]
        return aggregate(stats, prefixes) * SQM_TO_HA
    if key == "per_capita":
        if population and population > 0:
            v = _calc_indicator("village_build", stats, gkbj_stats)
            return v * 10000.0 / population  # 公顷->平方米再除人口
        return 0.0
    return 0.0


def write_gkbj_table(ws, gkbj_stats):
    """国土空间管控表：类型名(列2)/面积公顷(列3)/占比%(列4)。"""
    ws.cell(row=2, column=2, value="国土空间管控表")
    ws.cell(row=3, column=2, value="管控边界类型名称")
    ws.cell(row=3, column=3, value="面积（公顷）")
    ws.cell(row=3, column=4, value="占比（%）")
    total = sum(gkbj_stats.values())
    r = 4
    for tn in GKBJ_TABLE_TYPES:
        ws.cell(row=r, column=2, value=tn)
        area = gkbj_stats.get(tn, 0.0)
        ws.cell(row=r, column=3, value=round_safe(area * SQM_TO_HA))
        pct = (area / total * 100.0) if total else 0.0
        ws.cell(row=r, column=4, value=round_safe(pct, 2))
        r += 1
    # 合计行
    ws.cell(row=r, column=2, value="合计")
    ws.cell(row=r, column=3, value=round_safe(total * SQM_TO_HA))
    ws.cell(row=r, column=4, value=round_safe(total / total * 100 if total else 0, 2))
    _style_header(ws, 3, 4)


# ====================================================================
# 四、主流程
# ====================================================================

def main(gdb=None, out_dir=None, village_name=None, digit=None):
    global DIGIT
    gdb = gdb or GDB
    out_dir = out_dir or OUT_DIR
    village_name = village_name or VILLAGE_NAME or "(村名)"
    if digit is not None:
        DIGIT = digit

    if not HAS_OPENPYXL:
        print("[FAIL] 需要 openpyxl: pip install openpyxl")
        return False
    if not gdb or not os.path.exists(gdb):
        print("[FAIL] 未指定或找不到 --gdb（村庄规划数据库.gdb）: %s" % (gdb or "(空)"))
        return False

    print("=" * 60)
    print("[build_indicator_tables] 村庄规划成果表生成")
    print("=" * 60)
    print("空间库:", gdb)
    print("输出目录:", out_dir)
    print("村庄:", village_name)

    os.makedirs(out_dir, exist_ok=True)

    # 定位图层
    def find_fc(name):
        # 优先在数据集里找
        arcpy.env.workspace = gdb
        for ds in arcpy.ListDatasets() or []:
            ds_path = os.path.join(gdb, ds)
            arcpy.env.workspace = ds_path
            if name in (arcpy.ListFeatureClasses() or []):
                return os.path.join(ds_path, name)
        arcpy.env.workspace = gdb
        if name in (arcpy.ListFeatureClasses() or []):
            return os.path.join(gdb, name)
        return None

    ghdlb = find_fc("GHDLTB")
    jqdltb = find_fc("JQDLTB")
    gkbj = find_fc("GKBJ")
    print("定位图层: GHDLTB=", ghdlb, "JQDLTB=", jqdltb, "GKBJ=", gkbj)

    gh_stats, gh_total, gh_cnt = ({}, 0.0, 0)
    jq_stats, jq_total, jq_cnt = ({}, 0.0, 0)
    gkbj_stats = {}
    if ghdlb:
        gh_stats, gh_total, gh_cnt = collect_area_by_code(ghdlb, "GHDLBM")
        print("  GHDLTB 记录=%d 总面积=%.2f ㎡ = %.2f 公顷" % (gh_cnt, gh_total, gh_total * SQM_TO_HA))
    if jqdltb:
        jq_stats, jq_total, jq_cnt = collect_area_by_code(jqdltb, "JQDLBM")
        print("  JQDLTB 记录=%d 总面积=%.2f 公顷" % (jq_cnt, jq_total * SQM_TO_HA))
    if gkbj:
        gkbj_stats = collect_gkbj_area(gkbj)
        print("  GKBJ 类型数=%d 总面积=%.2f 公顷" % (len(gkbj_stats), sum(gkbj_stats.values()) * SQM_TO_HA))

    # 生成 4 张表
    outputs = []
    wb = Workbook()
    ws = wb.active
    ws.title = "现状指标表"
    write_xztzb(ws, jq_stats, jq_total)
    out1 = os.path.join(out_dir, "现状指标表.xlsx")
    wb.save(out1)
    outputs.append(out1)

    wb = Workbook()
    ws = wb.active
    ws.title = "空间功能结构调整表"
    write_kjgnjgtzb(ws, jq_stats, jq_total, gh_stats, gh_total)
    out2 = os.path.join(out_dir, "空间功能结构调整表.xlsx")
    wb.save(out2)
    outputs.append(out2)

    wb = Workbook()
    ws = wb.active
    ws.title = "规划指标一览表"
    write_ghzbb(ws, jq_stats, gh_stats, gkbj_stats)
    out3 = os.path.join(out_dir, "规划指标一览表.xlsx")
    wb.save(out3)
    outputs.append(out3)

    wb = Workbook()
    ws = wb.active
    ws.title = "国土空间管控表"
    write_gkbj_table(ws, gkbj_stats)
    out4 = os.path.join(out_dir, "国土空间管控表.xlsx")
    wb.save(out4)
    outputs.append(out4)

    print("\n[OK] 成果表已生成:")
    for o in outputs:
        print("  -", o)
    print("=" * 60)
    return True


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="村庄规划成果表生成")
    p.add_argument("--gdb", default=GDB, help="村庄规划数据库.gdb 路径")
    p.add_argument("--out-dir", default=OUT_DIR, help="成果表输出目录")
    p.add_argument("--village-name", default=VILLAGE_NAME, help="村庄名")
    p.add_argument("--digit", type=int, default=DIGIT, help="面积小数位数（默认 2）")
    args = p.parse_args()
    ok = main(args.gdb, args.out_dir, args.village_name, digit=args.digit)
    sys.exit(0 if ok else 1)
