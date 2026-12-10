# -*- coding: utf-8 -*-
"""
湘源控规用地整理脚本 (xiangyuan_to_ghyd.py)
============================================

把湘源控规导出的用地图层整理成标准 GHYD(控规用地层):
  1. Clip(湘源, 规划范围)         -> 范围内的用地
  2. Erase(规划范围, clip)         -> 范围内未覆盖部分(通常是道路)
  3. Update(clip, erase)           -> 合并为覆盖整个范围的单图层
  4. 补道路用地:LANDCODE 空 -> "1207"(城镇村道路用地),LANDNAME 空 -> 同名
  5. 字段改名(湘源 LANDCODE/LANDNAME/... -> 标准 YDFLDM/YDFLMC/...)
  6. 算 BSM(行政区码6位 + OBJECTID 补零到16位)、YSDM(固定 2090020840)
  7. 删除不入库的湘源原始字段(UNITNAME/LANDAREA/TOTALAREA/BULDAREA/CONTRLTXT/GHQX/ORIG_FID)

依据 CCTool Scripts/GHApp/KG/YDArrange.xaml.cs(304行, LGPL-3.0) 的算法思想,
重新实现为 Python。字段映射规则详见 references/ydyh/xiangyuan-mapping.md。

用法 (使用 ArcGIS Pro 内置 ArcPy Python 调用):
  python xiangyuan_to_ghyd.py --fc D:/x.gdb/XYONGDI --fw D:/x.gdb/FW \\
      --out D:/x.gdb/GHYD --admin-code 350524

参数:
  --fc              : 湘源用地图层(必填,含 LANDCODE/LANDNAME 等字段)
  --fw              : 规划范围图层(必填,裁剪边界)
  --out             : 输出 GHYD 图层路径(必填)
  --admin-code      : 行政区码(6位,必填,用于 BSM 计算;不要用 CCTool 默认的 350524)
  --road-code       : 道路用地编码(默认 1207 = 城镇村道路用地,新版用地用海)
  --road-name       : 道路用地名称(默认 "城镇村道路用地")
  --ysdm            : 要素代码(默认 2090020840,GHYD 用地用海面要素)
  --skip-add-fields : 跳过步骤 5-7(只做裁剪/合并/补道路,不改字段名)
  --work-gdb        : 中间结果 GDB(可选,默认与 --out 同目录)

依赖: arcpy (ArcGIS Pro 内置 ArcPy Python)

重要:
  - 若湘源数据的 LANDCODE 是旧版字母前缀(R1/B1/S1)或老版数字编码,
    请先用 old_to_new.py 转新版,再调本脚本(详见 references/ydyh/xiangyuan-mapping.md 第四节)。
  - 行政区码(--admin-code)必须用用户实际值,不要硬编码 350524。

算法来源: CCTool YDArrange.xaml.cs,重写为 Python
许可: LGPL-3.0 算法思想源自 CCTool,代码重写
"""

import sys
import os
import argparse

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

try:
    import arcpy
except ImportError:
    print("[ERROR] 本脚本需要 arcpy,请使用 ArcGIS Pro 内置 ArcPy Python 运行", file=sys.stderr)
    sys.exit(2)


# 湘源字段 -> 标准 GHYD 字段 的改名映射 (field_name, new_name, new_alias)
# 注意:SHARESUp 湘源大小写不固定,在运行时会动态匹配现有字段
FIELD_RENAME_MAP = [
    ("LANDINDEX",  "DKBH",   "地块编号"),
    ("LANDCODE",   "YDFLDM", "用地分类代码"),
    ("LANDNAME",   "YDFLMC", "用地分类名称"),
    ("MAXCASRAT",  "RJLSX",  "容积率上限"),
    ("MAXBUDRAT",  "JZMDSX", "建筑密度上限"),
    ("MINGRNRAT",  "LDLXX",  "绿地率下限"),
    ("MAXHEIGHT",  "JZGDSX", "建筑高度上限"),
    ("SHARESUP",   "PTSS",   "配套设施"),   # 兼容 SHARESUp/SHARESUP
    ("REMARK",     "BZXX",   "备注信息"),
]

# 转换后需删除的湘源原始字段(不入标准 schema)
FIELDS_TO_DROP = [
    "UNITNAME", "LANDAREA", "TOTALAREA", "BULDAREA",
    "CONTRLTXT", "GHQX", "ORIG_FID",
]

# GHYD 标准字段 (field_name, field_type, field_length, field_alias, field_precision)
# 用于 AddField 建标准 schema(用户无控规空库模板时用)
GHYD_SCHEMA = [
    ("YDFLDM", "TEXT", 60, "用地分类代码", None),
    ("YDFLMC", "TEXT", 60, "用地分类名称", None),
    ("DKBH",   "TEXT", 60, "地块编号",     None),
    ("RJLSX",  "DOUBLE", None, "容积率上限",   8),    # 容积率,小数2位
    ("JZMDSX", "DOUBLE", None, "建筑密度上限", 8),
    ("LDLXX",  "DOUBLE", None, "绿地率下限",   8),
    ("JZGDSX", "DOUBLE", None, "建筑高度上限", 8),
    ("PTSS",   "TEXT",  254, "配套设施",     None),
    ("BZXX",   "TEXT",  254, "备注信息",     None),
    ("BSM",    "TEXT",  18,  "标识码",       None),
    ("YSDM",   "TEXT",  12,  "要素代码",     None),
]


def _split_path(path):
    """把 fc 路径拆成 (gdb_dir, layer_name)。支持 D:/x.gdb/Layer 和 D:/x.gdb 形式。"""
    norm = path.replace("\\", "/").rstrip("/")
    if "/" in norm:
        head, layer = norm.rsplit("/", 1)
        return head, layer
    return "", norm


def _join_path(gdb, layer):
    return gdb + "/" + layer if gdb else layer


def _find_field_ci(fields, target):
    """大小写不敏感地查找字段(湘源 SHARESUp/SHARESUP 大小写不固定)。返回现有字段名或 None。"""
    tl = target.lower()
    for f in fields:
        if f.lower() == tl:
            return f
    return None


def clip_erase_update(fc, fw, out, work_gdb=None):
    """执行 Clip + Erase + Update,产出覆盖整个 fw 范围的合并图层 out。

    步骤对应 CCTool YDArrange 的前 3 步。
    返回 out 路径。
    """
    # 中间结果放到 work_gdb(或与 out 同目录的临时 GDB)
    out_gdb, out_layer = _split_path(out)
    if work_gdb:
        tmp_gdb = work_gdb
    else:
        tmp_gdb = out_gdb or arcpy.env.scratchGDB or "in_memory"

    if not arcpy.Exists(tmp_gdb) and tmp_gdb != "in_memory":
        tmp_abs = os.path.abspath(tmp_gdb)
        parent_dir = os.path.dirname(tmp_abs)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        arcpy.management.CreateFileGDB(parent_dir, os.path.basename(tmp_abs))

    clip_fc = _join_path(tmp_gdb, "_xy_clip")
    erase_fc = _join_path(tmp_gdb, "_xy_erase")

    # 清理可能的旧中间产物
    for p in (clip_fc, erase_fc, out):
        if arcpy.Exists(p):
            arcpy.management.Delete(p)

    print("  [1] Clip(湘源, 规划范围) -> %s" % clip_fc)
    arcpy.analysis.Clip(fc, fw, clip_fc)

    print("  [2] Erase(规划范围, clip) -> %s" % erase_fc)
    arcpy.analysis.Erase(fw, clip_fc, erase_fc)

    # 直接 Update 到目标输出，省去一次全量 CopyFeatures
    print("  [3] Update(clip, erase) -> %s" % out)
    arcpy.analysis.Update(clip_fc, erase_fc, out)

    # 清理中间产物
    for p in (clip_fc, erase_fc):
        try:
            if arcpy.Exists(p):
                arcpy.management.Delete(p)
        except Exception:
            pass

    return out


def fill_road_field(fc, field_name, empty_value, alias_desc):
    """把 fc 中 field_name 为空(NULL/空串/空白)的要素填为 empty_value。

    用于补道路:LANDCODE 空 -> 1207,LANDNAME 空 -> "城镇村道路用地"。
    """
    fields = [f.name for f in arcpy.ListFields(fc)]
    actual = _find_field_ci(fields, field_name)
    if not actual:
        print("    [WARN] 字段 '%s' 不存在,跳过补道路(%s)" % (field_name, alias_desc))
        return 0

    filled = 0
    empty_set = {None, ""}
    with arcpy.da.UpdateCursor(fc, [actual]) as cur:
        for row in cur:
            val = row[0]
            if val is None or str(val).strip() == "":
                row[0] = empty_value
                cur.updateRow(row)
                filled += 1
    return filled


def rename_fields(fc):
    """把湘源字段名改为标准 GHYD 字段名(大小写不敏感匹配湘源字段)。"""
    fields = [f.name for f in arcpy.ListFields(fc)]
    renamed = []
    skipped = []

    for src_name, std_name, alias in FIELD_RENAME_MAP:
        actual = _find_field_ci(fields, src_name)
        if not actual:
            skipped.append(src_name)
            continue
        if actual == std_name:
            # 已经是标准名,只补别名
            try:
                arcpy.management.AlterField(fc, actual, std_name, alias)
            except Exception:
                pass
            renamed.append("%s(已是标准名,补别名)" % std_name)
            continue
        try:
            arcpy.management.AlterField(fc, actual, std_name, alias)
            renamed.append("%s -> %s" % (actual, std_name))
            # 同步内存中的字段列表(避免后续重复匹配)
            fields = [std_name if fn == actual else fn for fn in fields]
        except Exception as e:
            skipped.append("%s(改名失败: %s)" % (src_name, e))

    return renamed, skipped


def add_standard_fields(fc, admin_code, ysdm):
    """新建/补全 GHYD 标准字段并算值:BSM(行政区码+OID)、YSDM(固定)。"""
    fields = [f.name for f in arcpy.ListFields(fc)]

    # 1. 确保 OID 字段存在(arcpy 自带 OBJECTID,不可改名)
    oid_field = "OID@" if "OBJECTID" in fields else "OBJECTID"
    has_oid = "OBJECTID" in fields

    # 2. 添加 BSM 字段
    if "BSM" not in fields:
        arcpy.management.AddField(fc, "BSM", "TEXT", field_length=18, field_alias="标识码")

    # 3. 添加 YSDM 字段
    if "YSDM" not in fields:
        arcpy.management.AddField(fc, "YSDM", "TEXT", field_length=12, field_alias="要素代码")

    # 4. 算 BSM = admin_code(6位) + OBJECTID 补零到10位,合计16位
    #    YSDM = 固定值
    admin = str(admin_code).strip().zfill(6)
    if len(admin) > 6:
        admin = admin[:6]  # 行政区码只取前6位

    bsm_count = 0
    ysdm_count = 0
    with arcpy.da.UpdateCursor(fc, ["BSM", "YSDM", "OID@"]) as cur:
        for row in cur:
            oid = row[2]
            row[0] = admin + str(oid).zfill(10)  # 6 + 10 = 16 位
            row[1] = str(ysdm).strip()
            cur.updateRow(row)
            bsm_count += 1
            ysdm_count += 1

    return bsm_count, ysdm_count


def drop_unused_fields(fc):
    """删除不入库的湘源原始字段(大小写不敏感)。返回已删除列表。"""
    fields = [f.name for f in arcpy.ListFields(fc)]
    dropped = []
    for fname in FIELDS_TO_DROP:
        actual = _find_field_ci(fields, fname)
        if actual and actual.upper() not in ("OBJECTID", "SHAPE", "SHAPE_AREA", "SHAPE_LENGTH"):
            try:
                arcpy.management.DeleteField(fc, actual)
                dropped.append(actual)
            except Exception:
                pass
    return dropped


def main():
    ap = argparse.ArgumentParser(description="湘源控规用地整理 -> 标准 GHYD")
    ap.add_argument("--fc", required=True, help="湘源用地图层(必填,含 LANDCODE/LANDNAME)")
    ap.add_argument("--fw", required=True, help="规划范围图层(必填,裁剪边界)")
    ap.add_argument("--out", required=True, help="输出 GHYD 图层路径(必填)")
    ap.add_argument("--admin-code", required=True,
                    help="行政区码(6位,必填,用于 BSM 计算;不要照搬 CCTool 的 350524)")
    ap.add_argument("--road-code", default="1207",
                    help="道路用地编码(默认 1207 = 城镇村道路用地,新版用地用海)")
    ap.add_argument("--road-name", default="城镇村道路用地",
                    help="道路用地名称(默认 '城镇村道路用地')")
    ap.add_argument("--ysdm", default="2090020840",
                    help="要素代码(默认 2090020840,GHYD 用地用海面要素)")
    ap.add_argument("--skip-add-fields", action="store_true",
                    help="跳过字段整理步骤(只做 Clip/Erase/Update/补道路,不改名/不建 BSM/YSDM)")
    ap.add_argument("--work-gdb", help="中间结果 GDB(可选,默认与 --out 同目录)")
    args = ap.parse_args()

    print("=" * 60)
    print("[湘源控规用地整理 -> GHYD]")
    print("  湘源图层   : %s" % args.fc)
    print("  规划范围   : %s" % args.fw)
    print("  输出       : %s" % args.out)
    print("  行政区码   : %s" % args.admin_code)
    print("  道路编码   : %s (%s)" % (args.road_code, args.road_name))
    print("  要素代码   : %s" % args.ysdm)
    print("  字段整理   : %s" % ("跳过" if args.skip_add_fields else "执行(改名+算BSM/YSDM+删旧字段)"))
    print("=" * 60)

    # 校验输入存在
    if not arcpy.Exists(args.fc):
        print("[ERROR] 湘源图层不存在: %s" % args.fc, file=sys.stderr)
        sys.exit(3)
    if not arcpy.Exists(args.fw):
        print("[ERROR] 规划范围图层不存在: %s" % args.fw, file=sys.stderr)
        sys.exit(3)

    # 检查关键字段
    fc_fields = [f.name for f in arcpy.ListFields(args.fc)]
    landcode = _find_field_ci(fc_fields, "LANDCODE")
    landname = _find_field_ci(fc_fields, "LANDNAME")
    if not landcode:
        print("[WARN] 湘源图层缺少 LANDCODE 字段(现有字段: %s)" % fc_fields, file=sys.stderr)
        print("       补道路步骤将跳过编码填充,但仍会执行裁剪/合并", file=sys.stderr)
    if not landname:
        print("[WARN] 湘源图层缺少 LANDNAME 字段(现有字段: %s)" % fc_fields, file=sys.stderr)
        print("       补道路步骤将跳过名称填充", file=sys.stderr)

    # === 步骤 1-3: Clip + Erase + Update ===
    print("\n[步骤 1-3] 裁剪 + 擦除 + 合并")
    out = clip_erase_update(args.fc, args.fw, args.out, work_gdb=args.work_gdb)

    out_count = int(arcpy.management.GetCount(out).getOutput(0))
    print("    合并后要素数: %d" % out_count)

    # === 步骤 4: 补道路用地 ===
    print("\n[步骤 4] 补道路用地(LANDCODE/LANDNAME 空值 -> %s/%s)" % (args.road_code, args.road_name))
    code_filled = fill_road_field(out, "LANDCODE", args.road_code, "用地编码")
    name_filled = fill_road_field(out, "LANDNAME", args.road_name, "用地名称")
    print("    填充 LANDCODE: %d 个(道路用地编码 %s)" % (code_filled, args.road_code))
    print("    填充 LANDNAME: %d 个(道路用地名称 %s)" % (name_filled, args.road_name))

    # === 步骤 5-7: 字段整理 ===
    if args.skip_add_fields:
        print("\n[步骤 5-7] 已跳过(--skip-add-fields)")
        print("\n[完成] 输出已生成: %s (仅裁剪/合并/补道路,字段名未改)" % out)
        print("       提示:字段改名请通过 ArcPy 按 references/ydyh/xiangyuan-mapping.md 执行")
        return

    print("\n[步骤 5] 字段改名(湘源 -> 标准 GHYD)")
    renamed, skipped = rename_fields(out)
    for r in renamed:
        print("    [OK] %s" % r)
    if skipped:
        print("    [跳过] 未找到/失败的字段:")
        for s in skipped:
            print("        - %s" % s)

    print("\n[步骤 6] 算 BSM + YSDM")
    bsm_count, ysdm_count = add_standard_fields(out, args.admin_code, args.ysdm)
    print("    [OK] BSM 写入: %d 个(行政区码 %s + OID 补零到16位)" % (bsm_count, args.admin_code))
    print("    [OK] YSDM 写入: %d 个(固定 %s)" % (ysdm_count, args.ysdm))

    print("\n[步骤 7] 删除不入库字段")
    dropped = drop_unused_fields(out)
    if dropped:
        for d in dropped:
            print("    [OK] 删除 %s" % d)
    else:
        print("    (无需删除)")

    # === 最终核对 ===
    print("\n[完成] GHYD 整理完成")
    print("  输出路径   : %s" % out)
    print("  要素数     : %d" % int(arcpy.management.GetCount(out).getOutput(0)))
    final_fields = [f.name for f in arcpy.ListFields(out)]
    print("  字段清单   : %s" % final_fields)
    print("\n  提示:接下来可调 classify_ydyh.py 给输出加 DLBM_1/2/3 分级字段")
    print("        或调 summary_ydyh.py 按用地用海编码统计面积")


if __name__ == "__main__":
    main()
