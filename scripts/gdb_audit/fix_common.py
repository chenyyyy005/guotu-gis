# -*- coding: utf-8 -*-
r"""
GDB 字段修复脚本（参数化版）
支持修复类型（可组合）:
  --fix-length   修改字段长度（格式: 图层:字段:目标长度）
  --fix-alias    补字段中文别名（格式: 图层:字段代码:中文别名）
  --del-field    删除字段（格式: 图层:字段名）
  --auto-shape   自动删除冗余几何字段（required=False 的 shapefile 残留）
  --fill-time    填维护时间 WHSJ/BHSJ（格式: YYYYMMDD，自动按图层填对应字段）
  --fix-ysdm     批量改 YSDM 值（格式: 图层:旧值:新值）
  --rebuild-float 重建Float字段为Double+round（格式: 图层:字段:小数位，如 WHQYJJBNT:KCXS:4）

用法示例:
  # 改长度
  python fix_common.py --gdb "x.gdb" --fix-length "WHHYDYHGHFQ:BZ:255,WHHZXCQGHFQ:BZ:255"
  # 补别名（可多个，逗号分隔；或从参考图层读取）
  python fix_common.py --gdb "x.gdb" --fix-alias "WHHZXCQGHFQ:BSM:标识码,WHHZXCQGHFQ:YSDM:要素代码"
  # 从参考图层批量复制别名到目标图层
  python fix_common.py --gdb "x.gdb" --copy-alias "WHHZXCQGHFQ:WHQZXCQGHFQ"
  # 删冗余几何字段（shapefile残留，自动按 required 判断）
  python fix_common.py --gdb "x.gdb" --auto-shape "WHQZZXQGHFQ,WHQZZXQGHYDYH"
  # 删指定字段
  python fix_common.py --gdb "x.gdb" --del-field "WHQZZXQGHFQ:Shape_Leng"
  # 填维护时间（所有含WHSJ/BHSJ的图层统一填20260617，按图层语义选字段）
  python fix_common.py --gdb "x.gdb" --fill-time "20260617"
  # 改YSDM值（把WHHCZKFBJ里2090020213改成2090020214）
  python fix_common.py --gdb "x.gdb" --fix-ysdm "WHHCZKFBJ:2090020213:2090020214"
  # 重建Float字段为Double+round（KCXS Single->Double+round4）
  python fix_common.py --gdb "x.gdb" --rebuild-float "WHQYJJBNT:KCXS:4,WHHYJJBNT:KCXS:4"
  # 重新编码WHH层BSM（基础库最大码+1，满足规程L625）
  # ⚠️ 豁免图层CZKFBJ/YJJBNT/DLCZJSYD绝不修改，传入也会被拒绝
  python fix_common.py --gdb "x.gdb" --base "基础库.gdb" --recode-bsm "WHHLSWHBHX,WHHYDYHGHFQ"
  python fix_common.py --gdb "x.gdb" --recode-bsm "WHHLSWHBHX" --dry-run  # 模拟

注意:
  - 修改长度缩减前，务必先跑 check_trunc.py 验证无截断风险。
  - --auto-shape 只删 required=False 的几何残留（Shape_Leng 等），
    GDB 原生 Shape_Length/Shape_Area 是 required=True 删不掉，脚本会自动跳过。
  - --fill-time 只填 WHSJ(表5/9/10/11) 和 BHSJ(表8永农) 两类"维护时间"字段，
    不会动 BHKSSJ(保护开始时间)/BHJSSJ(保护结束时间)/TJSJ(提交时间)等。
"""
import arcpy, os, sys, argparse, re, datetime
try: sys.stdout.reconfigure(encoding='utf-8')
except: pass

# 维护时间字段对照（base_name -> 时间字段名）
WH_TIME_FIELD = {
    "YJJBNT":"BHSJ", "YJJBNTBHHX":"BHSJ",
    "STBHHX":"WHSJ","CZKFBJ":"WHSJ","DLCZJSYD":"WHSJ","GHZZXQFW":"WHSJ",
}

# ============ BSM 豁免名单（最高优先级保护）============
# ⚠️ 警告：这三类图层的基础库沿用旧编码体系，recode_bsm 绝不可触碰！
# YJJBNTBHHX 为 YJJBNT 的表3别名，纳入同一豁免集合防别名绕过。
# 错误移除会导致脚本破坏这三个图层的BSM。待质检规则明确后再决定。
BSM_EXEMPT_BASES = {"CZKFBJ", "YJJBNT", "YJJBNTBHHX", "DLCZJSYD"}

# 维护层 base 名 → 基础库图层名 映射（规程表3三区三线名称差异）
BSM_BASE_ALIASES = {"YJJBNT": ["YJJBNTBHHX", "YJJBNT"]}


def is_geom_derived(name):
    """识别几何衍生字段：Shape / Shape_Length / Shape_Area / Shape_Leng 等"""
    up = name.upper()
    if up == "SHAPE": return True
    return bool(re.match(r'^SHA?PE_?(LEN|AREA|LENGTH|LENG|LENTH)\w*$', up))


def ok(fc, action, detail=""):
    print(f"  [OK] {fc:<22} {action:<32} {detail}")
def fail(fc, action, detail=""):
    print(f"  [FAIL] {fc:<22} {action:<32} {detail}")


def alter_length(gdb, fc, field, target):
    """改字段长度。AlterField 失败（ERROR 001624 索引锁定）时自动改用重建字段法。"""
    full = os.path.join(gdb, fc)
    fmap = {f.name: f for f in arcpy.ListFields(full)}
    actual = next((n for n in fmap if n.upper() == field.upper()), None)
    if not actual:
        fail(fc, f"change_len {field}", "field not found"); return
    cur_len = fmap[actual].length
    if cur_len == target:
        ok(fc, f"{field} already {target}(skip)"); return
    try:
        arcpy.AlterField_management(full, actual, field_length=target)
        new_len = next(f.length for f in arcpy.ListFields(full) if f.name == actual)
        if new_len == target:
            ok(fc, f"AlterField {field} {cur_len}->{new_len}")
        else:
            fail(fc, f"AlterField {field}", f"target={target} actual={new_len}")
    except Exception as e:
        if "001624" in str(e) or "更改字段长度" in str(e):
            print(f"      -> AlterField blocked, rebuilding field...")
            try:
                ftype = "TEXT" if fmap[actual].type in ("String", "Text") else fmap[actual].type
                tmp = actual + "_TMP"
                arcpy.AddField_management(full, tmp, ftype, field_length=target,
                                          field_alias=fmap[actual].aliasName)
                arcpy.CalculateField_management(full, tmp, f"!{actual}!", "PYTHON3")
                arcpy.DeleteField_management(full, actual)
                arcpy.AlterField_management(full, tmp, new_field_name=actual,
                                            new_field_alias=fmap[actual].aliasName)
                new_len = next(f.length for f in arcpy.ListFields(full) if f.name == actual)
                ok(fc, f"rebuild {field} {cur_len}->{new_len}")
            except Exception as e2:
                fail(fc, f"rebuild {field}", str(e2).split("\n")[0])
        else:
            fail(fc, f"AlterField {field}", str(e).split("\n")[0])


def alter_alias(gdb, fc, field, alias):
    full = os.path.join(gdb, fc)
    fmap = {f.name: f for f in arcpy.ListFields(full)}
    actual = next((n for n in fmap if n.upper() == field.upper()), None)
    if not actual:
        fail(fc, f"alias {field}", "field not found"); return
    try:
        arcpy.AlterField_management(full, actual, new_field_alias=alias)
        ok(fc, f"alias {actual}='{alias}'")
    except Exception as e:
        fail(fc, f"alias {field}", str(e).split("\n")[0])


def copy_alias(gdb, target_fc, ref_fc):
    """从参考图层读取字段别名，应用到目标图层"""
    full_t = os.path.join(gdb, target_fc)
    full_r = os.path.join(gdb, ref_fc)
    ref_map = {f.name: f.aliasName for f in arcpy.ListFields(full_r)}
    cnt = 0
    for f in arcpy.ListFields(full_t):
        if f.name in ref_map and ref_map[f.name] and ref_map[f.name] != f.aliasName:
            try:
                arcpy.AlterField_management(full_t, f.name, new_field_alias=ref_map[f.name])
                cnt += 1
            except:
                pass
    ok(target_fc, f"copy_alias from {ref_fc}", f"{cnt} fields")


def del_field(gdb, fc, field):
    full = os.path.join(gdb, fc)
    fmap = {f.name: f for f in arcpy.ListFields(full)}
    actual = next((n for n in fmap if n.upper() == field.upper()), None)
    if not actual:
        ok(fc, f"del {field}(not exist,skip)"); return
    # 系统必需字段删不掉，提示
    if fmap[actual].required:
        fail(fc, f"del {field}", "required=True, cannot delete"); return
    try:
        arcpy.DeleteField_management(full, actual)
        ok(fc, f"deleted {actual}")
    except Exception as e:
        fail(fc, f"del {field}", str(e).split("\n")[0])


def auto_shape(gdb, fc):
    """删除 shapefile 残留的冗余几何字段（required=False），保留 GDB 原生（required=True）"""
    full = os.path.join(gdb, fc)
    fields = arcpy.ListFields(full)
    removable = [f.name for f in fields
                 if not f.required and is_geom_derived(f.name)]
    if removable:
        for name in removable:
            try:
                arcpy.DeleteField_management(full, name)
                ok(fc, f"del geom {name}(req=False)")
            except Exception as e:
                fail(fc, f"del {name}", str(e).split("\n")[0])
    else:
        ok(fc, "no removable geom (all required)")


def fill_time(gdb, date_str):
    """统一填维护时间。只填 WHSJ/BHSJ（按图层 base_name 自动选字段）。
    date_str: YYYYMMDD 字符串。
    不动 BHKSSJ/BHJSSJ/TJSJ 等其他 Date 字段。
    """
    try:
        dt = datetime.datetime.strptime(date_str, "%Y%m%d")
    except ValueError:
        print(f"  [FAIL] --fill-time 日期格式错误: {date_str}（应为YYYYMMDD）")
        return
    arcpy.env.workspace = gdb
    print(f"  目标日期: {dt.strftime('%Y-%m-%d')}  字段: WHSJ(表5/9/10/11) + BHSJ(表8永农)")
    for fc in sorted(arcpy.ListFeatureClasses()):
        full = os.path.join(gdb, fc)
        fmap = {f.name for f in arcpy.ListFields(full)}
        bn = _base_name(fc)
        tf = WH_TIME_FIELD.get(bn)
        if not tf or tf not in fmap:
            continue
        total = int(arcpy.GetCount_management(full).getOutput(0))
        if total == 0:
            ok(fc, f"fill {tf} (空图层,skip)"); continue
        n = 0
        with arcpy.da.UpdateCursor(full, [tf]) as cur:
            for row in cur:
                cur.updateRow([dt]); n += 1
        ok(fc, f"fill {tf}={date_str}", f"{n}/{total}条")


def fix_ysdm(gdb, fc, old_val, new_val):
    """批量改 YSDM 值：把指定图层中值=old_val 的记录改为 new_val。"""
    full = os.path.join(gdb, fc)
    if not any(f.name == "YSDM" for f in arcpy.ListFields(full)):
        fail(fc, "fix_ysdm", "无 YSDM 字段"); return
    total = int(arcpy.GetCount_management(full).getOutput(0))
    n = 0
    with arcpy.da.UpdateCursor(full, ["YSDM"]) as cur:
        for row in cur:
            if str(row[0]) == old_val:
                row[0] = new_val
                cur.updateRow(row); n += 1
    ok(fc, f"YSDM {old_val}->{new_val}", f"{n}/{total}条")


def _base_name(fc):
    up = fc.upper()
    for pre in ("WHC","WHQ","WHH"):
        if up.startswith(pre):
            rest = fc[len(pre):]
            rest_u = rest.upper()
            if rest_u.startswith("Z") and rest_u[1:3]=="ZX":
                rest = rest[1:]
            return rest
    return fc


def rebuild_float(gdb, fc, fname, decimals):
    """重建 Float 字段为 Double + round 到指定位数（重建字段法）。
    适用：Single 类型无法存干净小数（SKILL.md 经验教训13）。
    流程：AddField DOUBLE(_TMP) -> 回填 round(value,decimals) -> 删原字段 -> 改名
    """
    full = os.path.join(gdb, fc)
    fmap = {f.name: f for f in arcpy.ListFields(full)}
    if fname not in fmap:
        fail(fc, f"rebuild-float {fname}", "field not found"); return
    old_field = fmap[fname]
    alias = old_field.aliasName or fname
    tmp = fname + "_TMP"
    # 建临时Double字段
    if tmp in fmap:
        try: arcpy.DeleteField_management(full, tmp)
        except: pass
    try:
        arcpy.AddField_management(full, tmp, "DOUBLE", field_alias=alias)
    except Exception as e:
        fail(fc, f"rebuild-float {fname}", f"AddField失败: {e}"); return
    # 回填 round
    n = 0; n_null = 0
    with arcpy.da.UpdateCursor(full, [fname, tmp]) as cur:
        for row in cur:
            old_v, _ = row
            if old_v is None:
                row[1] = None; n_null += 1
            else:
                row[1] = round(float(old_v), decimals); n += 1
            cur.updateRow(row)
    # 删原字段 -> 改名
    try:
        arcpy.DeleteField_management(full, fname)
        arcpy.AlterField_management(full, tmp, new_field_name=fname, new_field_alias=alias)
    except Exception as e:
        fail(fc, f"rebuild-float {fname}", f"改名失败(临时字段{tmp}保留): {e}"); return
    new_field = next(f for f in arcpy.ListFields(full) if f.name == fname)
    ok(fc, f"rebuild-float {fname}: {old_field.type}->{new_field.type}, round{decimals}",
       f"{n}条+{n_null}NULL")


def _find_base_layer_fix(base_name, base_fc_list):
    """基础库图层列表中查找 base_name 对应图层。"""
    base_set = set(base_fc_list)
    if base_name in base_set: return base_name
    for alias in BSM_BASE_ALIASES.get(base_name, []):
        if alias in base_set: return alias
    for fc in base_fc_list:
        for suffix in ("BHHX",):
            if fc.endswith(suffix) and fc[:-len(suffix)] == base_name:
                return fc
    return None


def recode_bsm(gdb, fc, base_gdb=None, dry_run=False, prefix6=None):
    """重新编码 WHH 层 BSM。
    策略：基础库对应图层最大顺序码+1 递增，格式=行政区码(6)+0000+顺序码(8位)。
    满足规程L625"维护后BSM应不在基础库对应图层BSM集合内"。

    ⚠️ 豁免保护（三层）：
      1) BSM_EXEMPT_BASES 硬编码豁免名单（含 YJJBNTBHHX 别名，大小写不敏感）
      2) 本函数入口硬性检查 base 名，命中豁免立即拒绝并报错
      3) 仅处理 WHH 开头的图层
    豁免图层(CZKFBJ/YJJBNT/YJJBNTBHHX/DLCZJSYD)的BSM编码体系与表7不同，绝不修改。
    """
    full = os.path.join(gdb, fc)
    # —— 豁免保护第1层：base名检查（大小写不敏感，含 YJJBNTBHHX 别名）——
    bn = _base_name(fc).upper()
    if bn in BSM_EXEMPT_BASES:
        print(f"  [拒绝] {fc:<22} base={bn} 在豁免名单中，BSM绝不修改（编码体系不同）")
        print(f"         豁免名单: {','.join(sorted(BSM_EXEMPT_BASES))}")
        return False
    # —— 豁免保护第2层：仅处理WHH层（维护前WHQ/维护层WHC不动，大小写不敏感）——
    if not fc.upper().startswith("WHH"):
        print(f"  [拒绝] {fc:<22} 非WHH维护后层，跳过（recode-bsm仅处理WHH层）")
        return False
    # 字段检查
    if not any(f.name == "BSM" for f in arcpy.ListFields(full)):
        fail(fc, "recode-bsm", "无 BSM 字段"); return False
    if not any(f.name == "XZQDM" for f in arcpy.ListFields(full)):
        fail(fc, "recode-bsm", "无 XZQDM 字段(无法确定编码前缀)"); return False

    total = int(arcpy.GetCount_management(full).getOutput(0))
    if total == 0:
        ok(fc, "recode-bsm (空图层,skip)"); return True

    # 取 XZQDM 前6位作为编码前缀；全空时需由 --prefix6 显式传入，不再硬编码地域码
    resolved_prefix6 = None
    if prefix6 is not None and str(prefix6).strip():
        p6 = str(prefix6).strip()
        if not (len(p6) == 6 and p6.isdigit()):
            fail(fc, "recode-bsm", f"--prefix6 必须为 6 位数字，当前: {p6!r}"); return False
        resolved_prefix6 = p6
    if not resolved_prefix6:
        with arcpy.da.SearchCursor(full, ["XZQDM"]) as cur:
            for (xz,) in cur:
                if xz and str(xz).strip():
                    cand = str(xz).strip()[:6]
                    if len(cand) == 6 and cand.isdigit():
                        resolved_prefix6 = cand
                        break
    if not resolved_prefix6:
        fail(fc, "recode-bsm", "XZQDM 全部为空或不足6位，请通过 --prefix6 显式指定6位县级行政区代码")
        return False
    prefix10 = resolved_prefix6 + "0000"

    # 查基础库对应图层最大顺序码
    base_max = 0
    base_layer_name = "(无基础库)"
    if base_gdb and os.path.isdir(base_gdb):
        arcpy.env.workspace = base_gdb
        all_fcs = arcpy.ListFeatureClasses() + arcpy.ListTables()
        matched = _find_base_layer_fix(bn, all_fcs)
        if matched:
            base_layer_name = matched
            with arcpy.da.SearchCursor(os.path.join(base_gdb, matched), ["BSM"]) as cur:
                for (b,) in cur:
                    if not b: continue
                    b = str(b).strip()
                    if len(b) == 18 and b[:10] == prefix10:
                        try:
                            n = int(b[10:])
                            if n > base_max: base_max = n
                        except ValueError: pass
        else:
            print(f"  [警告] {fc:<22} 未找到基础库对应图层(base={bn})，新码从1开始")
        arcpy.env.workspace = gdb

    start_seq = base_max + 1
    end_seq = start_seq + total - 1

    if dry_run:
        print(f"  [模拟] {fc:<22} {total}条 基础库[{base_layer_name}]最大码={base_max} "
              f"新码范围={start_seq}-{end_seq} 前缀={prefix10}")
        return True

    # 按 OBJECTID 顺序分配新码（确保稳定可复现）
    oids = []
    with arcpy.da.SearchCursor(full, ["OID@"]) as cur:
        for (oid,) in cur: oids.append(oid)
    oids.sort()
    oid_bsm = {}
    seq = start_seq
    for oid in oids:
        oid_bsm[oid] = f"{prefix10}{seq:08d}"
        seq += 1

    updated = 0
    with arcpy.da.UpdateCursor(full, ["OID@", "BSM"]) as cur:
        for oid, bsm in cur:
            if oid in oid_bsm:
                cur.updateRow((oid, oid_bsm[oid]))
                updated += 1
    ok(fc, f"recode-bsm 新码{start_seq}-{end_seq}",
       f"{updated}/{total}条 基础库最大={base_max} 前缀={prefix10}")
    return True


def main():
    p = argparse.ArgumentParser(description="GDB field fix")
    p.add_argument("--gdb", required=True)
    p.add_argument("--fix-length", help="fc:field:target_len, comma separated")
    p.add_argument("--fix-alias", help="fc:field:alias, comma separated")
    p.add_argument("--copy-alias", help="target_fc:ref_fc, comma separated")
    p.add_argument("--del-field", help="fc:field, comma separated")
    p.add_argument("--auto-shape", help="fc names, comma separated")
    p.add_argument("--fill-time", help="填维护时间YYYYMMDD（自动按图层选WHSJ/BHSJ字段）")
    p.add_argument("--fix-ysdm", help="改YSDM值，格式 fc:old_val:new_val, comma separated")
    p.add_argument("--rebuild-float", help="重建Float字段为Double+round，格式 fc:field:decimals, comma separated")
    p.add_argument("--recode-bsm", help="重新编码WHH层BSM(基础库最大码+1)，逗号分隔图层名。"
                                        "⚠️豁免图层CZKFBJ/YJJBNT/YJJBNTBHHX/DLCZJSYD绝不修改")
    p.add_argument("--prefix6", help="recode-bsm 兜底6位县级行政区码（图层 XZQDM 全为空时使用）")
    p.add_argument("--base", help="基础库GDB路径（recode-bsm计算最大码用）")
    p.add_argument("--dry-run", action="store_true", help="仅模拟不修改")
    args = p.parse_args()

    if args.fix_length:
        print("=" * 60); print("Fix field length"); print("=" * 60)
        for item in args.fix_length.split(","):
            fc, field, tgt = item.split(":")
            alter_length(args.gdb, fc.strip(), field.strip(), int(tgt.strip()))
    if args.fix_alias:
        print("\n" + "=" * 60); print("Fix field alias"); print("=" * 60)
        for item in args.fix_alias.split(","):
            parts = item.split(":")
            if len(parts) >= 3:
                fc, field = parts[0], parts[1]
                alias = ":".join(parts[2:])
                alter_alias(args.gdb, fc.strip(), field.strip(), alias.strip())
    if args.copy_alias:
        print("\n" + "=" * 60); print("Copy alias from reference"); print("=" * 60)
        for item in args.copy_alias.split(","):
            target, ref = item.split(":")
            copy_alias(args.gdb, target.strip(), ref.strip())
    if args.del_field:
        print("\n" + "=" * 60); print("Delete field"); print("=" * 60)
        for item in args.del_field.split(","):
            fc, field = item.split(":")
            del_field(args.gdb, fc.strip(), field.strip())
    if args.auto_shape:
        print("\n" + "=" * 60); print("Remove redundant geometry fields"); print("=" * 60)
        for fc in args.auto_shape.split(","):
            auto_shape(args.gdb, fc.strip())
    if args.fill_time:
        print("\n" + "=" * 60); print("Fill maintenance time (WHSJ/BHSJ)"); print("=" * 60)
        fill_time(args.gdb, args.fill_time.strip())
    if args.fix_ysdm:
        print("\n" + "=" * 60); print("Fix YSDM values"); print("=" * 60)
        for item in args.fix_ysdm.split(","):
            fc, old_v, new_v = item.split(":")
            fix_ysdm(args.gdb, fc.strip(), old_v.strip(), new_v.strip())
    if args.rebuild_float:
        print("\n" + "=" * 60); print("Rebuild Float fields (Single->Double+round)"); print("=" * 60)
        for item in args.rebuild_float.split(","):
            parts = item.split(":")
            if len(parts) >= 3:
                fc, fld, dec = parts[0], parts[1], parts[2]
                rebuild_float(args.gdb, fc.strip(), fld.strip(), int(dec.strip()))
    if args.recode_bsm:
        print("\n" + "=" * 60)
        print("Recode BSM (WHH layers, base_max+1)")
        print(f"  ⚠️ 豁免图层(绝不修改): {','.join(sorted(BSM_EXEMPT_BASES))}")
        print(f"  基础库: {args.base or '(未提供,新码从1开始)'}")
        print(f"  模式: {'模拟(dry-run)' if args.dry_run else '实际执行'}")
        print("=" * 60)
        for fc in args.recode_bsm.split(","):
            fc = fc.strip()
            recode_bsm(args.gdb, fc, args.base, args.dry_run, prefix6=args.prefix6)


if __name__ == "__main__":
    main()
