# -*- coding: utf-8 -*-
r"""
国土空间规划 GDB 空间图形 / 拓扑 / 图数一致性 审查脚本
（与 audit_full.py 结构审查、audit_values.py 数值审查 并列）

覆盖规程表14(国家)/表7(湖北) 的"空间图形数据拓扑检查""成果间检查""空间数据基本检查-数据基础"。
本脚本只读不修库；所有临时输出走临时 GDB，跑完清理。

用法:
  单库审查:        python audit_topology.py --gdb "路径\xxx.gdb"
  多库审查:        python audit_topology.py --gdb 库A --gdb 库B
  指定输出文件:    python audit_topology.py --gdb "..." --out result.txt
  跳过耗时项:      python audit_topology.py --gdb "..." --skip-slow

检查项（A 档，纯本地、规程硬性要求）:
  1. 坐标系 CGCS2000（GCS factoryCode=4490 或 name 含 CGCS2000）
  2. 几何质量: 空几何 / 非简单几何(自相交/自重叠/short segment/null/multipart) via CheckGeometry
  3. 面层重叠、面层多部件、面层自相交（CheckGeometry 的 SELF_INTERSECT/MULTIPART + 层内 Intersect）
  4. 碎面: <200㎡、<1㎡、狭长(面积/周长<0.2) —— 仅维护后(WHH)面层
  5. 碎线: <0.2m —— 仅维护后(WHH)线层（湖北表7新增）
  6. 三线不重叠: WHHYJJBNT ∩ WHHCZKFBJ(∩ WHHSTBHHX 若存在)；重叠面积<1㎡ 视为通过
  7. 图数一致性: 属性 MJ vs 椭球面积 round(!shape.geodesicarea!,2)，
     用 round(getArea("GEODESIC","METERS"),2) 测算，绝对差≤1㎡ 或相对差≤0.5% 视为通过。
     注：阈值放宽到 1㎡/0.5% 是为了容忍椭球面积算法的微小口径差
     （getArea 与 CalculateGeometryAttributes 的 AREA_GEODESIC 有 0.01~0.04㎡ 差异），
     真正严重的图数错误（手工填错几个数量级、几何碎面/自相交致面积偏离）都能抓到。
     修复见 --fix-mj。

未自动检查（B 档，人工/业务）:
  - 维护前后面积守恒: WHC 几何与 WHQ/WHH 99.98% 重叠，"前-调出+调入=后" 公式
    机械套用会误报，需按业务核对（CZKFBJ/YJJBNT 等有真实净变化层另行处理）。
  - 注：官方质检系统用的"实际图形面积"算法是黑盒，与 ArcPy 椭球面积口径有 1~3%
    差异（方向不固定）；本检查抓大错，官方报的极少量 1~2% 微差案例人工核对即可。

阈值(可在常量区调整):
  AREA_REL_TOL = 0.005        # 图数/面积相对差 0.5%
  AREA_ABS_TOL = 1.0          # 图数/面积绝对差 1㎡
  THREE_LINE_TOL = 1.0        # 三线重叠容差 1㎡
  SLIVER_AREA = 200.0         # 碎面 200㎡
  SLIVER_TINY = 1.0           # 碎片 1㎡
  SLIVER_RATIO = 0.2          # 狭长 面积/周长
  SHORT_LINE = 0.2            # 碎线 0.2m

依赖: arcpy (ArcGIS Pro 自带 Python 环境)
"""
import arcpy, os, sys, re, argparse, contextlib, tempfile
from collections import defaultdict

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# ============ 阈值 ============
AREA_REL_TOL = 0.005
AREA_ABS_TOL = 1.0
THREE_LINE_TOL = 1.0
SLIVER_AREA = 200.0
SLIVER_TINY = 1.0
SLIVER_RATIO = 0.2
SHORT_LINE = 0.2

# CGCS2000 判据
CGCS2000_FACTORY = 4490  # GCS_China_2000
def is_cgcs2000(sr):
    if sr is None or not sr.name:
        return False
    if getattr(sr, "factoryCode", None) == CGCS2000_FACTORY:
        return True
    if getattr(sr, "GCSfactoryCode", None) == CGCS2000_FACTORY:
        return True
    n = (sr.name or "").upper().replace(" ", "")
    return "CGCS2000" in n or "CHINA2000" in n


def _is_geographic_sr(sr):
    return sr is not None and getattr(sr, "type", "") == "Geographic"


def _geom_area_m2(geom, is_geo):
    """返回几何面积（平方米）：地理坐标系用椭球面积，投影坐标系用平面面积。"""
    if geom is None:
        return 0.0
    if is_geo:
        return abs(float(geom.getArea("GEODESIC", "SQUAREMETERS")))
    return abs(float(geom.area))


def _geom_length_m(geom, is_geo):
    """返回几何周长/长度（米）：地理坐标系用测地线长度，投影坐标系用平面长度。"""
    if geom is None:
        return 0.0
    if is_geo:
        return abs(float(geom.getLength("GEODESIC", "METERS")))
    return abs(float(geom.length))


def _sum_fc_area_m2(fc_path, sr=None):
    """求和面要素类总面积（平方米）：地理坐标系走椭球面积，投影坐标系走 SHAPE@AREA。"""
    if sr is None:
        try:
            sr = arcpy.Describe(fc_path).spatialReference
        except Exception:
            sr = None
    is_geo = _is_geographic_sr(sr)
    total = 0.0
    if is_geo:
        with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
            for (g,) in cur:
                if g is not None:
                    total += abs(float(g.getArea("GEODESIC", "SQUAREMETERS")))
    else:
        with arcpy.da.SearchCursor(fc_path, ["SHAPE@AREA"]) as cur:
            for (a,) in cur:
                total += a or 0.0
    return total

# 维护类型 WHLX（规程表7注3：1=调出 2=属性变更 3=调入；实测汉川数据验证）
WHLX_OUT = "1"
WHLX_ATTR = "2"
WHLX_IN = "3"

# 三线图层基础名（WHH 前缀已剥离）
THREE_LINE_BASES = ["YJJBNT", "CZKFBJ", "STBHHX"]

# 维护后规划分区/用地用海类（应无缝的面层）—— 用于"缝隙"检查（B 档，默认跳过）
SEAMLESS_BASES = {"YDYHGHFQ", "ZXCQGHYDYH", "ZXCQGHFQ", "ZXQGHYDYH", "ZXQGHFQ"}

# 基础库几何一致性（检查9/10/11）相关常量
BASE_CONSISTENCY_BASES = {"YDYHGHFQ", "ZXCQGHYDYH", "ZXCQGHFQ", "ZXQGHYDYH", "ZXQGHFQ",
                          "CZKFBJ", "DLCZJSYD", "LSWHBHX", "ZXCQCSHX", "ZXCQCSLVX",
                          "ZXCQCSZX", "YJJBNT", "STBHHX", "GHZZXQFW", "JSXMKJBJD",
                          "JSXMKJBJM", "JSXMKJBJX"}

# 曲线段类型（非简单几何检查用）
CURVE_TYPES = {"BezierCurve", "CircularArc", "EllipticArc"}

# 生态红线图层基础名 + 小图斑面积阈值（检查7）
REDLINE_BASE = "STBHHX"
REDLINE_AREA = 1_000_000.0  # 1 平方公里


def base_name(fc):
    for pre in ("WHC", "WHQ", "WHH"):
        if fc.startswith(pre):
            rest = fc[len(pre):]
            if rest.startswith("Z") and rest[1:3] == "ZX":  # 镇中心区（如 ZZXQGHFQ → ZXQGHFQ）
                rest = rest[1:]
            return rest
    return fc


def list_all_fcs(gdb):
    """递归枚举 GDB 内全部要素类（根目录 + 所有要素数据集），返回 {图层名: 完整路径}。

    注意：arcpy.ListFeatureClasses() 无参调用只返回 GDB 根目录下的要素类，
    若图层放在要素数据集内会漏枚举，必须递归 ListDatasets()。
    匹配用图层名，运算用完整路径（避免同名图层歧义）。
    """
    result = {}
    arcpy.env.workspace = gdb
    for fc in (arcpy.ListFeatureClasses() or []):
        result[fc] = os.path.join(gdb, fc)
    list_ds = getattr(arcpy, "ListDatasets", None)
    if callable(list_ds):
        for ds in (list_ds("", "Feature") or []):
            for fc in (arcpy.ListFeatureClasses(feature_dataset=ds) or []):
                result[fc] = os.path.join(gdb, ds, fc)
    return result


def list_fields_safe(fc):
    return {f.name.upper(): f.name for f in arcpy.ListFields(fc)}


# ============ 1. 坐标系 ============
def check_sr(gdb, fc, rep, full=None, desc=None):
    full = full or os.path.join(gdb, fc)
    sr = (desc or arcpy.Describe(full)).spatialReference
    ok = is_cgcs2000(sr)
    rep.append((fc, "坐标系",
                "✅" if ok else "❌",
                f"SR={sr.name if sr else 'None'} (factoryCode={getattr(sr,'factoryCode',None)})",
                "OK" if ok else "ERR"))
    return ok


# ============ 2/3. 几何质量 + 拓扑 ============
# CheckGeometry 检测问题类型（arcpy 问题代码）
CHECK_PROBLEMS = {
    "NULL_GEOMETRY": "空几何",
    "SELF_INTERSECT": "自相交",
    "SELF_OVERLAP": "自重叠",
    "MULTIPART": "多部件",
    "SHORT_SEGMENT": "短段",
    "RING_DIRECTION": "环方向",
    "INCORRECT_RING_ORDERING": "环顺序",
    "DUPLICATE_VERTEX": "重复顶点",
    "MINIMAL_DISTANCE": "顶点过近",
}


def _extract_gap_stats(err_line_fc, sr):
    """从 ExportTopologyErrors 导出的 _err_line 统计真实内部缝隙数量与面积。

    Pro 3.7 实测：Must Not Have Gaps (Area) 仅写 _err_line（_err_poly 恒为 0），
    且每个连通面域的外边界也会输出 1 条闭环线。
    判定规则：将每条 esriTRTAreaNoGaps 闭环线转为多边形，按面积降序做包含深度判定：
      - 偶数深度（0=外边界，2=缝隙内孤岛）非缝隙；
      - 奇数深度（1, 3, ...）为真实内部缝隙，净面积 = Σ(奇数层面积) - Σ(正偶数层面积)。
    """
    if not arcpy.Exists(err_line_fc):
        return 0, 0.0, 0.0
    is_geo = _is_geographic_sr(sr)
    fnames = {f.name.upper(): f.name for f in arcpy.ListFields(err_line_fc)}
    rule_fld = fnames.get("RULETYPE")
    cur_flds = ["SHAPE@", rule_fld] if rule_fld else ["SHAPE@"]
    ring_polys = []
    with arcpy.da.SearchCursor(err_line_fc, cur_flds) as cur:
        for row in cur:
            geom = row[0]
            if rule_fld and row[1] and "Gap" not in str(row[1]):
                continue
            if geom is None or geom.partCount == 0:
                continue
            for part in geom:
                pts = [p for p in part if p is not None]
                if len(pts) >= 3:
                    arr = arcpy.Array(pts)
                    poly = arcpy.Polygon(arr, sr)
                    area_m2 = _geom_area_m2(poly, is_geo)
                    if poly and area_m2 > 0:
                        len_m = _geom_length_m(poly, is_geo)
                        ring_polys.append((area_m2, len_m, poly))
    if not ring_polys:
        return 0, 0.0, 0.0
    # 按面积降序排列，仅大环可能包含小环
    ring_polys.sort(key=lambda x: -x[0])
    gap_cnt = 0
    gap_area = 0.0
    gap_len = 0.0
    for i, (area_i, len_i, poly_i) in enumerate(ring_polys):
        probe = poly_i.labelPoint
        depth = 0
        if probe is not None:
            for j in range(i):
                _, _, poly_j = ring_polys[j]
                if poly_j.contains(probe):
                    depth += 1
        if depth % 2 == 1:
            gap_cnt += 1
            gap_area += area_i
            gap_len += len_i
        elif depth > 0:
            # 缝隙内的孤岛：从所在缝隙面积中扣除
            gap_area = max(0.0, gap_area - area_i)
    return gap_cnt, gap_area, gap_len


def _report_gap_result(fc, gap_cnt, gap_area, gap_len, rep):
    if gap_cnt == 0 or gap_area <= 1e-6:
        sev, tag = "OK", "✅"
        msg = f"层内无缝隙(拓扑MustNotHaveGaps，缝隙{gap_area:.3f}㎡)"
    elif gap_area <= AREA_ABS_TOL:
        sev, tag = "WARN", "⚠️ "
        msg = f"层内小缝隙 {gap_cnt} 处，合计 {gap_area:.2f}㎡(周长{gap_len:.1f}m，≤{AREA_ABS_TOL:g}㎡)"
    else:
        sev, tag = "ERR", "❌"
        msg = f"层内缝隙 {gap_cnt} 处，合计 {gap_area:.2f}㎡(周长{gap_len:.1f}m，>{AREA_ABS_TOL:g}㎡)"
    rep.append((fc, "面层缝隙", tag, msg, sev))


def check_polygon_topology(full, fc, tmp_gdb, rep, check_overlap=True, do_check_gaps=False, sr=None):
    """在单次 CopyFeatures + 单拓扑中同时检查 Must Not Overlap 与（可选）Must Not Have Gaps。"""
    if not check_overlap and not do_check_gaps:
        return
    safe_tag = re.sub(r"[^A-Za-z0-9_]", "_", fc)
    ds_name = f"TopoDS_{safe_tag}"
    topo_name = f"Topo_{safe_tag}"
    err_prefix = f"{safe_tag}_err"
    for nm in (topo_name, ds_name):
        p = os.path.join(tmp_gdb, nm)
        if arcpy.Exists(p):
            arcpy.management.Delete(p)
    try:
        sr = sr or arcpy.Describe(full).spatialReference
        ds_path = arcpy.management.CreateFeatureDataset(tmp_gdb, ds_name, sr).getOutput(0)
        copy_fc = os.path.join(ds_path, safe_tag + "_copy")
        arcpy.management.CopyFeatures(full, copy_fc)
        topo_path = arcpy.management.CreateTopology(ds_path, topo_name, "").getOutput(0)
        arcpy.management.AddFeatureClassToTopology(topo_path, copy_fc, "", "")
        if check_overlap:
            arcpy.management.AddRuleToTopology(topo_path, "Must Not Overlap (Area)", copy_fc, "", "", "")
        if do_check_gaps:
            arcpy.management.AddRuleToTopology(topo_path, "Must Not Have Gaps (Area)", copy_fc, "", "", "")
        arcpy.management.ValidateTopology(topo_path)
        for suffix in ("_poly", "_line", "_point"):
            p = os.path.join(tmp_gdb, err_prefix + suffix)
            if arcpy.Exists(p):
                arcpy.management.Delete(p)
        arcpy.management.ExportTopologyErrors(topo_path, tmp_gdb, err_prefix)

        if check_overlap:
            err_area = os.path.join(tmp_gdb, err_prefix + "_poly")
            overlap_cnt = 0
            overlap_area = 0.0
            is_geo = _is_geographic_sr(sr)
            if arcpy.Exists(err_area):
                fnames = {f.name.upper(): f.name for f in arcpy.ListFields(err_area)}
                rule_fld = fnames.get("RULETYPE")
                geom_tok = "SHAPE@" if is_geo else "SHAPE@AREA"
                cur_flds = [geom_tok, rule_fld] if rule_fld else [geom_tok]
                with arcpy.da.SearchCursor(err_area, cur_flds) as cur:
                    for row in cur:
                        if rule_fld and row[1] and "Overlap" not in str(row[1]):
                            continue
                        overlap_cnt += 1
                        if is_geo:
                            overlap_area += _geom_area_m2(row[0], True)
                        else:
                            overlap_area += row[0] or 0.0
            if overlap_area < AREA_ABS_TOL:
                rep.append((fc, "面层重叠", "✅",
                            f"层内无要素重叠(拓扑MustNotOverlap，重叠面积{overlap_area:.3f}㎡<{AREA_ABS_TOL:g}㎡容差)", "OK"))
            else:
                rep.append((fc, "面层重叠", "❌",
                            f"层内要素重叠 {overlap_cnt} 处，重叠面积合计 {overlap_area:.2f}㎡", "ERR"))

        if do_check_gaps:
            err_line = os.path.join(tmp_gdb, err_prefix + "_line")
            gap_cnt, gap_area, gap_len = _extract_gap_stats(err_line, sr)
            _report_gap_result(fc, gap_cnt, gap_area, gap_len, rep)
    except Exception as e:
        if check_overlap:
            rep.append((fc, "面层重叠", "⚠️ ", f"拓扑检查失败: {e}", "WARN"))
        if do_check_gaps:
            rep.append((fc, "面层缝隙", "⚠️ ", f"拓扑检查失败: {e}", "WARN"))
    finally:
        for nm in (topo_name, ds_name):
            p = os.path.join(tmp_gdb, nm)
            if arcpy.Exists(p):
                try: arcpy.management.Delete(p)
                except Exception: pass
        for suffix in ("_poly", "_line", "_point"):
            p = os.path.join(tmp_gdb, err_prefix + suffix)
            if arcpy.Exists(p):
                try: arcpy.management.Delete(p)
                except Exception: pass


def check_geometry_table(gdb, fc, tmp_gdb, rep, skip_slow, full=None, shape=None, sr=None, include_gaps=False):
    """用 CheckGeometry 查 9 类几何问题；无论几何有无错误均继续按需执行拓扑重叠/缝隙检查。"""
    full = full or os.path.join(gdb, fc)
    out_table = os.path.join(tmp_gdb, f"cg_{re.sub(r'[^A-Za-z0-9_]', '_', fc)}")
    if arcpy.Exists(out_table):
        arcpy.management.Delete(out_table)
    try:
        arcpy.management.CheckGeometry(full, out_table,
                                      validation_method="ESRI")
        if int(arcpy.GetCount_management(out_table).getOutput(0)) == 0:
            rep.append((fc, "几何质量", "✅", "无空几何/自相交/自重叠/多部件/短段/环方向/重复顶点", "OK"))
        else:
            prob_cnt = defaultdict(int)
            with arcpy.da.SearchCursor(out_table, ["PROBLEM"]) as cur:
                for (p,) in cur:
                    prob_cnt[p] += 1
            lines = [f"{CHECK_PROBLEMS.get(k,k)}={v}" for k, v in sorted(prob_cnt.items())]
            rep.append((fc, "几何质量", "❌", "；".join(lines), "ERR"))
    except Exception as e:
        rep.append((fc, "几何质量(CheckGeometry)", "⚠️ ", f"工具失败: {e}", "WARN"))

    # 层内重叠与（可选）缝隙检查独立于 CheckGeometry，即使 CheckGeometry=0 误也必须执行！
    if not skip_slow:
        if shape is None:
            desc = arcpy.Describe(full)
            shape = desc.shapeType
            sr = sr or desc.spatialReference
        if shape == "Polygon":
            check_polygon_topology(full, fc, tmp_gdb, rep,
                                   check_overlap=True, do_check_gaps=include_gaps, sr=sr)


def check_self_overlap(full, fc, tmp_gdb, rep):
    """面层层内要素是否重叠（兼容独立调用入口，委托至统一拓扑引擎）。"""
    check_polygon_topology(full, fc, tmp_gdb, rep, check_overlap=True, do_check_gaps=False)


def check_gaps(gdb, fc, tmp_gdb, rep, full=None):
    """面层缝隙检查（仅维护后规划分区/用地用海类，兼容独立调用入口）。"""
    bn = base_name(fc).upper()
    if not fc.upper().startswith("WHH") or bn not in SEAMLESS_BASES:
        return
    full = full or os.path.join(gdb, fc)
    check_polygon_topology(full, fc, tmp_gdb, rep, check_overlap=False, do_check_gaps=True)


# ============ 4/5. 碎面/碎线 ============
def check_slivers(gdb, fc, rep, full=None):
    """仅对 WHH 维护后面层/线层。地理坐标系自动使用椭球面积(㎡)与测地线长度(m)。"""
    full = full or os.path.join(gdb, fc)
    desc = arcpy.Describe(full)
    shape = desc.shapeType
    is_geo = _is_geographic_sr(desc.spatialReference)
    if not fc.upper().startswith("WHH"):
        return
    if shape == "Polygon":
        cnt_lt200 = cnt_lt1 = cnt_narrow = 0
        if is_geo:
            with arcpy.da.SearchCursor(full, ["SHAPE@"]) as cur:
                for (geom,) in cur:
                    if geom is None:
                        continue
                    area = _geom_area_m2(geom, True)
                    length = _geom_length_m(geom, True)
                    if area < SLIVER_AREA:
                        cnt_lt200 += 1
                    if area < SLIVER_TINY:
                        cnt_lt1 += 1
                    if length > 0 and (area / length) < SLIVER_RATIO:
                        cnt_narrow += 1
        else:
            with arcpy.da.SearchCursor(full, ["SHAPE@AREA", "SHAPE@LENGTH"]) as cur:
                for area, length in cur:
                    if area is None or length is None:
                        continue
                    if area < SLIVER_AREA:
                        cnt_lt200 += 1
                    if area < SLIVER_TINY:
                        cnt_lt1 += 1
                    # 狭长：面积/周长 < 0.2（周长=2*length 不准确，用 length 近似周长，ratio=area/length）
                    if length > 0 and (area / length) < SLIVER_RATIO:
                        cnt_narrow += 1
        issues = []
        if cnt_lt200: issues.append(f"<{SLIVER_AREA:g}㎡={cnt_lt200}")
        if cnt_lt1: issues.append(f"<{SLIVER_TINY:g}㎡={cnt_lt1}")
        if cnt_narrow: issues.append(f"狭长(面积/周长<{SLIVER_RATIO:g})={cnt_narrow}")
        if issues:
            rep.append((fc, "碎面", "❌", "；".join(issues), "ERR"))
        else:
            rep.append((fc, "碎面", "✅", f"无 <{SLIVER_AREA:g}㎡/<{SLIVER_TINY:g}㎡/狭长 图斑", "OK"))
    elif shape == "Polyline":
        cnt_short = 0
        if is_geo:
            with arcpy.da.SearchCursor(full, ["SHAPE@"]) as cur:
                for (geom,) in cur:
                    if geom is not None and _geom_length_m(geom, True) < SHORT_LINE:
                        cnt_short += 1
        else:
            with arcpy.da.SearchCursor(full, ["SHAPE@LENGTH"]) as cur:
                for (length,) in cur:
                    if length is not None and length < SHORT_LINE:
                        cnt_short += 1
        if cnt_short:
            rep.append((fc, "碎线", "❌", f"<{SHORT_LINE:g}m={cnt_short}", "ERR"))
        else:
            rep.append((fc, "碎线", "✅", f"无 <{SHORT_LINE:g}m 碎线", "OK"))


# ============ 6.5 非简单几何（曲线/弧段） ============
def check_nonsimple(gdb, fc, rep, full=None):
    """非简单几何检查（规程表14"面层是否存在弧段、曲线等"，仅维护后 WHH 面层）。

    使用 Geometry.hasCurves 属性 O(1) 判定真实曲线（Pro 3.7 实测遍历 part 恒返回 Point，
    无法可靠检出 true curve，必须用 geom.hasCurves）。
    """
    full = full or os.path.join(gdb, fc)
    if not fc.upper().startswith("WHH"):
        return
    if arcpy.Describe(full).shapeType != "Polygon":
        return
    bad = 0
    with arcpy.da.SearchCursor(full, ["SHAPE@"]) as cur:
        for (geom,) in cur:
            if geom is not None and getattr(geom, "hasCurves", False):
                bad += 1
    if bad:
        rep.append((fc, "非简单几何", "❌", f"含曲线/弧段要素 {bad} 个", "ERR"))
    else:
        rep.append((fc, "非简单几何", "✅", "无曲线/弧段（全部直线段）", "OK"))


def check_polygon_geometry_metrics_single_pass(full, fc, rep, sr=None):
    """单次游标合并执行面层的 碎面 + 图数一致(MJ椭球) + 非简单几何(hasCurves) 三项检查。
    地理坐标系(如 EPSG:4490)碎面面积/周长自动走椭球面积(㎡)与测地线长度(m)。"""
    is_whh = fc.upper().startswith("WHH")
    flds = list_fields_safe(full)
    has_mj = "MJ" in flds
    mj_name = flds.get("MJ")
    bsm_name = flds.get("BSM") if has_mj else None

    if not is_whh and not has_mj:
        return

    if sr is None:
        try:
            sr = arcpy.Describe(full).spatialReference
        except Exception:
            sr = None
    is_geo = _is_geographic_sr(sr)

    need_shape = is_whh or has_mj
    cur_flds = []
    if need_shape:
        cur_flds.append("SHAPE@")
    if is_whh and not is_geo:
        cur_flds.extend(["SHAPE@AREA", "SHAPE@LENGTH"])
    if has_mj:
        cur_flds.append(mj_name)
        if bsm_name:
            cur_flds.append(bsm_name)

    idx_geom = 0 if need_shape else None
    idx_area = (1 if need_shape else 0) if (is_whh and not is_geo) else None
    idx_len = (idx_area + 1) if (is_whh and not is_geo) else None
    idx_mj = (cur_flds.index(mj_name)) if has_mj else None
    idx_bsm = (cur_flds.index(bsm_name)) if (has_mj and bsm_name) else None

    cnt_lt200 = cnt_lt1 = cnt_narrow = 0
    bad_curve = 0
    mj_bad = 0
    mj_total = 0
    mj_null = 0
    worst = (0.0, None, None, None)

    with arcpy.da.SearchCursor(full, cur_flds) as cur:
        for row in cur:
            geom = row[idx_geom] if idx_geom is not None else None
            if is_whh:
                if is_geo:
                    area = _geom_area_m2(geom, True) if geom is not None else None
                    length = _geom_length_m(geom, True) if geom is not None else None
                else:
                    area = row[idx_area]
                    length = row[idx_len]
                if area is not None and length is not None:
                    if area < SLIVER_AREA:
                        cnt_lt200 += 1
                    if area < SLIVER_TINY:
                        cnt_lt1 += 1
                    if length > 0 and (area / length) < SLIVER_RATIO:
                        cnt_narrow += 1
                if geom is not None and getattr(geom, "hasCurves", False):
                    bad_curve += 1
            if has_mj:
                attr_a = row[idx_mj]
                bsm = row[idx_bsm] if idx_bsm is not None else None
                mj_total += 1
                if attr_a is None:
                    mj_null += 1
                else:
                    try:
                        attr_f = float(attr_a)
                    except Exception:
                        attr_f = None
                    if attr_f is not None and geom is not None:
                        geod = _geodesic_area_rounded(geom)
                        if geod is not None:
                            diff = abs(geod - attr_f)
                            denom = max(abs(geod), 1e-9)
                            rel = diff / denom
                            if diff > AREA_ABS_TOL and rel > AREA_REL_TOL:
                                mj_bad += 1
                                if rel > worst[0]:
                                    worst = (rel, geod, attr_f, bsm)

    if is_whh:
        issues = []
        if cnt_lt200: issues.append(f"<{SLIVER_AREA:g}㎡={cnt_lt200}")
        if cnt_lt1: issues.append(f"<{SLIVER_TINY:g}㎡={cnt_lt1}")
        if cnt_narrow: issues.append(f"狭长(面积/周长<{SLIVER_RATIO:g})={cnt_narrow}")
        if issues:
            rep.append((fc, "碎面", "❌", "；".join(issues), "ERR"))
        else:
            rep.append((fc, "碎面", "✅", f"无 <{SLIVER_AREA:g}㎡/<{SLIVER_TINY:g}㎡/狭长 图斑", "OK"))

    if has_mj:
        if mj_bad == 0:
            extra = f"（另 {mj_null} 要素 MJ 空）" if mj_null else ""
            rep.append((fc, "图数一致(MJ椭球)", "✅",
                        f"{mj_total} 要素 椭球面积≈属性MJ{extra}", "OK"))
        else:
            msg = (f"{mj_bad} 要素 椭球面积≠属性MJ"
                   f"(绝对差>{AREA_ABS_TOL}㎡ 且 相对差>{AREA_REL_TOL*100:.1f}%)")
            if worst[1] is not None:
                bsm_tag = f" BSM={worst[3]}" if worst[3] is not None else ""
                msg += (f"；最差{bsm_tag}: 椭球={worst[1]:.2f} 属性={worst[2]:.2f} "
                        f"差={abs(worst[1]-worst[2]):.2f} ({worst[0]*100:.2f}%)")
            rep.append((fc, "图数一致(MJ椭球)", "❌", msg, "ERR"))

    if is_whh:
        if bad_curve:
            rep.append((fc, "非简单几何", "❌", f"含曲线/弧段要素 {bad_curve} 个", "ERR"))
        else:
            rep.append((fc, "非简单几何", "✅", "无曲线/弧段（全部直线段）", "OK"))


# ============ 7.5 生态红线小图斑数量 ============
def check_redline_slivers(gdb, rep):
    """生态红线小图斑数量检查（规程表14"维护后面积小于1平方公里的生态保护红线图斑数量不增加"）。

    WHQ/WHH 的 STBHHX 各统计 <1km² 图斑数，WHH > WHQ 报错。缺层报 WARN 跳过。
    """
    whq_fc = "WHQ" + REDLINE_BASE
    whh_fc = "WHH" + REDLINE_BASE
    whq_full = os.path.join(gdb, whq_fc)
    whh_full = os.path.join(gdb, whh_fc)
    if not arcpy.Exists(whq_full) or not arcpy.Exists(whh_full):
        rep.append(("(生态红线)", "红线小图斑", "⚠️ ",
                    f"缺少维护前/后生态红线图层（{whq_fc}/{whh_fc}），跳过（县级成果可不含生态红线）", "WARN"))
        return

    def count_small(full):
        is_geo = _is_geographic_sr(arcpy.Describe(full).spatialReference)
        n = 0
        if is_geo:
            with arcpy.da.SearchCursor(full, ["SHAPE@"]) as cur:
                for (g,) in cur:
                    if g is not None and _geom_area_m2(g, True) < REDLINE_AREA:
                        n += 1
        else:
            with arcpy.da.SearchCursor(full, ["SHAPE@AREA"]) as cur:
                for (a,) in cur:
                    if a is not None and a < REDLINE_AREA:
                        n += 1
        return n

    n_q = count_small(whq_full)
    n_h = count_small(whh_full)
    msg = f"<{REDLINE_AREA / 1_000_000.0:g}km²图斑: 维护前={n_q} 维护后={n_h}"
    if n_h > n_q:
        rep.append((whh_fc, "红线小图斑", "❌", f"{msg}（维护后增多 {n_h - n_q} 个，违反规程）", "ERR"))
    else:
        rep.append((whh_fc, "红线小图斑", "✅", f"{msg}（未增加）", "OK"))


# ============ 6. 图数一致性（MJ = 椭球面积） ============
def _geodesic_area_rounded(geom):
    """求椭球面积（m²），round 到 2 位 —— 与规程公式 round(!shape.geodesicarea!,2) 同口径。

    关键（实测 Pro 3.4，CGCS2000/Gauss-Kruger PCS 数据）：
      - getArea("GEODESIC","METERS") 在 PCS 几何上可用（内部自动转 GCS），无需 projectAs。
      - units 参数必须用 "METERS"（或 "SquareMeters"），"SQUARE_METERS" 会 ValueError。
        注意：与 CalculateGeometryAttributes 的 area_unit="SQUARE_METERS" 规范相反，勿混。
      - geom.area 是平面投影面积，系统性偏大（汉川约 +0.007%），不能用于比对 MJ。
      - 属性 MJ 由 round(!shape.geodesicarea!,2) 或 CalculateGeometryAttributes AREA_GEODESIC
        生成，故比对前必须同口径 round 到 2 位。
    """
    try:
        return round(geom.getArea("GEODESIC", "METERS"), 2)
    except Exception:
        return None


def check_mj_geodesic(gdb, fc, rep):
    """属性 MJ vs 椭球面积 round(!shape.geodesicarea!,2)。

    规程"图数一致性"仅针对面层（点/线无图形面积概念）。
    阈值用 AREA_ABS_TOL(1㎡) / AREA_REL_TOL(0.5%)——宽松一档以容忍椭球面积算法的微小口径差
    （getArea 与 CalculateGeometryAttributes 的 AREA_GEODESIC 有 0.01~0.04㎡ 差异），
    真正严重的图数错误都能抓到：① 手工填错几个数量级；② 几何碎面/自相交使椭球面积偏离。
    修复用 --fix-mj（CalculateGeometryAttributes AREA_GEODESIC，即属性 MJ 的原始生成口径）。
    """
    full = os.path.join(gdb, fc)
    if arcpy.Describe(full).shapeType != "Polygon":
        return
    flds = list_fields_safe(fc)
    if "MJ" not in flds:
        return
    mj_name = flds["MJ"]
    bad = 0
    total = 0
    mj_null = 0
    worst = (0.0, None, None, None)  # (rel, geod, attr, BSM)
    bsm_name = flds.get("BSM")
    with arcpy.da.SearchCursor(full, ["SHAPE@", mj_name] + ([bsm_name] if bsm_name else [])) as cur:
        for row in cur:
            geom, attr_a = row[0], row[1]
            bsm = row[2] if bsm_name else None
            total += 1
            if attr_a is None:
                mj_null += 1
                continue
            try:
                attr_f = float(attr_a)
            except Exception:
                continue
            if geom is None:
                continue
            geod = _geodesic_area_rounded(geom)
            if geod is None:
                continue
            diff = abs(geod - attr_f)
            denom = max(abs(geod), 1e-9)
            rel = diff / denom
            if diff > AREA_ABS_TOL and rel > AREA_REL_TOL:
                bad += 1
                if rel > worst[0]:
                    worst = (rel, geod, attr_f, bsm)
    if bad == 0:
        extra = f"（另 {mj_null} 要素 MJ 空）" if mj_null else ""
        rep.append((fc, "图数一致(MJ椭球)", "✅",
                    f"{total} 要素 椭球面积≈属性MJ{extra}", "OK"))
    else:
        msg = (f"{bad} 要素 椭球面积≠属性MJ"
               f"(绝对差>{AREA_ABS_TOL}㎡ 且 相对差>{AREA_REL_TOL*100:.1f}%)")
        if worst[1] is not None:
            bsm_tag = f" BSM={worst[3]}" if worst[3] is not None else ""
            msg += (f"；最差{bsm_tag}: 椭球={worst[1]:.2f} 属性={worst[2]:.2f} "
                    f"差={abs(worst[1]-worst[2]):.2f} ({worst[0]*100:.2f}%)")
        rep.append((fc, "图数一致(MJ椭球)", "❌", msg, "ERR"))


def fix_mj_geodesic(gdb, fc, full=None):
    """用 CalculateGeometryAttributes 把 MJ 重算为椭球面积（即属性 MJ 的原始生成口径）。

    等价 CalculateField("round(!shape.geodesicarea!,2)")，工具版批量更快。
    用 AREA_GEODESIC（椭球面积）；勿用 AREA（平面投影面积，会偏大）。
    仅对面层有 MJ 字段者生效。返回是否实际重算。
    """
    full = full or os.path.join(gdb, fc)
    if arcpy.Describe(full).shapeType != "Polygon":
        return False
    flds = list_fields_safe(full)
    if "MJ" not in flds:
        return False
    mj_name = flds["MJ"]
    arcpy.management.CalculateGeometryAttributes(full, [[mj_name, "AREA_GEODESIC"]])
    return True


# ============ 7. 三线不重叠 ============
def check_three_lines(gdb, rep, tmp_gdb, skip_slow):
    """WHHYJJBNT / WHHSTBHHX / WHHCZKFBJ 两两求交，重叠面积<1㎡ 视为通过。"""
    if skip_slow:
        return
    present = {}
    for bn in THREE_LINE_BASES:
        fc = "WHH" + bn
        full = os.path.join(gdb, fc)
        if arcpy.Exists(full):
            present[bn] = full
    missing = [b for b in THREE_LINE_BASES if b not in present]
    if missing:
        rep.append(("(三线)", "三线不重叠", "⚠️ ",
                    f"未找到维护后图层: {','.join('WHH'+b for b in missing)}（县级成果可不含生态红线，跳过该线对比）", "WARN"))
    names = list(present.keys())
    if len(names) < 2:
        rep.append(("(三线)", "三线不重叠", "⚠️ ", f"仅 {len(names)} 线存在，无法做不重叠对比", "WARN"))
        return
    all_ok = True
    details = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            out = os.path.join(tmp_gdb, f"tl_{a}_{b}")
            if arcpy.Exists(out):
                arcpy.management.Delete(out)
            try:
                # join_attributes 合法值：ALL/NONE/NO_FID/ONLY_FID（Pro3.4 实测接受 NO_FID/ONLY_FID/ALL）
                # 用 NO_FID：不输出 FID 字段，保留必要的几何属性，避免 NONE 在某些版本的歧义
                arcpy.analysis.Intersect([present[a], present[b]], out, "NO_FID", "", "INPUT")
                cnt = int(arcpy.GetCount_management(out).getOutput(0))
                area = _sum_fc_area_m2(out) if cnt > 0 else 0.0
            except Exception as e:
                rep.append(("(三线)", f"{a}∩{b}", "⚠️ ", f"求交失败: {e}", "WARN"))
                all_ok = False
                continue
            if area < THREE_LINE_TOL:
                details.append(f"{a}∩{b}={area:.3f}㎡")
            else:
                details.append(f"{a}∩{b}={area:.2f}㎡({cnt}处)")
                all_ok = False
    rep.append(("(三线)", "三线不重叠", "✅" if all_ok else "❌", "；".join(details), "OK" if all_ok else "ERR"))


# ============ 8. 维护前后面积守恒 ============
def check_area_conservation(gdb, rep):
    """对每个有 WHQ/WHH/WHC 三态的层，验证：
        ΣMJ(WHH) ≈ ΣMJ(WHQ) − ΣSHAPE@AREA(WHC中WHLX=1调出) + ΣSHAPE@AREA(WHC中WHLX=3调入)

    关键经验（汉川数据验证）：
      - WHC 层 BSM 与 WHQ/WHH 不对应（维护层独立编号），不能按 BSM 求和。
      - WHC 层无 MJ 字段（表7维护层规程不要求 MJ），面积需用几何 SHAPE@AREA。
      - WHC 层是"维护操作清单"，每条记录的几何即为被操作的图斑几何：
        WHLX=3 调入 → 该几何是新划入图斑；WHLX=1 调出 → 该几何是被移除图斑。
      - 属性变更(WHLX=2) 不改位置/面积，不计入。
      - 公式是规程"维护前擦除调出+调入=维护后"的面积近似（非几何运算，容差 0.5%）。
    无 WHC 层（如 DLCZJSYD 整体调入、维护未细化）→ 公式无意义，跳过。
    """
    arcpy.env.workspace = gdb
    whh = {fc[3:] for fc in arcpy.ListFeatureClasses() if fc.startswith("WHH")}
    whq = {fc[3:] for fc in arcpy.ListFeatureClasses() if fc.startswith("WHQ")}
    whc = {fc[3:] for fc in arcpy.ListFeatureClasses() if fc.startswith("WHC")}
    pairs = sorted(whh & whq)
    for bn in pairs:
        whh_fc = "WHH" + bn
        whq_fc = "WHQ" + bn
        whc_fc = "WHC" + bn
        flds_h = list_fields_safe(whh_fc)
        flds_q = list_fields_safe(whq_fc)
        if "MJ" not in flds_h or "MJ" not in flds_q:
            continue
        # 无 WHC 层 → 跳过
        if bn not in whc or not arcpy.Exists(os.path.join(gdb, whc_fc)):
            rep.append((whh_fc + "↔" + whq_fc, "面积守恒", "—",
                        f"无 WHC 层（{whc_fc}），维护前后非调入调出关系，跳过守恒校验", "SKIP"))
            continue
        mj_h = flds_h["MJ"]
        mj_q = flds_q["MJ"]

        def sum_mj(fc, mj_name):
            s = 0.0
            with arcpy.da.SearchCursor(os.path.join(gdb, fc), [mj_name]) as cur:
                for (v,) in cur:
                    if v is not None:
                        try: s += float(v)
                        except Exception: pass
            return s

        area_h = sum_mj(whh_fc, mj_h)
        area_q = sum_mj(whq_fc, mj_q)
        # 调入/调出面积：用 WHC 几何面积（WHLX=1 调出 / WHLX=3 调入）
        area_in = 0.0
        area_out = 0.0
        flds_c = list_fields_safe(whc_fc)
        if "WHLX" in flds_c:
            whlx_n = flds_c["WHLX"]
            whc_full = os.path.join(gdb, whc_fc)
            is_geo_c = _is_geographic_sr(arcpy.Describe(whc_full).spatialReference)
            geom_tok = "SHAPE@" if is_geo_c else "SHAPE@AREA"
            with arcpy.da.SearchCursor(whc_full, [whlx_n, geom_tok]) as cur:
                for lx, val in cur:
                    if val is None:
                        continue
                    geo_a = _geom_area_m2(val, True) if is_geo_c else float(val)
                    s = str(lx).strip()
                    if s == WHLX_IN: area_in += geo_a
                    elif s == WHLX_OUT: area_out += geo_a
            whc_note = f"WHC几何:调入={area_in:.1f}㎡ 调出={area_out:.1f}㎡"
        else:
            whc_note = "WHC无WHLX字段,无法分离调入调出"
        expected = area_q - area_out + area_in
        actual = area_h
        diff = abs(actual - expected)
        denom = max(abs(expected), 1.0)
        rel = diff / denom
        ok = rel <= AREA_REL_TOL
        tag = "✅" if ok else "❌"
        msg = (f"维护后={actual:.1f} 期望={expected:.1f}(前{area_q:.1f}-调出{area_out:.1f}+调入{area_in:.1f}) "
               f"差={diff:.1f}({rel*100:.2f}%) [{whc_note}]")
        rep.append((whh_fc + "↔" + whq_fc, "面积守恒", tag, msg, "OK" if ok else "ERR"))


# ============ 8. 基础库几何一致性（检查9/10/11） ============
def find_base_fc(base_name, base_fcs, user_map=None):
    """主库 base 名 → 基础库图层名。通用规则优先，用户人工映射最优先。"""
    if user_map and base_name in user_map:
        return user_map[base_name]
    if base_name in base_fcs:
        return base_name
    if base_name.startswith("ZXQ") and "Z" + base_name in base_fcs:
        return "Z" + base_name
    if base_name == "YJJBNT" and "YJJBNTBHHX" in base_fcs:
        return "YJJBNTBHHX"
    return None


def check_base_consistency(gdb, base_gdb, rep, tmp_gdb, user_map=None):
    """基础库几何一致性（规程表14 业务符合性）。

    检查9: 调出/属性变更(WHLX∈{1,2})应∈基础库 → WHC Erase 基础库 → 残留
    检查10: 调入(WHLX=3)应∉基础库 → WHC ∩ 基础库 → 交面积
    检查11: 维护前(WHQ)压占范围与基础库一致 → WHQ Erase 基础库 → 残留
    分档（0 容差）：残留/交叠=0 → OK；0<面积≤1㎡ → WARN；>1㎡ → ERR。
    """
    fc_map = list_all_fcs(gdb)
    fcs_all = sorted(fc_map.keys())
    whc = sorted(fc for fc in fcs_all if fc.startswith("WHC") and arcpy.Describe(fc_map[fc]).shapeType == "Polygon")
    whq = sorted(fc for fc in fcs_all if fc.startswith("WHQ") and arcpy.Describe(fc_map[fc]).shapeType == "Polygon")
    if not whc and not whq:
        rep.append(("(基础库)", "基础库一致性", "—", "无 WHC/WHQ 面层，跳过", "SKIP"))
        return
    base_fcs = list_all_fcs(base_gdb)  # {图层名: 完整路径}
    base_names = set(base_fcs.keys())
    # list_all_fcs 内部切换 workspace 到基础库，这里还原回主库（后续 list_fields_safe 用相对图层名）
    arcpy.env.workspace = gdb
    unmatched = []

    def erase_residual(src_full, base_full):
        """Erase 后残留面积总和与要素数。返回 (面积, 要素数) 或 (None, 0)。"""
        out = os.path.join(tmp_gdb, "er_tmp")
        if arcpy.Exists(out):
            arcpy.management.Delete(out)
        try:
            # 注: Pro 3.4 Erase 签名只有 (in_features, erase_features, out, {cluster_tolerance})，
            # 无 preserve_attributes 参数（误传第5参 "INPUT" 会 TypeError）
            arcpy.analysis.Erase(src_full, base_full, out)
        except Exception:
            return None, 0
        if not arcpy.Exists(out):
            return 0.0, 0
        cnt = int(arcpy.GetCount_management(out).getOutput(0))
        area = _sum_fc_area_m2(out) if cnt > 0 else 0.0
        return area, cnt

    def intersect_area(src_full, base_full):
        """Intersect 交面积总和与要素数。返回 (面积, 要素数)。"""
        out = os.path.join(tmp_gdb, "in_tmp")
        if arcpy.Exists(out):
            arcpy.management.Delete(out)
        try:
            arcpy.analysis.Intersect([src_full, base_full], out, "NO_FID", "", "INPUT")
        except Exception:
            return None, 0
        if not arcpy.Exists(out):
            return 0.0, 0
        cnt = int(arcpy.GetCount_management(out).getOutput(0))
        area = _sum_fc_area_m2(out) if cnt > 0 else 0.0
        return area, cnt

    def report(check_label, fc, base_fc, area, cnt):
        if area is None:
            rep.append((fc, check_label, "⚠️ ", f"与基础库[{base_fc}]几何运算失败", "WARN"))
        elif area <= 1e-6:
            rep.append((fc, check_label, "✅",
                        f"与基础库[{base_fc}]一致（残留/交叠{area:.3f}㎡）", "OK"))
        elif area <= AREA_ABS_TOL:
            rep.append((fc, check_label, "⚠️ ",
                        f"与基础库[{base_fc}]轻微不一致（{area:.2f}㎡，{cnt}处，≤1㎡）", "WARN"))
        else:
            rep.append((fc, check_label, "❌",
                        f"与基础库[{base_fc}]不一致（{area:.2f}㎡，{cnt}处）", "ERR"))

    # 检查9/10：WHC 层（按 WHLX 过滤；where_clause 直接建图层，0 要素时不 CopyFeatures）
    for fc in whc:
        full = fc_map[fc]
        bn = base_name(fc)
        base_fc = find_base_fc(bn, base_names, user_map)
        if base_fc is None:
            unmatched.append((fc, bn))
            continue
        base_full = base_fcs[base_fc]
        flds = list_fields_safe(full)
        if "WHLX" not in flds:
            rep.append((fc, "基础库一致性", "—", "WHC 无 WHLX 字段，跳过", "SKIP"))
            continue
        whlx_n = flds["WHLX"]
        out9 = os.path.join(tmp_gdb, "sel9")
        out10 = os.path.join(tmp_gdb, "sel10")
        ly9 = "ly_sel9"
        ly10 = "ly_sel10"
        for p in (out9, out10, ly9, ly10):
            if arcpy.Exists(p):
                arcpy.management.Delete(p)
        try:
            arcpy.management.MakeFeatureLayer(full, ly9, f"{whlx_n} IN ('1','2')")
            if int(arcpy.GetCount_management(ly9).getOutput(0)) > 0:
                arcpy.management.CopyFeatures(ly9, out9)
                area9, cnt9 = erase_residual(out9, base_full)
                report("基础库一致性-调出属性变更∈基础库", fc, base_fc, area9, cnt9)
            else:
                rep.append((fc, "基础库一致性-调出属性变更∈基础库", "—", "WHLX∈{1,2} 无要素", "SKIP"))

            arcpy.management.MakeFeatureLayer(full, ly10, f"{whlx_n} = '3'")
            if int(arcpy.GetCount_management(ly10).getOutput(0)) > 0:
                arcpy.management.CopyFeatures(ly10, out10)
                area10, cnt10 = intersect_area(out10, base_full)
                report("基础库一致性-调入∉基础库", fc, base_fc, area10, cnt10)
            else:
                rep.append((fc, "基础库一致性-调入∉基础库", "—", "WHLX=3 无要素", "SKIP"))
        finally:
            for p in (ly9, ly10, out9, out10):
                if arcpy.Exists(p):
                    try: arcpy.management.Delete(p)
                    except Exception: pass

    # 检查11：WHQ 层（全量）
    for fc in whq:
        full = fc_map[fc]
        bn = base_name(fc)
        base_fc = find_base_fc(bn, base_names, user_map)
        if base_fc is None:
            unmatched.append((fc, bn))
            continue
        base_full = base_fcs[base_fc]
        area11, cnt11 = erase_residual(full, base_full)
        report("基础库一致性-维护前压占一致", fc, base_fc, area11, cnt11)

    if unmatched:
        rep.append(("(基础库)", "基础库一致性", "⚠️ ",
                    "基础库未匹配图层: " + ", ".join(f"{fc}({bn})" for fc, bn in unmatched) +
                    "；可用 --base-map 'base名:基础库图层名,...' 提供映射后复检", "WARN"))


# ============ 主流程 ============
def audit_one(gdb, rep, tmp_gdb, skip_slow, base_gdb=None, user_map=None):
    print("=" * 78)
    print(f"拓扑/图数审查: {os.path.basename(gdb)}")
    print("=" * 78)
    if not arcpy.Exists(gdb):
        print("  [GDB无法打开]")
        return
    fc_map = list_all_fcs(gdb)
    for fc in sorted(fc_map.keys()):
        full = fc_map[fc]
        desc = arcpy.Describe(full)
        shape = desc.shapeType
        sr = desc.spatialReference
        print(f"\n[{fc}]  几何={shape}")
        # 1. 坐标系（复用 Describe）
        check_sr(gdb, fc, rep, full=full, desc=desc)
        # 2/3/4.5 几何质量 + 合并面层重叠/缝隙单拓扑检查
        is_seamless = (shape == "Polygon" and fc.upper().startswith("WHH")
                       and base_name(fc).upper() in SEAMLESS_BASES)
        check_geometry_table(gdb, fc, tmp_gdb, rep, skip_slow,
                             full=full, shape=shape, sr=sr, include_gaps=is_seamless)
        if skip_slow and is_seamless:
            # 即使 --skip-slow 跳过重叠，若独立需缝隙可由单拓扑处理；默认与历史行为一致仍执行缝隙检查
            check_gaps(gdb, fc, tmp_gdb, rep, full=full)
        # 4/5/6/6.5 碎面/图数一致/非简单几何（面层单游标合并扫描；线层走碎线检查）
        if shape == "Polygon":
            check_polygon_geometry_metrics_single_pass(full, fc, rep, sr=sr)
        elif shape == "Polyline":
            check_slivers(gdb, fc, rep, full=full)
    # 7. 三线不重叠（库级）
    print("\n[(三线) 维护后 YJJBNT/STBHHX/CZKFBJ 不重叠]")
    check_three_lines(gdb, rep, tmp_gdb, skip_slow)
    # 7.5 生态红线小图斑数量（库级）
    check_redline_slivers(gdb, rep)
    # 8. 基础库几何一致性（库级，需 --base；WHLX 过滤 1/2=调出属性变更 3=调入）
    if base_gdb:
        check_base_consistency(gdb, base_gdb, rep, tmp_gdb, user_map)
    else:
        rep.append(("(基础库)", "基础库一致性", "—",
                    "未提供 --base 基础库路径，检查9/10/11（调出/调入/维护前与基础库一致性）跳过", "SKIP"))
    # 注：维护前后面积守恒暂不自动检查（WHC 几何与 WHQ/WHH 重叠，无法机械套用
    # "前-调出+调入=后" 公式），由人工按业务核对。


def render(rep):
    """按图层分组打印，并统计。"""
    by_layer = defaultdict(list)
    for r in rep:
        by_layer[r[0]].append(r)
    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    e = sum(1 for r in rep if r[4] == "ERR")
    w = sum(1 for r in rep if r[4] == "WARN")
    ok = sum(1 for r in rep if r[4] == "OK")
    sk = sum(1 for r in rep if r[4] == "SKIP")
    print(f"通过(OK): {ok}  错误(ERR): {e}  警告(WARN): {w}  跳过(SKIP): {sk}")
    if e:
        print("\n--- 错误明细 ---")
        for layer, item, tag, msg, sev in rep:
            if sev == "ERR":
                print(f"  {tag} [{layer}] {item}: {msg}")
    if w:
        print("\n--- 警告明细 ---")
        for layer, item, tag, msg, sev in rep:
            if sev == "WARN":
                print(f"  {tag} [{layer}] {item}: {msg}")
    if sk:
        print("\n--- 跳过明细 ---")
        for layer, item, tag, msg, sev in rep:
            if sev == "SKIP":
                print(f"  {tag} [{layer}] {item}: {msg}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="GDB 空间图形/拓扑/图数一致性审查")
    p.add_argument("--gdb", action="append", required=True, help="GDB路径（可多次）")
    p.add_argument("--out", help="输出到文件")
    p.add_argument("--skip-slow", action="store_true", help="跳过耗时项（面层重叠/三线求交）")
    p.add_argument("--base", help="基础库GDB路径（检查9/10/11 基础库几何一致性用，可选）")
    p.add_argument("--base-map", help="基础库图层人工映射，格式 'base名:基础库图层名,...'（未匹配图层的兜底，可选）")
    p.add_argument("--fix-mj", action="store_true",
                   help="修复模式：把所有面层 MJ 重算为椭球面积 AREA_GEODESIC（改库，先备份）")
    # 8 项审查阈值均可按项目/地方规程通过命令行覆盖（缺省保留国家/通用基线值）
    p.add_argument("--area-rel-tol", type=float, default=AREA_REL_TOL,
                   help=f"图数/面积相对差容差（默认 {AREA_REL_TOL}）")
    p.add_argument("--area-abs-tol", type=float, default=AREA_ABS_TOL,
                   help=f"图数/重叠/缝隙面积绝对容差 ㎡（默认 {AREA_ABS_TOL}）")
    p.add_argument("--three-line-tol", type=float, default=THREE_LINE_TOL,
                   help=f"三线重叠面积容差 ㎡（默认 {THREE_LINE_TOL}）")
    p.add_argument("--sliver-area", type=float, default=SLIVER_AREA,
                   help=f"碎面面积阈值 ㎡（默认 {SLIVER_AREA}）")
    p.add_argument("--sliver-tiny", type=float, default=SLIVER_TINY,
                   help=f"极碎面面积阈值 ㎡（默认 {SLIVER_TINY}）")
    p.add_argument("--sliver-ratio", type=float, default=SLIVER_RATIO,
                   help=f"狭长面 面积/周长 阈值（默认 {SLIVER_RATIO}）")
    p.add_argument("--short-line", type=float, default=SHORT_LINE,
                   help=f"碎线长度阈值 m（默认 {SHORT_LINE}）")
    p.add_argument("--redline-area", type=float, default=REDLINE_AREA,
                   help=f"生态红线小图斑面积阈值 ㎡（默认 {REDLINE_AREA}）")
    args = p.parse_args()

    AREA_REL_TOL = args.area_rel_tol
    AREA_ABS_TOL = args.area_abs_tol
    THREE_LINE_TOL = args.three_line_tol
    SLIVER_AREA = args.sliver_area
    SLIVER_TINY = args.sliver_tiny
    SLIVER_RATIO = args.sliver_ratio
    SHORT_LINE = args.short_line
    REDLINE_AREA = args.redline_area

    missing_gdbs = [g for g in args.gdb if not arcpy.Exists(g)]
    if missing_gdbs:
        print(f"[ERR] GDB 不存在或无法打开: {missing_gdbs}", file=sys.stderr)
        sys.exit(2)
    if args.base and not arcpy.Exists(args.base):
        print(f"[ERR] 基础库 --base 不存在或无法打开: {args.base}", file=sys.stderr)
        sys.exit(2)

    user_map = {}
    if args.base_map:
        for pair in args.base_map.split(","):
            if ":" in pair:
                k, v = pair.split(":", 1)
                user_map[k.strip()] = v.strip()

    def _run():
        # 修复模式：只重算 MJ（即属性 MJ 的原始生成口径），不做拓扑审查
        if args.fix_mj:
            print("=" * 78)
            print("MJ 椭球面积重算修复（CalculateGeometryAttributes AREA_GEODESIC）")
            print("=" * 78)
            for g in args.gdb:
                if not arcpy.Exists(g):
                    print(f"  [GDB无法打开] {g}")
                    continue
                print(f"\n[{os.path.basename(g)}]")
                fc_map = list_all_fcs(g)
                for fc in sorted(fc_map.keys()):
                    try:
                        if fix_mj_geodesic(g, fc, full=fc_map[fc]):
                            print(f"  ✅ {fc}: MJ 重算为椭球面积")
                    except Exception as e:
                        print(f"  ❌ {fc}: {e}")
            print("\n修复完成。请重跑 audit_topology.py 复审。")
            return

        # 临时 GDB（放在系统临时目录下，跑完删除）
        tmp_gdb = os.path.join(tempfile.gettempdir(), f"_topo_audit_tmp_{os.getpid()}.gdb")
        if not arcpy.Exists(tmp_gdb):
            arcpy.management.CreateFileGDB(os.path.dirname(tmp_gdb), os.path.basename(tmp_gdb))

        rep = []
        try:
            for g in args.gdb:
                audit_one(g, rep, tmp_gdb, args.skip_slow, args.base, user_map)
            render(rep)
        finally:
            try:
                if arcpy.Exists(tmp_gdb):
                    arcpy.management.Delete(tmp_gdb)
            except Exception:
                pass

    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as out_f, contextlib.redirect_stdout(out_f):
            _run()
    else:
        _run()
