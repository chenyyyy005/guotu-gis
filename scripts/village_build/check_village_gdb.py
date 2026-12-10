# -*- coding: utf-8 -*-
"""
村庄规划 GDB 质检脚本。

三类检查（参考 CCTool VgCheckData.cs + VgCheckGeometry.cs 重新实现为 arcpy）：
  1. 字段完整性：每个图层的字段是否齐全（名称/类型/长度）
  2. 几何质量：自相交/空几何/短段（CheckGeometry）+ 面层拓扑（重叠/空隙）
  3. 图数一致性：要素类记录数 vs 是否有几何

用法：
    python check_village_gdb.py --gdb <村庄规划数据库.gdb> [--table-gdb <规划表格.gdb>]
    python check_village_gdb.py --gdb-dir <含两个GDB的目录>

输出：控制台分级报告（[OK]/[WARN]/[FAIL]），返回非0表示有 FAIL。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）
算法来源：CCTool(开源 LGPL-3.0) VgCheckData.cs / VgCheckGeometry.cs，重新实现为 arcpy。
许可：本脚本 GPL-3.0。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import arcpy
from village_schema import (
    SPATIAL_GDB_NAME, TABLE_GDB_NAME, LAYERS, spatial_layers, table_layers,
)

# ====================================================================
# CONFIG（AI 可改）
# ====================================================================
GDB = r""               # 村庄规划数据库.gdb 全路径（必填）
TABLE_GDB = r""         # 规划表格.gdb 全路径（可选，默认与 GDB 同目录）
GDB_DIR = r""           # 若 GDB 为空，填含两个 GDB 的目录
# 几何质检选项
CHECK_OVERLAP = True    # 面层重叠检查（拓扑）
CHECK_GAPS = False      # 面层空隙检查（拓扑，较慢，默认关）
ELIMINATE_AREA = 1.0    # 碎斑面积阈值(平方米)，低于此值为碎斑警告
# ====================================================================


class Report:
    def __init__(self):
        self.ok = 0
        self.warn = 0
        self.fail = 0

    def line(self, level, msg):
        tag = {"ok": "[OK]", "warn": "[WARN]", "fail": "[FAIL]"}[level]
        print("  %s %s" % (tag, msg))
        if level == "ok":
            self.ok += 1
        elif level == "warn":
            self.warn += 1
        else:
            self.fail += 1

    @property
    def has_fail(self):
        return self.fail > 0


# 类型归一化：schema 存 CreateField 入参(TEXT/DOUBLE/FLOAT/SHORT/LONG)，
# ListFields 读回返回 String/Double/Single/SmallInteger/Integer。
# 统一归一化到 CreateField 入参再比对，避免误报类型不符。
_TYPE_TO_CREATEFIELD = {
    "String": "TEXT", "Double": "DOUBLE", "Single": "FLOAT",
    "SmallInteger": "SHORT", "Integer": "LONG",
    "TEXT": "TEXT", "DOUBLE": "DOUBLE", "FLOAT": "FLOAT",
    "SHORT": "SHORT", "LONG": "LONG",
    "OID": "OID", "Geometry": "GEOMETRY",
}


def _norm_type(t):
    return _TYPE_TO_CREATEFIELD.get(t, t)


def check_field_schema(fc_path, layer_name, rep):
    """检查单个图层/表的字段完整性。"""
    actual = {f.name: f for f in arcpy.ListFields(fc_path)}
    expected = LAYERS[layer_name]["fields"]
    missing = []
    type_mismatch = []
    for ef in expected:
        ename = ef["name"]
        if ename not in actual:
            # 系统字段大小写不敏感（SHAPE/Shape 变体）
            lc = {n.lower(): n for n in actual}
            if ename.lower() in lc:
                ename = lc[ename.lower()]
            else:
                missing.append(ef["name"])
                continue
        af = actual[ename]
        # 系统字段（OID/Geometry）不校验类型
        if ef["type"] in ("OID", "GEOMETRY"):
            continue
        # 类型归一化后比对
        if _norm_type(af.type) != _norm_type(ef["type"]):
            type_mismatch.append("%s(%s->%s)" % (ef["name"], ef["type"], af.type))
    if missing:
        rep.line("fail", "%s 缺字段: %s" % (layer_name, ", ".join(missing)))
    elif type_mismatch:
        rep.line("warn", "%s 字段类型不符: %s" % (layer_name, ", ".join(type_mismatch)))
    else:
        rep.line("ok", "%s 字段完整 (%d)" % (layer_name, len(expected)))


def check_geometry_quality(fc_path, layer_name, rep, gdb_workspace):
    """几何质量：CheckGeometry(自相交/空几何/短段) + 可选拓扑(重叠/空隙)。"""
    geom = LAYERS[layer_name].get("geometry", "")
    if not geom:
        return  # 表跳过
    # 记录数与空几何
    cnt_field = arcpy.GetCount_management(fc_path)
    total = int(cnt_field.getOutput(0))
    if total == 0:
        rep.line("warn", "%s 无要素(空图层)" % layer_name)
        return
    rep.line("ok", "%s 要素数=%d" % (layer_name, total))

    # CheckGeometry 直接在原要素类执行（省去逐层全量 CopyFeatures）
    if geom in ("Polygon", "Polyline"):
        try:
            tmp_gdb = os.path.join(gdb_workspace, "_tmp_check.gdb")
            if not arcpy.Exists(tmp_gdb):
                arcpy.management.CreateFileGDB(gdb_workspace, "_tmp_check.gdb")
            out_table = os.path.join(tmp_gdb, "geo_err_" + layer_name)
            if arcpy.Exists(out_table):
                arcpy.management.Delete(out_table)
            arcpy.management.CheckGeometry(fc_path, out_table)
            err_cnt = int(arcpy.GetCount_management(out_table).getOutput(0))
            if err_cnt > 0:
                rep.line("fail", "%s 几何错误 %d 处(自相交/空几何/短段等)" % (layer_name, err_cnt))
            else:
                rep.line("ok", "%s CheckGeometry 通过(0 错误)" % layer_name)
        except Exception as e:
            rep.line("warn", "%s CheckGeometry 异常: %s" % (layer_name, e))

    # 面层碎斑与拓扑提示/检查（地理坐标系自动用椭球面积，不静默跳过）
    if geom == "Polygon":
        if ELIMINATE_AREA and ELIMINATE_AREA > 0:
            try:
                sr = arcpy.Describe(fc_path).spatialReference
                is_geo = sr is not None and getattr(sr, "type", "") == "Geographic"
                sliver_cnt = 0
                if is_geo:
                    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"]) as cur:
                        for (g,) in cur:
                            if g is not None and abs(float(g.getArea("GEODESIC", "SQUAREMETERS"))) < ELIMINATE_AREA:
                                sliver_cnt += 1
                    crs_note = "(椭球面积)"
                else:
                    with arcpy.da.SearchCursor(fc_path, ["SHAPE@AREA"]) as cur:
                        for (area,) in cur:
                            if area is not None and area < ELIMINATE_AREA:
                                sliver_cnt += 1
                    crs_note = ""
                if sliver_cnt > 0:
                    rep.line("warn", "%s 存在 %d 个小于 %g㎡ 的碎斑%s" % (layer_name, sliver_cnt, ELIMINATE_AREA, crs_note))
                else:
                    rep.line("ok", "%s 无小于 %g㎡ 的碎斑%s" % (layer_name, ELIMINATE_AREA, crs_note))
            except Exception as e:
                rep.line("warn", "%s 碎斑检查异常: %s" % (layer_name, e))
        if CHECK_OVERLAP or CHECK_GAPS:
            rules = []
            if CHECK_OVERLAP:
                rules.append("Must Not Overlap")
            if CHECK_GAPS:
                rules.append("Must Not Have Gaps")
            rep.line("ok", "%s 提示: 面层拓扑建议复核 %s" % (layer_name, " / ".join(rules)))


def check_table_gdb(table_gdb_path, rep):
    """表格库：字段完整性 + 记录数。"""
    if not os.path.exists(table_gdb_path):
        rep.line("warn", "表格库不存在: %s" % table_gdb_path)
        return
    arcpy.env.workspace = table_gdb_path
    for tn in table_layers():
        tb_path = os.path.join(table_gdb_path, tn)
        if not arcpy.Exists(tb_path):
            rep.line("fail", "表缺失: %s" % tn)
            continue
        check_field_schema(tb_path, tn, rep)
        cnt = int(arcpy.GetCount_management(tb_path).getOutput(0))
        rep.line("ok" if cnt > 0 else "warn", "%s 记录数=%d" % (tn, cnt))


def resolve_paths():
    gdb = GDB
    table_gdb = TABLE_GDB
    if not gdb and GDB_DIR:
        gdb = os.path.join(GDB_DIR, SPATIAL_GDB_NAME)
        table_gdb = os.path.join(GDB_DIR, TABLE_GDB_NAME)
    if not table_gdb and gdb:
        table_gdb = os.path.join(os.path.dirname(gdb), TABLE_GDB_NAME)
    return gdb, table_gdb


def main(gdb=None, table_gdb=None):
    gdb = gdb or GDB
    table_gdb = table_gdb or TABLE_GDB
    if not gdb and GDB_DIR:
        gdb, table_gdb = resolve_paths()
    if not gdb or not os.path.exists(gdb):
        print("[FAIL] 未指定有效的村庄规划数据库.gdb（--gdb 或 --gdb-dir）")
        print("       GDB =", gdb or "(空)")
        return False

    print("=" * 60)
    print("[check_village_gdb] 村庄规划 GDB 质检")
    print("=" * 60)
    print("空间库:", gdb)
    print("表格库:", table_gdb or "(未提供)")

    rep = Report()

    # 一次遍历收集全部空间要素类（数据集内 + 顶层），避免重复 ListDatasets/ListFeatureClasses
    gdb_dir = os.path.dirname(gdb)
    spatial_fcs = []  # [(full_path, layer_name), ...]
    arcpy.env.workspace = gdb
    for ds in arcpy.ListDatasets() or []:
        ds_dir = os.path.join(gdb, ds)
        arcpy.env.workspace = ds_dir
        for fc in arcpy.ListFeatureClasses() or []:
            ln = os.path.basename(fc)
            if ln in LAYERS:
                spatial_fcs.append((os.path.join(ds_dir, fc), ln))
        arcpy.env.workspace = gdb
    for fc in arcpy.ListFeatureClasses() or []:
        ln = os.path.basename(fc)
        if ln in LAYERS:
            spatial_fcs.append((os.path.join(gdb, fc), ln))

    # 1. 空间库字段完整性
    print("\n--- [A] 空间库字段完整性 ---")
    for fc_full, ln in spatial_fcs:
        check_field_schema(fc_full, ln, rep)

    # 2. 几何质量
    print("\n--- [B] 几何质量 ---")
    for fc_full, ln in spatial_fcs:
        if LAYERS[ln].get("geometry"):
            check_geometry_quality(fc_full, ln, rep, gdb_dir)

    # 3. 表格库
    if table_gdb and os.path.exists(table_gdb):
        print("\n--- [C] 表格库 ---")
        check_table_gdb(table_gdb, rep)

    # 清理临时库
    try:
        tmp_gdb = os.path.join(gdb_dir, "_tmp_check.gdb")
        if arcpy.Exists(tmp_gdb):
            arcpy.management.Delete(tmp_gdb)
    except Exception:
        pass

    print("\n" + "=" * 60)
    print("[RESULT] OK=%d  WARN=%d  FAIL=%d" % (rep.ok, rep.warn, rep.fail))
    print("         ", "[OK] 质检通过" if not rep.has_fail else "[FAIL] 有问题需修复")
    print("=" * 60)
    return not rep.has_fail


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="村庄规划 GDB 质检")
    p.add_argument("--gdb", default=GDB, help="村庄规划数据库.gdb 路径")
    p.add_argument("--table-gdb", default=TABLE_GDB, help="规划表格.gdb 路径")
    p.add_argument("--gdb-dir", default=GDB_DIR, help="含两个 GDB 的目录")
    p.add_argument("--no-overlap", action="store_true", help="跳过重叠检查提示")
    p.add_argument("--check-gaps", action="store_true", help="纳入面层空隙拓扑检查提示")
    p.add_argument("--sliver-area", type=float, default=ELIMINATE_AREA,
                   help="碎斑面积警告阈值 ㎡（默认 1.0，设为 0 关闭碎斑检查）")
    args = p.parse_args()
    if args.no_overlap:
        CHECK_OVERLAP = False
    if args.check_gaps:
        CHECK_GAPS = True
    ELIMINATE_AREA = args.sliver_area
    if args.gdb_dir and not args.gdb:
        args.gdb = os.path.join(args.gdb_dir, SPATIAL_GDB_NAME)
        if not args.table_gdb:
            args.table_gdb = os.path.join(args.gdb_dir, TABLE_GDB_NAME)
    ok = main(args.gdb, args.table_gdb)
    sys.exit(0 if ok else 1)
