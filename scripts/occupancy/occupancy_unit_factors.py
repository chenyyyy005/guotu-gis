# -*- coding: utf-8 -*-
"""
三区三线占用分析 —— 面积单位换算系数表（纯逻辑模块，被其他脚本 import）。

CCTool SQSXStatistics 的单位约定：
  - 投影面积  !shape.area!          （投影坐标系下 = 平方米）
  - 椭球面积  !shape.geodesicarea!  （椭球面上的面积，更接近图斑面积）
  - 单位系数是【除数】：面积 / 系数 = 目标单位面积

约定来源：CCTool SQSXStatistics.xaml.cs:130-137 的 unit_xs 定义。
本模块无 arcpy / 无第三方依赖，interpreter=system 即可。

许可：GPL-3.0（系数表为公开度量衡换算常识）。
"""

# 单位名 -> 除数（面积【平方米】除以此数 = 该单位的数值）
UNIT_DIVISOR = {
    "平方米": 1.0,
    "公顷": 10000.0,
    "平方公里": 1000000.0,
    "亩": 2000.0 / 3.0,
}

# 中文单位 -> 英文/科学记法（日志/表头备选）
UNIT_LABEL = {
    "平方米": "m2",
    "公顷": "ha",
    "平方公里": "km2",
    "亩": "mu",
}

# SQSXStatistics 内置默认：耕地地类（永农扣田坎的对象）
# 来源：SQSXStatistics.xaml.cs:331,365 的 CheckFieldValueEmpty 第三参 SQL
GAN_DI_DLMC = ("旱地", "水田", "水浇地")


def get_divisor(unit):
    """取单位除数；未知单位默认 1.0（平方米）并打印警告。"""
    if unit in UNIT_DIVISOR:
        return UNIT_DIVISOR[unit]
    print("[WARN] 未知面积单位 %r，按平方米(除数=1)处理" % unit)
    return 1.0


def convert_area(area_sqm, unit):
    """把平方米数值换算成目标单位（除以系数）。"""
    return float(area_sqm) / get_divisor(unit)


# ====================================================================
# 表头占位符（与 CCTool Excel 模板 【模板】三区三线指标汇总表.xlsx 一致）
# 模板表头原文为：'城镇开发边界面积(@@@@)'，'@@@@' 运行时替换为单位名。
# ====================================================================
HEADER_PLACEHOLDER = "@@@@"


def make_header(col_name, unit):
    """生成列名，如 '城镇开发边界面积(公顷)'。"""
    return "%s(%s)" % (col_name, unit)


# ====================================================================
# 三线定义（key=内部名，value=(中文全称, 模板列标题前缀, Excel目标列号)）
# Excel 列号对齐【模板】三区三线指标汇总表.xlsx 的 C/D/E = 3/4/5 列（1-based）。
# 注：CCTool AttributeMapperDouble 用 0-based（B=1, C=2, D=3, E=4），
#     这里给 1-based 给 openpyxl ws.cell 用；脚本内部换算时注意。
# ====================================================================
THREE_LINES = {
    "kfbj": {"cn": "城镇开发边界", "header_prefix": "城镇开发边界面积",
             "excel_col_1based": 3, "deduct_kcxs": False},
    "jbnt": {"cn": "永久基本农田", "header_prefix": "永久基本农田面积",
             "excel_col_1based": 4, "deduct_kcxs": True},
    "sthx": {"cn": "生态保护红线", "header_prefix": "生态保护红线面积",
             "excel_col_1based": 5, "deduct_kcxs": False},
}


# ====================================================================
# 自检（直跑时执行，便于在标准 Python 环境中验证模块完整性）
# ====================================================================
def _self_test():
    assert abs(get_divisor("亩") - (2000.0 / 3.0)) < 1e-9
    assert abs(convert_area(10000.0, "公顷") - 1.0) < 1e-9
    assert abs(convert_area(10000.0, "亩") - 15.0) < 1e-9
    assert abs(convert_area(2000.0 / 3.0, "亩") - 1.0) < 1e-9
    assert make_header("城镇开发边界面积", "公顷") == "城镇开发边界面积(公顷)"
    assert THREE_LINES["jbnt"]["deduct_kcxs"] is True
    assert THREE_LINES["kfbj"]["deduct_kcxs"] is False
    assert THREE_LINES["sthx"]["deduct_kcxs"] is False
    print("[OK] occupancy_unit_factors 自检通过")
    print("  单位除数表:", UNIT_DIVISOR)
    print("  三线定义:")
    for k, v in THREE_LINES.items():
        print("    %s: %s, Excel列=%d, 扣田坎=%s" %
              (k, v["cn"], v["excel_col_1based"], v["deduct_kcxs"]))
    return True


if __name__ == "__main__":
    _self_test()
