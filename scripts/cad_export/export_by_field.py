# -*- coding: utf-8 -*-
"""
按字段分层导出 CAD(备选脚本,使用 arcpy.conversion.ExportCAD)。

简化版导出:不保留渲染颜色和填充,仅按指定字段(默认 Layer 字段)分层导出 DWG/DXF。
适合"只要分层不要填充"的数据交换/入库场景。

技术路线:arcpy(Pro 内置或 anaconda arcpy 环境)。
对应 CCTool 的 Export2CAD.cs + Export2CADPlus.xaml.cs(标准 ExportCAD 封装)。

依赖(arcpy):
    使用 ArcGIS Pro 内置 ArcPy Python 环境执行
    脚本本身不 import arcpy 顶部,在函数内 import 避免在非 arcpy 环境导入即崩

用法:
    python export_by_field.py --input D:/x.gdb/图层名 --output D:/out.dwg \
        [--field Layer] [--prefix ""] [--mid "_"] [--suffix ""] [--combine-field ""]

说明:
    --input  : 输入图层(GDB路径:图层名 或 数据集路径)。必须能被 arcpy 识别
    --output : 输出 DWG/DXF 路径(.dwg 或 .dxf)
    --field  : CAD 图层字段名,默认 Layer。若不存在会自动添加并按下面的拼接规则计算
    --prefix/--mid/--suffix : Layer 字段的拼接模板,形如 prefix + str(field1) + mid + str(field2) + suffix
    --combine-field : 参与拼接的第二个字段(可选)。第一个字段用 --field

退出码:0=成功, 1=参数错, 2=运行错
对应 CCTool Export2CADPlus.xaml.cs 的 txtFront/txtMid/txtBack + field01/field02 逻辑。
"""
import sys
import os
import argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main():
    ap = argparse.ArgumentParser(description="按字段分层导出 CAD(arcpy ExportCAD,无填充)")
    ap.add_argument("--input", required=True, help="输入图层:GDB路径:图层名 或 要素类路径")
    ap.add_argument("--output", required=True, help="输出 DWG/DXF 路径")
    ap.add_argument("--field", default="Layer", help="CAD 图层字段名,默认 Layer")
    ap.add_argument("--prefix", default="", help="Layer 字段拼接前缀")
    ap.add_argument("--mid", default="", help="两字段间的分隔")
    ap.add_argument("--suffix", default="", help="Layer 字段拼接后缀")
    ap.add_argument("--combine-field", default="", help="参与拼接的第二字段(可选)")
    args = ap.parse_args()

    in_layer = args.input
    out_path = args.output
    if not out_path.lower().endswith((".dwg", ".dxf")):
        sys.stderr.write("[ERR] --output 必须是 .dwg 或 .dxf\n")
        sys.exit(1)

    out_dir = os.path.dirname(os.path.abspath(out_path))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    # 函数内 import arcpy(避免在无 arcpy 环境导入即崩)
    try:
        import arcpy
    except ImportError:
        sys.stderr.write("[ERR] 无 arcpy。请使用 ArcGIS Pro 内置 ArcPy Python 执行本脚本\n")
        sys.exit(2)

    # 标准化输入路径:把 "gdb:layer" 冒号语法转成 arcpy 认的 "gdb/layer"
    # (geopandas 接受 path:layer,但 arcpy 要正斜杠路径)
    in_layer_norm = in_layer
    if ":" in in_layer:
        # 排除开头盘符(如 D:)
        colon_idx = -1
        for i, c in enumerate(in_layer):
            if c == ":" and i != 1:
                colon_idx = i
        if colon_idx > 0:
            src = in_layer[:colon_idx]
            layer_part = in_layer[colon_idx + 1:].strip()
            if layer_part:
                in_layer_norm = src.rstrip("\\/") + "/" + layer_part
    in_layer = in_layer_norm
    print(f"--> 输入(arcpy 路径): {in_layer}")

    # 1. 判断是否需要计算 Layer 字段
    need_calc = bool(args.prefix or args.mid or args.suffix or args.combine_field)
    field_name = args.field
    combine_field = args.combine_field

    # 2. 检查字段存在性
    try:
        exist_fields = [f.name for f in arcpy.ListFields(in_layer)]
    except Exception as e:
        sys.stderr.write(f"[ERR] 无法读取字段列表(图层路径错?): {e}\n")
        sys.exit(2)

    # 3. 添加 Layer 字段(若需要且不存在)
    if need_calc and field_name not in exist_fields:
        print(f"--> 添加字段 {field_name}")
        try:
            arcpy.AddField_management(in_layer, field_name, "TEXT", field_length=255)
        except Exception as e:
            sys.stderr.write(f"[ERR] AddField 失败: {e}\n")
            sys.exit(2)

    # 4. 计算 Layer 字段(拼接)
    if need_calc:
        # 构造表达式: 'prefix' + str(!field1!) + 'mid' + str(!combine_field!) + 'suffix'
        parts = []
        parts.append(repr(args.prefix))
        parts.append(f"str(!{field_name}!)")
        if combine_field:
            if combine_field not in exist_fields:
                sys.stderr.write(f"[ERR] 组合字段不存在: {combine_field}\n")
                sys.exit(1)
            parts.append(repr(args.mid))
            parts.append(f"str(!{combine_field}!)")
        parts.append(repr(args.suffix))
        expression = " + ".join(parts)
        print(f"--> 计算 {field_name} = {expression}")
        try:
            arcpy.CalculateField_management(in_layer, field_name, expression, "PYTHON3")
        except Exception as e:
            sys.stderr.write(f"[ERR] CalculateField 失败: {e}\n")
            sys.exit(2)

    # 5. ExportCAD
    # arcpy.conversion.ExportCAD(in_features, Output_Type, Output_File, ...)
    # Output_Type: DWG_R2018 / DWG_R2013 / DWG_R2010 / DXF_R2018 等
    ext = os.path.splitext(out_path)[1].lower()
    out_type = "DWG_R2018" if ext == ".dwg" else "DXF_R2018"

    print(f"--> 导出 CAD: {out_type} -> {out_path}")
    try:
        arcpy.conversion.ExportCAD(
            in_features=in_layer,
            Output_Type=out_type,
            Output_File=out_path,
            Ignore_FileNames="Ignore_Filenames_in_Tables",
            Append_To_Existing="Overwrite_Existing_Files"
        )
    except Exception as e:
        sys.stderr.write(f"[ERR] ExportCAD 失败: {e}\n")
        sys.exit(2)

    if os.path.isfile(out_path):
        size = os.path.getsize(out_path)
        print(f"\n[OK] CAD 已生成: {out_path}")
        print(f"[OK] 文件大小: {size:,} 字节")
        print(f"[OK] 类型: {out_type}")
        if need_calc:
            print(f"[OK] 按 {field_name} 字段分层(无渲染填充)")
        sys.exit(0)
    else:
        sys.stderr.write(f"[ERR] 输出文件不存在: {out_path}\n")
        sys.exit(2)


if __name__ == "__main__":
    main()
