# -*- coding: utf-8 -*-
r"""
GDB 备份脚本（用 arcpy.Copy_management 保证结构完整）
用法:
  # 备份单个GDB到指定目录
  python backup_gdb.py --src "路径\xxx.gdb" --dst "备份目录"
  # 备份单个GDB到指定完整路径
  python backup_gdb.py --src "路径\xxx.gdb" --dst "备份目录\xxx_bak.gdb"
  # 备份多个GDB（同一目录下所有.gdb）
  python backup_gdb.py --src-dir "源目录" --dst "备份目录"
"""
import arcpy, os, sys, argparse, shutil
try: sys.stdout.reconfigure(encoding='utf-8')
except: pass

def backup_one(src, dst):
    print(f"备份: {os.path.basename(src)}")
    if not arcpy.Exists(src):
        print(f"  ❌ 源GDB不存在: {src}")
        return False
    # 若dst是目录，则用源GDB名作为目标名
    if os.path.isdir(dst) or not dst.lower().endswith(".gdb"):
        os.makedirs(dst, exist_ok=True)
        dst = os.path.join(dst, os.path.basename(src))
    if os.path.exists(dst):
        print(f"  目标已存在，先删除: {dst}")
        shutil.rmtree(dst)
    try:
        arcpy.Copy_management(src, dst)
        # 验证
        arcpy.env.workspace = dst
        n_fc = len(arcpy.ListFeatureClasses())
        n_tbl = len(arcpy.ListTables())
        print(f"  ✅ 完成 | {n_fc} 要素类 + {n_tbl} 表")
        return True
    except Exception as e:
        print(f"  ❌ 备份失败: {e}")
        return False

def main():
    p = argparse.ArgumentParser(description="GDB备份")
    p.add_argument("--src", help="源GDB完整路径")
    p.add_argument("--src-dir", help="源目录（备份目录下所有.gdb）")
    p.add_argument("--dst", required=True, help="目标目录或完整路径")
    args = p.parse_args()

    if args.src_dir:
        gdbs = [os.path.join(args.src_dir, d) for d in os.listdir(args.src_dir)
                if d.lower().endswith(".gdb") and os.path.isdir(os.path.join(args.src_dir, d))]
        if not gdbs:
            print(f"目录下未找到.gdb: {args.src_dir}")
            return
        for g in gdbs:
            backup_one(g, args.dst)
    elif args.src:
        backup_one(args.src, args.dst)
    else:
        print("必须指定 --src 或 --src-dir")

if __name__ == "__main__":
    main()
