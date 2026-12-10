# -*- coding: utf-8 -*-
r"""
字段长度截断风险检查（改字段长度前必跑）
用法:
  # 检查单个字段在单个GDB所有图层
  python check_trunc.py --gdb "路径\xxx.gdb" --field BZ:255
  # 检查多个字段
  python check_trunc.py --gdb "..." --field BZ:255,GKZY:255,GHZT:2
  # 指定图层
  python check_trunc.py --gdb "..." --field BZ:255 --layers "WHHYDYHGHFQ,WHHZXCQGHFQ"
"""
import arcpy, os, sys, argparse
try: sys.stdout.reconfigure(encoding='utf-8')
except: pass

def max_data_lens(fc, fields):
    """单次多字段游标扫描一个图层全部目标字段的最大字符串长度与样本。"""
    mxs = {f: 0 for f in fields}
    samples = {f: set() for f in fields}
    with arcpy.da.SearchCursor(fc, fields) as cur:
        for row in cur:
            for f, v in zip(fields, row):
                if v is None:
                    continue
                sv = str(v)
                vl = len(sv)
                if vl > mxs[f]:
                    mxs[f] = vl
                if len(samples[f]) < 10:
                    samples[f].add(sv[:80])
    return {f: (mxs[f], sorted(samples[f])) for f in fields}

def _list_all_fcs(gdb):
    arcpy.env.workspace = gdb
    found = {}
    for fc in (arcpy.ListFeatureClasses() or []):
        found[fc] = os.path.join(gdb, fc)
    list_ds = getattr(arcpy, "ListDatasets", None)
    if callable(list_ds):
        for ds in (list_ds("", "Feature") or []):
            for fc in (arcpy.ListFeatureClasses(feature_dataset=ds) or []):
                found[fc] = os.path.join(gdb, ds, fc)
    return found

def main():
    p = argparse.ArgumentParser(description="字段截断风险检查")
    p.add_argument("--gdb", required=True)
    p.add_argument("--field", required=True,
                   help="字段:目标长度，逗号分隔。如 BZ:255,GKZY:255")
    p.add_argument("--layers", help="限定图层，逗号分隔。默认全部")
    args = p.parse_args()

    targets = []
    for item in args.field.split(","):
        name, tgt = item.split(":")
        targets.append((name.strip(), int(tgt.strip())))

    fc_map = _list_all_fcs(args.gdb)
    if args.layers:
        layer_items = [(l.strip(), fc_map.get(l.strip(), os.path.join(args.gdb, l.strip())))
                       for l in args.layers.split(",") if l.strip()]
    else:
        layer_items = sorted(fc_map.items(), key=lambda x: x[0])

    # 外层按图层扫描（每图层 1 次 ListFields + 1 次多字段 SearchCursor）
    per_target = {(field, target): [] for field, target in targets}
    for fc, full in layer_items:
        fobjs = arcpy.ListFields(full)
        by_upper = {f.name.upper(): f for f in fobjs}
        matched = []  # [(req_field, target, actual_name, cur_len)]
        for field, target in targets:
            fobj = by_upper.get(field.upper())
            if fobj is None:
                per_target[(field, target)].append((fc, "skip", None, None, None))
            else:
                matched.append((field, target, fobj.name, fobj.length))
        if not matched:
            continue
        uniq_actual = list(dict.fromkeys(m[2] for m in matched))
        try:
            res = max_data_lens(full, uniq_actual)
        except Exception as e:
            for field, target, _, _ in matched:
                per_target[(field, target)].append((fc, "err", str(e), None, None))
            continue
        for field, target, actual_name, cur_len in matched:
            mx, samples = res[actual_name]
            per_target[(field, target)].append((fc, "ok", cur_len, mx, samples))

    for field, target in targets:
        print("="*60)
        print(f"字段 {field}（目标长度 {target}）")
        print("="*60)
        for fc, status, a, b, c in per_target[(field, target)]:
            if status == "skip":
                print(f"  {fc}: 字段不存在，跳过")
            elif status == "err":
                print(f"  {fc}: 读取失败 {a}")
            else:
                cur_len, mx, samples = a, b, c
                risk = mx > target
                flag = "❌有截断风险" if risk else "✅安全"
                print(f"  {fc}")
                print(f"    字段长度={cur_len}  实际最长={mx}  目标={target}  {flag}")
                if samples:
                    print(f"    样本: {samples[:8]}")
        print()

if __name__ == "__main__":
    main()
