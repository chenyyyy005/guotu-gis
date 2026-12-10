# -*- coding: utf-8 -*-
"""生成 gdb_audit 模块的 dicts.json（四张代码表）。

一次性生成器：从同 Skill 内各字典源提取字典，输出 scripts/gdb_audit/dicts.json。
用法: python build_dicts.py [输出路径]
"""
import sys, os, json

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

OUT_DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dicts.json")

# ---- 1. 规划分区代码表（代码表22，用户提供）----
GHFQDM = {
    "100": "生态保护区", "200": "生态控制区", "300": "农田保护区",
    "400": "城镇发展区", "410": "城镇集中建设区", "411": "居住生活区",
    "412": "综合服务区", "413": "商业商务区", "414": "工业发展区",
    "415": "物流仓储区", "416": "绿地休闲区", "417": "交通枢纽区",
    "418": "战略预留区", "420": "城镇弹性发展区", "430": "特别用途区",
    "500": "乡村发展区", "510": "村庄建设区", "520": "一般农业区",
    "530": "林业发展区", "540": "牧业发展区",
    "600": "海洋发展区", "610": "渔业用海区", "620": "交通运输用海区",
    "630": "工矿通信用海区", "640": "游憩用海区", "650": "特殊用海区",
    "660": "海洋预留区", "700": "矿产能源发展区",
}

# ---- 2. 三调地类编码表（源: scripts/sandiao/build_dlbm_dict.py 的 DLBM_ALL）----
_SCRIPTS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SKILL_ROOT = os.path.dirname(_SCRIPTS_ROOT)
_SD = os.path.join(_SCRIPTS_ROOT, "sandiao", "build_dlbm_dict.py")
DLBM = {}
if os.path.exists(_SD):
    ns = {}
    with open(_SD, encoding="utf-8") as f:
        exec(compile(f.read(), _SD, "exec"), ns)
    DLBM = dict(ns.get("DLBM_ALL", {}))
else:
    print("[WARN] 未找到三调字典源，DLBM 留空", file=sys.stderr)

# ---- 3. 用地用海分类表（源: scripts/ydyh/build_ydyh_dict.py 的 YDYH_NEW_LONG）----
_YD = os.path.join(_SCRIPTS_ROOT, "ydyh", "build_ydyh_dict.py")
YDYHFL = {}
if os.path.exists(_YD):
    ns = {}
    with open(_YD, encoding="utf-8") as f:
        exec(compile(f.read(), _YD, "exec"), ns)
    YDYHFL = dict(ns.get("YDYH_NEW_LONG", {}))
else:
    print("[WARN] 未找到用地用海字典源，YDYHFL 留空", file=sys.stderr)

# ---- 4. 县级行政区代码表（源: assets/admin_code/county_data.json）----
_CD = os.path.join(_SKILL_ROOT, "assets", "admin_code", "county_data.json")
XZQDM = {}
if os.path.exists(_CD):
    with open(_CD, encoding="utf-8") as f:
        raw = json.load(f)
    # county_data.json 结构: {"beijing": {"110115": "大兴区", ...}, ...}
    for prov in raw.values():
        if isinstance(prov, dict):
            XZQDM.update({str(k): str(v) for k, v in prov.items()})
else:
    print("[WARN] 未找到行政区字典源，XZQDM 留空", file=sys.stderr)

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else OUT_DEFAULT
    out_dir = os.path.dirname(os.path.abspath(out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    data = {"GHFQDM": GHFQDM, "DLBM": DLBM, "YDYHFL": YDYHFL, "XZQDM": XZQDM}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("[OK] dicts.json 生成: %s" % out)
    print("  GHFQDM=%d 条  DLBM=%d 条  YDYHFL=%d 条  XZQDM=%d 条" %
          (len(GHFQDM), len(DLBM), len(YDYHFL), len(XZQDM)))
    # 完整性自检（失败时返回清晰错误码，不抛裸 AssertionError）
    checks = [
        ("GHFQDM", "410" in GHFQDM and GHFQDM["410"] == "城镇集中建设区", "GHFQDM 抽样失败"),
        ("DLBM", DLBM.get("0101") == "水田", "DLBM 抽样失败（检查 scripts/sandiao/build_dlbm_dict.py）"),
        ("YDYHFL", YDYHFL.get("010100") == "水田", "YDYHFL 抽样失败（检查 scripts/ydyh/build_ydyh_dict.py）"),
        ("XZQDM", XZQDM.get("110101") == "东城区" or len(XZQDM) > 0, "XZQDM 抽样失败（检查 assets/admin_code/county_data.json）"),
    ]
    failed = [msg for _name, ok, msg in checks if not ok]
    if failed:
        for msg in failed:
            print(f"[ERR] {msg}", file=sys.stderr)
        sys.exit(1)
    print("[OK] 四表抽样自检通过")

if __name__ == "__main__":
    main()
