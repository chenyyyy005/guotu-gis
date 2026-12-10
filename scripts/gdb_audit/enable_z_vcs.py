# -*- coding: utf-8 -*-
r"""
批量给无 Z 图层启用 Z+M+VCS，使所有图层结构与带 Z 图层一致。
满足规程表14/表7"所有矢量数据采用 1985 国家高程基准"。

用法:
  python enable_z_vcs.py --gdb "主库.gdb" [--gdb "扩展库.gdb"]
  python enable_z_vcs.py --gdb "..." --ref-layer "已带Z的图层名" --out result.txt
  python enable_z_vcs.py --gdb "..." --dry-run   # 仅扫描不修改

原理（重建法，详见 references/gdb_audit/fix-patterns.md 第十一节）:
  ArcGIS 没有"给已有要素类启用 Z"的单一工具。
  流程: 记录别名→改名原图层→建新层(hasZ+hasM+VCS, template复制字段)→
        Append数据(Z/M填0)→AlterAliasName恢复图层别名→删临时→校验。
  失败自动回滚。

三个必踩的坑（实测验证）:
  1. 备份用 arcpy.management.Copy，不能 PowerShell Copy-Item（后者只拷外壳）
  2. 重建会丢图层别名，必须 arcpy.AlterAliasName 恢复（字段别名不丢）
  3. Pro3.4 改图层别名是 arcpy.AlterAliasName（全局），非 arcpy.management.AlterAliasName
"""
import arcpy, os, sys, argparse
try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

GEOM_MAP = {"Point": "POINT", "Polyline": "POLYLINE", "Polygon": "POLYGON"}
SYS_F = {"OBJECTID", "SHAPE", "SHAPE_LENGTH", "SHAPE_AREA", "SHAPE_LENG", "GLOBALID"}


def field_sig(fc_path):
    sig = []
    for f in arcpy.ListFields(fc_path):
        if f.required or f.name.upper() in SYS_F:
            continue
        sig.append((f.name, f.type, f.length, f.aliasName or ""))
    return sorted(sig, key=lambda x: x[0])


def enable_one(gdb, fc, ref_sr, dry_run=False):
    """处理单个图层。返回 (status, msg)。dry_run 仅扫描。"""
    full = os.path.join(gdb, fc)
    desc = arcpy.Describe(full)
    if desc.hasZ:
        return ("SKIP", "已带Z")
    if dry_run:
        return ("DRY", f"hasZ=False 待启用 ({desc.shapeType}, {arcpy.GetCount_management(full).getOutput(0)} 要素)")

    orig_alias = desc.aliasName or ""
    orig_cnt = int(arcpy.GetCount_management(full).getOutput(0))
    orig_sig = field_sig(full)
    geom_str = GEOM_MAP.get(desc.shapeType, "POLYGON")

    tmp_name = fc + "_orig_noZ"
    tmp_path = os.path.join(gdb, tmp_name)
    if arcpy.Exists(tmp_path):
        arcpy.management.Delete(tmp_path)
    try:
        arcpy.management.Rename(full, tmp_name)
    except Exception as e:
        return ("FAIL", f"改名失败: {e}")
    try:
        arcpy.management.CreateFeatureclass(
            gdb, fc, geometry_type=geom_str,
            template=tmp_path, has_m="ENABLED", has_z="ENABLED",
            spatial_reference=ref_sr,
        )
        new_path = os.path.join(gdb, fc)
        arcpy.management.Append(tmp_path, new_path, schema_type="NO_TEST")
        if orig_alias:
            arcpy.AlterAliasName(new_path, orig_alias)  # 全局函数，非 management
        nd = arcpy.Describe(new_path)
        nc = int(arcpy.GetCount_management(new_path).getOutput(0))
        na = nd.aliasName or ""
        vcs = nd.spatialReference.VCS.datumName if nd.spatialReference.VCS else None
        nsig = field_sig(new_path)
        checks = {
            "hasZ": nd.hasZ is True,
            "hasM": nd.hasM is True,
            "VCS=Yellow_Sea_1985": vcs == "Yellow_Sea_1985",
            "要素数一致": nc == orig_cnt,
            "图层别名一致": na == orig_alias,
            "字段签名一致": nsig == orig_sig,
        }
        arcpy.management.Delete(tmp_path)
        ok = all(checks.values())
        failed = [k for k, v in checks.items() if not v]
        detail = f"Z={nd.hasZ} M={nd.hasM} VCS={vcs} 要素={nc}/{orig_cnt} 别名='{na}'"
        if failed:
            detail += f" ❌{failed}"
        return ("OK" if ok else "WARN", detail)
    except Exception as e:
        # 失败回滚
        try:
            if arcpy.Exists(full):
                arcpy.management.Delete(full)
            arcpy.management.Rename(tmp_path, fc)
            if orig_alias:
                arcpy.AlterAliasName(full, orig_alias)
        except Exception:
            pass
        return ("FAIL", f"{e} (已回滚)")


def main():
    import contextlib

    p = argparse.ArgumentParser(description="批量启用 Z+M+VCS 高程基准")
    p.add_argument("--gdb", action="append", required=True, help="GDB路径（可多次）")
    p.add_argument("--ref-layer", default=None,
                   help="已带Z的参考图层名（自动取第一个库首个带Z层，或指定如 WHHLSWHBHX）")
    p.add_argument("--dry-run", action="store_true", help="仅扫描不修改")
    p.add_argument("--out", help="输出到文件")
    args = p.parse_args()

    missing_gdbs = [g for g in args.gdb if not arcpy.Exists(g)]
    if missing_gdbs:
        print(f"[ERR] GDB 不存在或无法打开: {missing_gdbs}", file=sys.stderr)
        sys.exit(2)

    def _run():
        arcpy.env.outputZFlag = "Enabled"
        arcpy.env.outputMFlag = "Enabled"
        try:
            # 取参考 SR（含 VCS=Yellow_Sea_1985）
            ref_sr = None
            for gdb in args.gdb:
                arcpy.env.workspace = gdb
                for fc in (arcpy.ListFeatureClasses() or []):
                    if args.ref_layer and fc != args.ref_layer:
                        continue
                    d = arcpy.Describe(os.path.join(gdb, fc))
                    if d.hasZ and d.spatialReference.VCS:
                        ref_sr = d.spatialReference
                        print(f"参考图层: {fc}  SR={ref_sr.name}  VCS={ref_sr.VCS.datumName}")
                        break
                if ref_sr:
                    break
            if not ref_sr:
                print("❌ 未找到带 VCS 的参考图层，无法继续")
                return

            results = {"OK": [], "WARN": [], "FAIL": [], "SKIP": [], "DRY": []}
            for gdb in args.gdb:
                print(f"\n{'='*80}\n处理: {os.path.basename(gdb)}\n{'='*80}")
                arcpy.env.workspace = gdb
                for fc in sorted(arcpy.ListFeatureClasses() or []):
                    st, msg = enable_one(gdb, fc, ref_sr, args.dry_run)
                    results[st].append((os.path.basename(gdb), fc, msg))
                    icon = {"OK": "✅", "WARN": "⚠️ ", "FAIL": "❌", "SKIP": "—", "DRY": "?"}[st]
                    print(f"  {icon} {fc:<24} {st}  {msg}")

            print(f"\n{'='*80}\n汇总\n{'='*80}")
            for st in ["OK", "WARN", "FAIL", "SKIP", "DRY"]:
                if results[st]:
                    print(f"  {st}: {len(results[st])}")
        finally:
            arcpy.env.outputZFlag = "SameAsInput"
            arcpy.env.outputMFlag = "SameAsInput"

    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as out_f, contextlib.redirect_stdout(out_f):
            _run()
    else:
        _run()


if __name__ == "__main__":
    main()
