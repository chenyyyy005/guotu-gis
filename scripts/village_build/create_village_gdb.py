# -*- coding: utf-8 -*-
"""
创建村庄规划建库空库 GDB（按 schema 建所有要素数据集 + 图层 + 表 + 字段）。

用法（CONFIG 块改参数，或命令行传参）：
    python create_village_gdb.py [--out-dir OUT_DIR] [--srid SRID] [--village-code CODE]

输入：
    --out-dir   输出目录（默认 ./village_output），会在其下创建两个 GDB
    --srid      空间参考的 EPSG/ESRI WKID（默认 4490 = CGCS2000 地理坐标系）
                常用：4490(CGC2000地理) / 4547(CGC2000 3度带 40) / 4527(CGC2000 3度带)
    --village-code 村庄行政区代码（12位，仅用于日志展示，不写库）

输出：
    <out-dir>/村庄规划数据库.gdb   (JJYZQ/JQXZ/MBNGH 三个数据集 + 8 个空要素类)
    <out-dir>/规划表格.gdb          (3 个空独立表)

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）
算法来源：CCTool(开源 LGPL-3.0) Data/Village/村规空库.rar 的字段结构，重新实现为 arcpy。
许可：本脚本 GPL-3.0。
"""
import os
import sys

# 让脚本能在任意 cwd import 同目录的 schema 模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import arcpy
from village_schema import (
    SPATIAL_GDB_NAME, TABLE_GDB_NAME, DATASETS, LAYERS, YSDM,
    spatial_layers, table_layers, get_user_fields,
)

# ====================================================================
# CONFIG（AI 可改此处参数）
# ====================================================================
OUT_DIR = r""  # 必填:输出目录(命令行 --out-dir 传入,或在此填绝对路径)
SR_WKID = 4490  # CGCS2000 地理坐标系；投影坐标系常用 4547/4527
VILLAGE_CODE = ""  # 12 位村行政区代码，仅日志展示
# ====================================================================


def _add_user_fields(fc_path, layer_name):
    """按 schema 批量给图层/表加非系统字段（AddFields 单次提交，失败时逐字段回退）。"""
    user_fields = get_user_fields(layer_name)
    if not user_fields:
        return
    field_defs = [
        [f["name"], f["type"], f["alias"], f["length"] if f["type"] == "TEXT" else None]
        for f in user_fields
    ]
    try:
        arcpy.management.AddFields(fc_path, field_defs)
    except Exception:
        for f in user_fields:
            arcpy.AddField_management(
                fc_path,
                f["name"],
                f["type"],
                field_length=f["length"] if f["type"] == "TEXT" else None,
                field_alias=f["alias"],
                field_is_nullable="NULLABLE",
            )


def create_spatial_gdb(out_dir, sr):
    gdb_path = os.path.join(out_dir, SPATIAL_GDB_NAME)
    print("[1/4] 创建空间库:", gdb_path)
    arcpy.management.CreateFileGDB(out_dir, SPATIAL_GDB_NAME)

    # 按数据集分组创建要素数据集
    ds_created = set()
    for ln in spatial_layers():
        info = LAYERS[ln]
        ds_name = info["dataset"]
        if ds_name not in ds_created:
            ds_path = os.path.join(gdb_path, ds_name)
            print("  [数据集]", ds_name, "->", DATASETS.get(ds_name, ""))
            arcpy.management.CreateFeatureDataset(gdb_path, ds_name, sr)
            ds_created.add(ds_name)

    # 在各数据集下创建空要素类
    for ln in spatial_layers():
        info = LAYERS[ln]
        ds_name = info["dataset"]
        geom = info["geometry"]
        ds_path = os.path.join(gdb_path, ds_name)
        print("  [要素类] %s/%s geom=%s fields=%d(user)"
              % (ds_name, ln, geom, len(get_user_fields(ln))))
        # 几何类型映射：Polygon->POLYGON, Polyline->POLYLINE, Point->POINT
        esri_geom = {
            "Polygon": "POLYGON",
            "Polyline": "POLYLINE",
            "Point": "POINT",
        }.get(geom, "POLYGON")
        fc_path = os.path.join(ds_path, ln)
        arcpy.management.CreateFeatureclass(
            ds_path, ln, esri_geom, spatial_reference=sr
        )
        _add_user_fields(fc_path, ln)
    return gdb_path


def create_table_gdb(out_dir):
    gdb_path = os.path.join(out_dir, TABLE_GDB_NAME)
    print("[2/4] 创建表格库:", gdb_path)
    arcpy.management.CreateFileGDB(out_dir, TABLE_GDB_NAME)
    for tn in table_layers():
        print("  [表] %s fields=%d(user)" % (tn, len(get_user_fields(tn))))
        tb_path = os.path.join(gdb_path, tn)
        arcpy.management.CreateTable(gdb_path, tn)
        _add_user_fields(tb_path, tn)
    return gdb_path


def _check_fields_complete(item_path, layer_name):
    """核对一个图层/表的字段完整性（系统字段大小写不敏感）。
    返回 (是否齐全, 缺失字段集合)。"""
    actual_lc = {f.name.lower(): f.name for f in arcpy.ListFields(item_path)}
    expected = LAYERS[layer_name]["fields"]
    missing = []
    for ef in expected:
        ename = ef["name"]
        if ename.lower() in actual_lc:
            continue
        # 系统字段（OBJECTID/SHAPE/SHAPE_Length/SHAPE_Area）大小写不敏感，存在任一变体即可
        if ef["system"]:
            continue
        missing.append(ename)
    return (len(missing) == 0), missing


def verify(gdb_paths):
    """创建后验证：listfields 核对完整性（系统字段大小写不敏感）。"""
    print("[3/4] 验证字段完整性")
    all_ok = True
    for gdb_path in gdb_paths:
        arcpy.env.workspace = gdb_path
        # 顶层表
        for tn in arcpy.ListTables() or []:
            ln = os.path.basename(tn)
            if ln not in LAYERS:
                continue
            complete, missing = _check_fields_complete(tn, ln)
            mark = "[OK]" if complete else "[FAIL]"
            if not complete:
                all_ok = False
                print("  %s 表 %s 缺字段: %s" % (mark, ln, missing))
            else:
                print("  %s 表 %s (字段齐全)" % (mark, ln))
        # 数据集内要素类
        for ds in arcpy.ListDatasets() or []:
            arcpy.env.workspace = os.path.join(gdb_path, ds)
            for fc in arcpy.ListFeatureClasses() or []:
                ln = os.path.basename(fc)
                if ln not in LAYERS:
                    continue
                complete, missing = _check_fields_complete(fc, ln)
                mark = "[OK]" if complete else "[FAIL]"
                if not complete:
                    all_ok = False
                    print("  %s 要素类 %s/%s 缺字段: %s" % (mark, ds, ln, missing))
                else:
                    print("  %s 要素类 %s/%s (字段齐全)" % (mark, ds, ln))
            arcpy.env.workspace = gdb_path
    return all_ok


def main(out_dir=None, sr_wkid=None, village_code=None):
    out_dir = out_dir or OUT_DIR
    sr_wkid = sr_wkid or SR_WKID
    village_code = village_code or VILLAGE_CODE

    if not out_dir or not out_dir.strip():
        print("[ERROR] 未指定输出目录。请用 --out-dir 传入,或在脚本 CONFIG 块设置 OUT_DIR。", file=sys.stderr)
        sys.exit(2)

    print("=" * 60)
    print("[create_village_gdb] 村庄规划建库空库创建")
    print("=" * 60)
    print("输出目录:", out_dir)
    print("空间参考 WKID:", sr_wkid)
    if village_code:
        print("村庄代码:", village_code, "(仅日志展示)")

    os.makedirs(out_dir, exist_ok=True)
    sr = arcpy.SpatialReference(sr_wkid)
    if sr.name == "<Unknown>":
        print("[WARN] WKID %s 无法解析，请检查坐标系" % sr_wkid)

    gdb1 = create_spatial_gdb(out_dir, sr)
    gdb2 = create_table_gdb(out_dir)
    ok = verify([gdb1, gdb2])

    print("[4/4] 完成")
    print("  空间库:", gdb1)
    print("  表格库:", gdb2)
    print("=" * 60)
    print("[RESULT]", "[OK] 空库创建成功且字段完整" if ok else "[FAIL] 字段不完整，见上方")
    return ok


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="创建村庄规划建库空库 GDB")
    p.add_argument("--out-dir", default=OUT_DIR, help="输出目录")
    p.add_argument("--srid", type=int, default=SR_WKID, help="空间参考 WKID")
    p.add_argument("--village-code", default=VILLAGE_CODE, help="村庄行政区代码(12位)")
    args = p.parse_args()
    ok = main(args.out_dir, args.srid, args.village_code)
    sys.exit(0 if ok else 1)
