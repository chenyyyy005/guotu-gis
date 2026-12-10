# -*- coding: utf-8 -*-
r"""
国土空间规划 GDB 字段结构全面审查脚本（参数化版）
用法:
  列出图层:        python audit_full.py --gdb "路径\xxx.gdb" --list
  全面审查:        python audit_full.py --gdb "路径\xxx.gdb"
  跨图层一致性:    python audit_full.py --gdb "路径\xxx.gdb" --cross-check
  指定输出文件:    python audit_full.py --gdb "..." --out result.txt

说明:
  - 字段规程字典默认内置动态维护成果规范（表7维护层/表5镇中心区），
    业务图层字段长度无统一规程时仅做别名/几何/一致性检查。
  - 如需审查其他类型GDB，可修改下方 SPEC_* 字典或继承本脚本。
"""
import arcpy, os, sys, re, argparse
from collections import defaultdict

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# ============ 内置规程字典（动态维护成果）============
SPEC_WHC = {  # 表7 维护层（WHC*前缀通用）
    "BSM":("Char",18,"标识码"),"YSDM":("Char",10,"要素代码"),
    "XZQDM":("Char",12,"行政区代码"),"XZQMC":("Char",100,"行政区名称"),
    "WHLX":("Char",2,"维护类型"),"WHLY":("Char",3,"维护理由"),
    "JDZBLY":("Char",10,"机动指标来源"),"WHBH":("Char",18,"维护编号"),
    "KZBSHSLX":("Char",3,"扩展倍数核算类型"),"BZ":("Char",255,"备注"),
}
SPEC_GHZZXQFW = {  # 表5 规划镇中心区范围（三态一致）
    "BSM":("Char",18,"标识码"),"YSDM":("Char",10,"要素代码"),
    "XZQDM":("Char",12,"行政区代码"),"XZQMC":("Char",100,"行政区名称"),
    "MJ":("Float",15,"面积"),"WHSJ":("Date",8,"维护时间"),"BZ":("Char",255,"备注"),
}
COMMON_EXPECT = {"BSM":18,"YSDM":10,"XZQDM":12,"XZQMC":100,"BZ":255}  # 通用规范文本字段
# 永久基本农田图层 BZ=Char(100)（表8规定，非通用255），豁免 COMMON_EXPECT 的 BZ 长度检查
YJJBNT_BASES = {"YJJBNT","YJJBNTBHHX"}  # base_name() 输出（前缀已剥离）
# 镇中心区规划分区/用地用海"维护层"特例：补充说明规定"维护层和维护后保持一致，
# 参照《乡镇级国土空间规划数据库规范（试行）》"，不应套用表7维护层结构。
# 这两类 WHC 层应跳过表7对照（与对应 WHH 层保持一致即可）。
WHC_SKIP_TABLE7_BASES = {"ZXQGHFQ","ZXQGHYDYH"}
# 表9/10/11 维护前/后图层规程（WHQ*/WHH* 前缀）。这3个图层 MJ=Float(15,2)，
# 含义"15位总精度"，ESRI 中只有 Double(8字节) 能承载，Single(4字节,~7位)会丢精度。
# 用 "MJ":("FloatDouble",15,"面积") 标记，配合 TYPE_OK 的 FloatDouble 规则强制校验为 Double。
SPEC_TABLE9_STBHHX = {  # 表9 维护前/后生态保护红线（WHQSTBHHX/WHHSTBHHX）
    "BSM":("Char",18,"标识码"),"XZQDM":("Char",12,"行政区代码"),"XZQMC":("Char",100,"行政区名称"),
    "MJ":("FloatDouble",15,"面积"),"LHLX":("Int",1,"陆海类型"),"WHSJ":("Date",8,"维护时间"),
    "BZ":("Char",255,"备注"),
}
SPEC_TABLE10_CZKFBJ = {  # 表10 维护前/后城镇开发边界（WHQCZKFBJ/WHHCZKFBJ）
    "BSM":("Char",18,"标识码"),"YSDM":("Char",10,"要素代码"),"XZQDM":("Char",12,"行政区代码"),
    "XZQMC":("Char",100,"行政区名称"),"GHFQDM":("Char",3,"规划分区代码"),"GHFQMC":("Char",50,"规划分区名称"),
    "KZBSHSLX":("Char",3,"扩展倍数核算类型"),"WHSJ":("Date",8,"维护时间"),
    "MJ":("FloatDouble",15,"面积"),"BZ":("Char",255,"备注"),
}
SPEC_TABLE11_DLCZJSYD = {  # 表11 维护前/后独立城镇建设用地（WHQDLCZJSYD/WHHDLCZJSYD）
    "BSM":("Char",18,"标识码"),"YSDM":("Char",10,"要素代码"),"XZQDM":("Char",12,"行政区代码"),
    "XZQMC":("Char",100,"行政区名称"),"GHBJBH":("Char",18,"规划布局编号"),
    "YDYHFLDM":("Char",10,"用地用海分类代码"),"YDYHFLMC":("Char",50,"用地用海分类名称"),
    "KZBSHSLX":("Char",3,"扩展倍数核算类型"),"WHSJ":("Date",8,"维护时间"),
    "MJ":("FloatDouble",15,"面积"),"BZ":("Char",255,"备注"),
}
# 图层 base_name → (SPEC, 表号)
SPEC_TABLES_9_10_11 = {
    "STBHHX":(SPEC_TABLE9_STBHHX,"表9"),
    "CZKFBJ":(SPEC_TABLE10_CZKFBJ,"表10"),
    "DLCZJSYD":(SPEC_TABLE11_DLCZJSYD,"表11"),
}
# 表8 维护前/后永久基本农田（WHQYJJBNT/WHHYJJBNT）—— 45 字段完整规程。
# Float(15,2) 面积字段用 FloatDouble 标记强制 Double（防 Single 丢精度）。
# KCXS=Float(6,4) 是 (0,1) 系数，Single 足够，用普通 Float。
SPEC_TABLE8_YJJBNT = {
    "BSM":("Char",18,"标识码"),"YSDM":("Char",10,"要素代码"),
    "XZQDM":("Char",12,"行政区代码"),"XZQMC":("Char",100,"行政区名称"),
    "YJJBNTTBBH":("Char",18,"永久基本农田图斑编号"),"TBBH":("Char",8,"图斑编号"),
    "DLBM":("Char",5,"地类编码"),"DLMC":("Char",60,"地类名称"),
    "QSXZ":("Char",2,"权属性质"),"QSDWDM":("Char",19,"权属单位代码"),"QSDWMC":("Char",255,"权属单位名称"),
    "ZLDWDM":("Char",19,"坐落单位代码"),"ZLDWMC":("Char",255,"坐落单位名称"),
    "YJJBNTTBMJ":("FloatDouble",15,"永久基本农田图斑面积"),"KCDLBM":("Char",5,"扣除地类编码"),
    "KCXS":("FloatDouble",6,"扣除地类系数"),"KCMJ":("FloatDouble",15,"扣除地类面积"),
    "YJJBNTMJ":("FloatDouble",15,"永久基本农田面积"),
    "GDLX":("Char",2,"耕地类型"),"GDPDJB":("Char",2,"耕地坡度级别"),
    "TBXHDM":("Char",6,"图斑细化代码"),"TBXHMC":("Char",20,"图斑细化名称"),
    "ZZSXDM":("Char",6,"种植属性代码"),"ZZSXMC":("Char",20,"种植属性名称"),
    "GDDB":("Int",2,"耕地等别"),"GDDJ":("Int",2,"耕地质量等级"),
    "ZLFLDM":("Char",12,"质量分类代码"),"FRDBS":("Char",1,"飞入地标识"),
    "SJNF":("Int",4,"数据年份"),"CFZR":("Char",60,"村负责人"),
    "ZMC":("Char",255,"组名称"),"ZZRR":("Char",60,"组责任人"),
    "ZRRZJHM":("Char",18,"责任人证件号码"),"ZRRMC":("Char",255,"责任人名称"),
    "LXDH":("Char",20,"联系电话"),"JZDZ":("Char",255,"居住地址"),
    "BHKSSJ":("Date",8,"保护开始时间"),"BHJSSJ":("Date",8,"保护结束时间"),
    "ZRSYX":("Char",100,"责任书影像"),"WDGD":("Char",10,"是否稳定利用耕地"),
    "SFWYYJJBNT":("Char",10,"是否为原永久基本农田"),"FWDGDHRLY":("Char",255,"非稳定利用耕地划入理由"),
    "BHSJ":("Date",8,"调整时间"),"LX":("Int",1,"类型"),"BZ":("Char",100,"备注"),
}
GEOM_EXPECT = {  # 图层基础名 -> 几何特征（点/线/面）
    "YDYHGHFQ":"面","ZXCQGHFQ":"面","ZXCQGHYDYH":"面",
    "ZXCQCSLX":"面","ZXCQCSLVX":"面","ZXCQCSZX":"面","ZXCQCSHX":"面",
    "LSWHBHX":"面","GHZZXQFW":"面","ZXQGHFQ":"面","ZXQGHYDYH":"面",
    "ZXCQDLHX":"线","ZXCQDLZXX":"线",
    "WWBHDWD":"点","WWBHDWM":"面","BKYDWWD":"点",
    "YJJBNTBHHX":"面","STBHHX":"面","CZKFBJ":"面","DLCZJSYD":"面",
}
# ============ 图层别名正确性规程（表3全域/表4中心城区 + 地方补充）============
# base_name(剥离WHC/WHQ/WHH前缀及镇中心区Z前缀后) -> 规程中文图层名称。
# 审查时：图层别名剥离"维护层/维护前/维护后"前缀后，应等于规程名称。
# 注意：ZXCQ=中心城区(不剥Z)；ZXQ=镇中心区(剥Z)。详见 base_name()。
SPEC_LAYER_NAME = {
    # 境界与行政区（表3）
    "XZQX":"县级行政区","XZQXZ":"乡级行政区","XZQC":"村级行政区",
    # 三区三线（表3，动态维护成果常用）
    "GDBHHX":"耕地保护红线","YJJBNTBHHX":"永久基本农田保护红线",
    "STBHHX":"生态保护红线","CZKFBJ":"城镇开发边界",
    # 生态/林草/水（表3）
    "TRL":"天然林","STGYL":"生态公益林","SD":"湿地","XZHQ":"蓄滞洪区",
    "SYHYD":"水源涵养地","HHSX":"河湖水系","JBCY":"基本草原",
    "HHAX":"河湖岸线","HAX":"海岸线","KCZYKCBHX":"矿产资源开采保护线",
    "HLFXKZX":"洪涝风险控制线","LSWHBHX":"历史文化保护线",
    "WWBHDWD":"文物保护单位（点）","WWBHDWM":"文物保护单位（面）",
    "BKYDWWD":"尚未核定公布为文物保护单位的不可移动文物（点）",
    "GYYDKZX":"工业用地控制线","STXT":"生态系统（面）","STLD":"生态廊道",
    "ZRBHD":"自然保护地","GHZLLHKJ":"规划造林绿化空间",
    "YJJBNTCBQ":"永久基本农田储备区",
    # 规划分区/用地用海（表3）
    "YDYHGHFQ":"用地用海规划分区","GHYDYH":"规划用地用海",
    # 中心城区（表4）
    "ZXCQXZYDYH":"中心城区现状用地用海","ZXCQFW":"中心城区范围",
    "ZXCQGHFQ":"中心城区规划分区","ZXCQGHYDYH":"中心城区规划用地用海",
    "ZXCQLDYKCKJ":"中心城区绿地与开敞空间","ZXCQDXKJKFZDQY":"中心城区地下空间开发重点区域",
    "ZXCQBZZF":"中心城区保障住房",
    "ZXCQCSLX":"中心城区城市蓝线","ZXCQCSLVX":"中心城区城市绿线",
    "ZXCQCSZX":"中心城区城市紫线","ZXCQCSHX":"中心城区城市黄线",
    "ZXCQDLZXX":"中心城区道路中心线","ZXCQDLHX":"中心城区道路红线",
    # 镇中心区（地方补充说明，参照《乡镇级国土空间规划数据库规范》）
    "GHZZXQFW":"规划镇中心区范围","ZXQGHFQ":"镇中心区规划分区",
    "ZXQGHYDYH":"镇中心区规划用地用海",
    # 永农/独立城镇建设（基础库及表8/表11）
    "YJJBNT":"永久基本农田","DLCZJSYD":"独立城镇建设用地",
    # 建设项目空间布局（建设项目图层）
    "JSXMKJBJD":"建设项目空间布局点","JSXMKJBJM":"建设项目空间布局面","JSXMKJBJX":"建设项目空间布局线",
}
GEOM_MAP = {"点":"Point","线":"Polyline","面":"Polygon"}
TYPE_OK = {"Char":{"String","Text"},"Int":{"SmallInteger","Integer"},
           "Float":{"Single","Double"},"FloatDouble":{"Double"},"Double":{"Double"},"Date":{"Date"}}
SYS_ONLY = {"OBJECTID","FID","GLOBALID","ENABLED","SHAPE","USERID"}

def is_geom(n):
    up=n.upper()
    if up=="SHAPE": return True
    return bool(re.match(r'^SHA?PE_?(LEN|AREA|LENGTH|LENG|LENTH)\w*$', up))
def is_system(n):
    return n.upper() in SYS_ONLY or is_geom(n)
def base_name(fc):
    for pre in ("WHC","WHQ","WHH"):
        if fc.startswith(pre):
            rest=fc[len(pre):]
            if rest.startswith("Z") and rest[1:3]=="ZX": rest=rest[1:]
            return rest
    return fc

def _norm_alias(s):
    """规范化中文比对：全角括号转半角、去空格/换行，便于容错匹配。"""
    if not s:
        return ""
    return s.replace("（","(").replace("）",")").replace(" ","").replace("\u3000","").replace("\n","").replace("\r","")

def _strip_alias_prefix(alias):
    """剥离图层别名里的维护前缀（维护层/维护前/维护后），剩余部分用于和规程图层名比对。"""
    a = (alias or "").strip()
    for pre in ("维护层","维护前","维护后"):
        if a.startswith(pre):
            return a[len(pre):].strip()
    return a

def check_layer_alias_correctness(fc, bn, layer_alias):
    """对照 SPEC_LAYER_NAME 校验图层别名内容是否正确（不止查空值）。
    返回 issue 列表（tag, 文案）。空值/无规程表不在此处理（前者由调用方报WARN，后者跳过）。
    """
    issues = []
    expect = SPEC_LAYER_NAME.get(bn)
    if not expect or not (layer_alias or "").strip():
        return issues
    alias_clean = _strip_alias_prefix(layer_alias)
    if _norm_alias(alias_clean) == _norm_alias(expect):
        return issues
    issues.append(("ERR", f"图层别名内容错误: 实际='{layer_alias}' 期望≈'{expect}' (剥离维护前缀后应等于规程名称)"))
    return issues

def list_all_fcs(gdb):
    """递归枚举 GDB 根目录及全部要素数据集下的要素类，返回 [(fc_name, full_path), ...]。"""
    arcpy.env.workspace = gdb
    found = {}
    for fc in (arcpy.ListFeatureClasses() or []):
        found[fc] = os.path.join(gdb, fc)
    list_ds = getattr(arcpy, "ListDatasets", None)
    if callable(list_ds):
        for ds in (list_ds("", "Feature") or []):
            for fc in (arcpy.ListFeatureClasses(feature_dataset=ds) or []):
                found[fc] = os.path.join(gdb, ds, fc)
    return sorted(found.items(), key=lambda x: x[0])

# ============ 列出图层 ============
def list_layers(gdb):
    print("="*78); print("GDB:", gdb); print("="*78)
    if not arcpy.Exists(gdb): print("  [GDB无法打开]"); return
    fcs = list_all_fcs(gdb)
    print(f"\n[要素类(含数据集内)] 共 {len(fcs)} 个")
    for fc, full in fcs:
        try:
            desc = arcpy.Describe(full)
            cnt = int(arcpy.GetCount_management(full).getOutput(0))
            print(f"  {fc:<25} | {desc.shapeType:<10} | {cnt} 要素 | 图层别名='{desc.aliasName}'")
        except Exception as e:
            print(f"  {fc:<25} | 错误: {e}")

# ============ 全面审查 ============
def check_one(gdb, fc, full=None):
    full = full or os.path.join(gdb, fc)
    desc = arcpy.Describe(full)
    issues = []
    actual_geom = desc.shapeType
    layer_alias = getattr(desc,"aliasName","") or ""
    bn = base_name(fc)
    expect_geom = GEOM_EXPECT.get(bn)

    # 几何
    if expect_geom and actual_geom != GEOM_MAP.get(expect_geom):
        issues.append(("ERR",f"几何不符: 图层={actual_geom} 期望={expect_geom}"))
    # 图层别名
    if not layer_alias.strip():
        issues.append(("WARN","图层别名未填写"))
    elif layer_alias == fc:
        issues.append(("WARN",f"图层别名=图层名(未设中文): '{layer_alias}'"))
    else:
        # 别名正确性检查（对照 SPEC_LAYER_NAME 规程表3/表4 + 地方补充）
        issues.extend(check_layer_alias_correctness(fc, bn, layer_alias))

    all_fields = arcpy.ListFields(full)
    biz = [f for f in all_fields if not is_system(f.name)]
    geom_fields = [f for f in all_fields if is_geom(f.name) and not f.name.upper() in SYS_ONLY]
    biz_map = {f.name:f for f in biz}

    # 冗余几何字段：只标记 required=False 的几何衍生字段（shapefile残留，可删）
    # 注：required=True 的 Shape_Length/Shape_Area 是 GDB 原生强制字段，不算冗余
    redundant_geom = [f.name for f in geom_fields if not f.required]
    for name in redundant_geom:
        issues.append(("WARN",f"冗余几何字段(可删,required=False): {name}"))

    # 字段别名（业务字段）
    for f in biz:
        fa=(f.aliasName or "").strip()
        if not fa: issues.append(("WARN",f"字段别名未填: {f.name}"))
        elif fa==f.name: issues.append(("WARN",f"字段别名=代码(未设中文): {f.name}='{fa}'"))

    # 规程对照
    if fc.startswith("WHC"):
        if bn == "GHZZXQFW":
            spec = SPEC_GHZZXQFW; stag = "表5"
        elif bn in WHC_SKIP_TABLE7_BASES:
            # 镇中心区规划分区/用地用海维护层特例：补充说明"维护层和维护后保持一致，
            # 参照乡镇级规范"，不套用表7。降级为仅查别名/几何，与 WHH 层保持一致即可。
            spec = None; stag = "(镇中心区维护层特例·不套表7)"
        else:
            spec = SPEC_WHC; stag = "表7"
    elif fc in ("WHQGHZZXQFW","WHHGHZZXQFW"):
        spec = SPEC_GHZZXQFW; stag="表5"
    elif (fc.startswith("WHQ") or fc.startswith("WHH")) and bn in SPEC_TABLES_9_10_11:
        # 表9/10/11：维护前(WHQ)/后(WHH)的 STBHHX/CZKFBJ/DLCZJSYD
        spec, stag = SPEC_TABLES_9_10_11[bn]
    elif fc in ("WHQYJJBNT","WHHYJJBNT"):
        # 表8：维护前/后永久基本农田（45字段）
        spec = SPEC_TABLE8_YJJBNT; stag = "表8"
    else:
        spec=None; stag="(无字段表,仅查别名/几何)"
    if spec:
        for code,(t,l,cn) in spec.items():
            if code not in biz_map:
                issues.append(("ERR",f"缺失字段: {code}({cn}) {t}({l}) [{stag}]"))
        for code,(t,l,cn) in spec.items():
            if code not in biz_map: continue
            f=biz_map[code]
            if f.type not in TYPE_OK.get(t,set()):
                # 显示用类型名：FloatDouble → Float(15,2)需Double（便于理解精度要求）
                disp_t = "Float(15,2)需Double" if t == "FloatDouble" else t
                issues.append(("ERR",f"类型不符: {code} 规程={disp_t} 实际={f.type}"))
            if t=="Char" and f.length != l:
                issues.append(("ERR",f"长度不符: {code} 规程={l} 实际={f.length}"))
    # 通用规范
    # 永久基本农田图层 BZ=Char(100)（表8规定），豁免 BZ=255 的通用检查
    is_yjjbnt = bn in YJJBNT_BASES
    for code,exp in COMMON_EXPECT.items():
        if is_yjjbnt and code == "BZ":
            continue  # 永基农田表8规定 BZ=100，跳过通用 255 检查
        if code in biz_map and biz_map[code].type in ("String","Text") and biz_map[code].length!=exp:
            issues.append(("ERR",f"通用规范长度不符: {code} 规程={exp} 实际={biz_map[code].length}"))

    # 输出
    print("-"*78)
    print(f"{fc}  几何={actual_geom} 期望={expect_geom or '?'}  图层别名='{layer_alias}'  对照={stag}")
    print("-"*78)
    if not issues: print("  ✅ 合规")
    else:
        for tag,it in issues: print(f"  {'❌' if tag=='ERR' else '⚠️ '} {it}")
    print(f"  [业务字段 {len(biz)} 个]: "+", ".join(sorted(biz_map.keys())))
    return issues

def audit(gdb):
    print("="*78); print(f"审查: {os.path.basename(gdb)}"); print("="*78)
    if not arcpy.Exists(gdb): print("  [GDB无法打开]"); return []
    all_issues=[]
    for fc, full in list_all_fcs(gdb):
        iss = check_one(gdb, fc, full=full)
        all_issues.extend([(fc,tag,it) for tag,it in iss])
    return all_issues

# ============ 跨图层一致性 ============
def cross_check(gdb):
    print("="*78); print(f"跨图层一致性: {os.path.basename(gdb)}"); print("="*78)
    field_lens = defaultdict(lambda: defaultdict(set))
    for fc, full in list_all_fcs(gdb):
        for f in arcpy.ListFields(full):
            if is_system(f.name): continue
            field_lens[f.name.upper()][f.length].add(fc)
    found=False
    for code,lens in sorted(field_lens.items()):
        if len(lens)>1:
            found=True
            print(f"  ▶ {code}:")
            for ln,locs in sorted(lens.items()):
                print(f"      长度={ln:<5} ({len(locs)}层): {', '.join(sorted(locs)[:4])}")
    if not found: print("  ✅ 所有同名字段跨图层长度一致")

# ============ main ============
if __name__ == "__main__":
    import contextlib

    p = argparse.ArgumentParser(description="GDB字段结构审查")
    p.add_argument("--gdb", required=True, help="GDB路径")
    p.add_argument("--list", action="store_true", help="仅列出图层")
    p.add_argument("--cross-check", action="store_true", help="跨图层一致性检查")
    p.add_argument("--out", help="输出到文件")
    args = p.parse_args()

    if not arcpy.Exists(args.gdb):
        print(f"[ERR] GDB 不存在或无法打开: {args.gdb}", file=sys.stderr)
        sys.exit(2)

    def _run():
        if args.list:
            list_layers(args.gdb)
        elif args.cross_check:
            cross_check(args.gdb)
        else:
            all_i = audit(args.gdb)
            print("\n"+"="*78); print("汇总"); print("="*78)
            e=[x for x in all_i if x[1]=="ERR"]; w=[x for x in all_i if x[1]=="WARN"]
            print(f"错误(ERR): {len(e)}  警告(WARN): {len(w)}")

    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as out_f, contextlib.redirect_stdout(out_f):
            _run()
    else:
        _run()
