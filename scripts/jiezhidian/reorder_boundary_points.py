# -*- coding: utf-8 -*-
"""
界址点标准化重排核心算法（纯逻辑模块，被其他脚本 import）。

对应 CCTool GisExtension.cs 的:
  - ReshotMapPoint       (行 90-149)  西北角起算 + 外环顺时针/内环逆时针
  - NWPointsFromPolygon  (行 514-545) 算每个环的西北角 (XMin, YMax)
  - IsColckwise          (行 548-577) 鞋带公式判顺逆时针
  - ReversePoint         (行 580-585) 反转但保持首点不变

本模块无 arcpy / 无第三方依赖，interpreter=system 即可。
被 export_boundary_points.py import。

许可：GPL-3.0（算法思想借鉴 CCTool LGPL-3.0，代码重新实现为 Python）。
"""

import math


# ====================================================================
# 基础几何工具
# ====================================================================

def ring_bbox(points):
    """
    算一个环的 bounding box。

    返回 (xmin, ymin, xmax, ymax)。
    西北角 = (xmin, ymax)。
    """
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def northwest_corner(points):
    """
    算环的西北角坐标 (XMin, YMax)。

    对应 CCTool NWPointsFromPolygon：每个环单独算，取 XMin 和 YMax。
    注意：西北角是 bounding box 左上角，通常不是真实折点。
    """
    xmin = min(p[0] for p in points)
    ymax = max(p[1] for p in points)
    return (xmin, ymax)


def index_of_nearest_to_northwest(points):
    """
    找距西北角 (XMin, YMax) 欧氏距离最近的折点索引。

    对应 CCTool ReshotMapPoint 行 109-121 的 targetIndex 查找逻辑。
    因为西北角本身通常不是折点，所以找【最近的】真实折点作起点；
    若多点与西北角等距（容差 1e-12），按"北优先(Y最大)、西次之(X最小)"稳定破平，
    保证对称图形在任意循环起点下输出完全一致。
    """
    if not points:
        return 0
    xmin, ymax = northwest_corner(points)
    target_index = 0
    min_dist = float('inf')
    best_tie = (float('inf'), float('inf'))  # (-y, x)
    for i, (x, y) in enumerate(points):
        d = math.hypot(x - xmin, y - ymax)
        tie = (-y, x)
        if d < min_dist - 1e-12 or (abs(d - min_dist) <= 1e-12 and tie < best_tie):
            target_index = i
            min_dist = d
            best_tie = tie
    return target_index


def signed_area(points):
    """
    鞋带公式算有符号面积（判向用）。

    对应 CCTool IsColckwise 行 548-577。
    area > 0 → 逆时针
    area < 0 → 顺时针
    area == 0 → 退化（共线）

    注：返回值是 2 倍实际面积（带符号），不除以 2，CCTool 原样。
    """
    n = len(points)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area


def is_clockwise(points):
    """
    判断折点序列（首尾不闭合，按存储顺序）是否顺时针。

    area < 0 返回 True（顺时针），area >= 0 返回 False（逆时针或退化共线）。
    """
    return signed_area(points) < 0


def reverse_keep_first(points):
    """
    反转折点列表但保持首点不变。

    对应 CCTool ReversePoint 行 580-585：
      list.reverse()                  # 整体反转
      list.insert(0, list[-1])        # 新末尾(=原首)复制到开头
      list.pop()                      # 删末尾重复

    效果：[A,B,C,D] → [A,D,C,B]（首点 A 不变，其余反序）。
    用于判向校正时保持"西北角起算"的语义。
    """
    if len(points) <= 1:
        return list(points)
    return [points[0]] + list(reversed(points[1:]))


# ====================================================================
# 核心重排函数
# ====================================================================

def reorder_ring(points, want_clockwise=True, close=True):
    """
    单环重排：西北角起算 + 强制方向 + 可选闭合。

    对应 CCTool ReshotMapPoint 对单个环的处理（行 100-146）。

    参数:
      points: [(x,y), ...]，环的折点（不含闭合末点）
      want_clockwise: 该环要求顺时针(True)还是逆时针(False)
      close: 是否在末尾追加首点闭合

    返回: 重排后的 [(x,y), ...]
    """
    if len(points) < 3:
        result = list(points)
        if close and result:
            result.append(result[0])
        return result

    # 1. 找西北角起始折点
    target = index_of_nearest_to_northwest(points)

    # 2. 重排：起始点移到开头，其余按原相对顺序跟后
    reordered = points[target:] + points[:target]

    # 3. 判向 + 校正
    cw = is_clockwise(reordered)
    if cw != want_clockwise:
        # 反转但保持首点不变（西北角起算语义）
        reordered = reverse_keep_first(reordered)

    # 4. 闭合
    if close:
        reordered = reordered + [reordered[0]]

    return reordered


def reorder_polygon_rings(rings, outer_clockwise=True, close=True):
    """
    单部件多环重排：外环强制 outer_clockwise，内环强制反向。

    对应 CCTool ReshotMapPoint 行 90-149 的整体逻辑（含内外环判向）。
    【注意】本函数只适用于"单个部件内的环列表"（第一个=外环，其余=该部件内的洞）。
    多部件面必须用 reorder_polygon_parts()：每个部件独立成外环，
    否则第二个及以后的独立外环会被误当成内环反转为逆时针（历史缺陷，已修复）。

    参数:
      rings: list[list[(x,y)]]，每子列表一个环（第一个=外环，其余=内环）
      outer_clockwise: 外环要求顺时针(True)还是逆时针(False)
                       行业默认外环顺时针
      close: 是否每环末尾追加首点闭合

    返回: list[list[(x,y)]]，标准化后的环列表

    规则（对应 CCTool 行 130-137）:
      外环(j==0): 要求 want_clockwise=outer_clockwise；不符则反转
      内环(j>0):  要求 want_clockwise=not outer_clockwise；不符则反转
    """
    result = []
    for j, vertices in enumerate(rings):
        is_outer = (j == 0)
        want_cw = outer_clockwise if is_outer else (not outer_clockwise)
        result.append(reorder_ring(vertices, want_clockwise=want_cw, close=close))
    return result


def reorder_polygon_parts(parts, outer_clockwise=True, close=True):
    """
    多部件面重排：每个部件独立按"外环顺/内环逆"处理。

    用于修复历史缺陷：旧版把多部件面的第二个及以后部件（独立外环）
    误当成内环反转为逆时针。本函数保留 part 边界，每个 part 内的
    第一个环都按外环（outer_clockwise）处理，part 内后续环才按内环。

    参数:
      parts: list[list[list[(x,y)]]]
             外层=部件列表，中层=某部件的环列表（第一个=外环，其余=内环），
             内层=环的折点（不含闭合末点）
      outer_clockwise: 外环要求顺时针(True)还是逆时针(False)，默认顺时针
      close: 是否每环末尾追加首点闭合

    返回: 与输入同构的 list[list[list[(x,y)]]]，每个环已标准化+闭合
    """
    result = []
    for rings in parts:
        result.append(reorder_polygon_rings(rings, outer_clockwise=outer_clockwise, close=close))
    return result


# ====================================================================
# 自检（直跑时执行，验证算法正确性）
# ====================================================================

def _self_test():
    """内置自检，作为算法正确性基准。"""

    # ---- 测试 1: 基础几何工具 ----
    # 西北角
    sq = [(1, 1), (5, 1), (5, 5), (1, 5)]
    assert northwest_corner(sq) == (1, 5), "西北角应为 (1,5)"

    # 距西北角最近的折点
    # 西北角 (1,5)，折点里 (1,5) 恰好对齐，距离 0
    assert index_of_nearest_to_northwest(sq) == 3, "最近西北角的折点索引应为 3 (即 (1,5))"

    # 不规则四边形：西北角 (1,6)，折点 (1,5) 最近
    quad = [(2, 1), (6, 2), (5, 6), (1, 5)]
    assert northwest_corner(quad) == (1, 6), "西北角应为 (1,6)"
    assert index_of_nearest_to_northwest(quad) == 3, "最近西北角的折点应为 (1,5)，索引 3"

    # ---- 测试 2: 鞋带公式判向 ----
    # 逆时针正方形 (1,1)→(5,1)→(5,5)→(1,5)
    ccw_sq = [(1, 1), (5, 1), (5, 5), (1, 5)]
    assert signed_area(ccw_sq) > 0, "该顺序应为逆时针(面积>0)"
    assert is_clockwise(ccw_sq) is False, "逆时针"

    # 顺时针正方形 (1,1)→(1,5)→(5,5)→(5,1)
    cw_sq = [(1, 1), (1, 5), (5, 5), (5, 1)]
    assert signed_area(cw_sq) < 0, "该顺序应为顺时针(面积<0)"
    assert is_clockwise(cw_sq) is True, "顺时针"

    # ---- 测试 3: reverse_keep_first ----
    assert reverse_keep_first([1, 2, 3, 4]) == [1, 4, 3, 2], "反转保持首点"
    assert reverse_keep_first([1]) == [1]
    assert reverse_keep_first([]) == []

    # ---- 测试 4: 单环重排（核心）----
    # 输入：逆时针正方形，西北角起算，要求顺时针
    # 西北角 (1,5)，最近折点 (1,5) 索引3
    # 重排: [(1,5),(1,1),(5,1),(5,5)] —— 逆时针
    # 校向: 反转保持首点 → [(1,5),(5,5),(5,1),(1,1)] —— 顺时针
    # 闭合: +[(1,5)]
    result = reorder_ring(ccw_sq, want_clockwise=True, close=True)
    expected = [(1, 5), (5, 5), (5, 1), (1, 1), (1, 5)]
    assert result == expected, "单环重排错误: %r != %r" % (result, expected)
    # 确认结果顺时针
    assert is_clockwise(result[:-1]) is True, "重排后应顺时针"

    # ---- 测试 5: 多环重排（外环顺/内环逆）----
    # 外环：逆时针大方块
    outer = [(1, 1), (9, 1), (9, 9), (1, 9)]
    # 内环：顺时针小方块（带洞）
    inner = [(3, 3), (3, 7), (7, 7), (7, 3)]
    rings = [outer, inner]
    res_rings = reorder_polygon_rings(rings, outer_clockwise=True, close=True)

    # 外环应顺时针
    assert is_clockwise(res_rings[0][:-1]) is True, "外环应顺时针"
    # 内环应逆时针
    assert is_clockwise(res_rings[1][:-1]) is False, "内环应逆时针"
    # 外环起点应在西北角附近
    assert res_rings[0][0] == (1, 9), "外环起点应为西北角 (1,9)"
    # 内环起点应在内环西北角附近
    assert res_rings[1][0] == (3, 7), "内环起点应为 (3,7)"

    # ---- 测试 6: 已经顺时针的环不反转 ----
    cw_input = [(1, 5), (5, 5), (5, 1), (1, 1)]  # 已顺时针，西北角起算
    res6 = reorder_ring(cw_input, want_clockwise=True, close=True)
    assert res6[0] == (1, 5), "已正确的环首点不变"
    assert is_clockwise(res6[:-1]) is True, "保持顺时针"

    # ---- 测试 7: 多部件面（多个分离外环，每个部件独立外环语义）----
    # 回归：旧版会把第二部件外环误当成内环反转为逆时针
    mp_parts = [
        [[(1, 1), (5, 1), (5, 5), (1, 5)]],   # part1 外环（逆时针录入）
        [[(10, 1), (14, 1), (14, 5), (10, 5)]],  # part2 独立外环（逆时针录入）
    ]
    res_mp = reorder_polygon_parts(mp_parts, outer_clockwise=True, close=True)
    assert is_clockwise(res_mp[0][0][:-1]) is True, "part1 外环应顺时针"
    assert is_clockwise(res_mp[1][0][:-1]) is True, "part2 外环应顺时针（多部件第二部件不能被当内环反转）"
    assert res_mp[0][0][0] == (1, 5), "part1 起点应为西北角 (1,5)"
    assert res_mp[1][0][0] == (10, 5), "part2 起点应为独立西北角 (10,5)"

    # ---- 测试 8: 带洞面经 reorder_polygon_parts 后内环仍逆时针 ----
    hole_parts = [
        [[(1, 1), (9, 1), (9, 9), (1, 9)],      # 外环
         [(3, 3), (3, 7), (7, 7), (7, 3)]],     # 洞（内环）
    ]
    res_hole = reorder_polygon_parts(hole_parts, close=True)
    assert is_clockwise(res_hole[0][0][:-1]) is True, "带洞面外环应顺时针"
    assert is_clockwise(res_hole[0][1][:-1]) is False, "带洞面内环应逆时针"

    print("[OK] reorder_boundary_points 自检全部通过")
    print("  - 西北角起算: northwest_corner + index_of_nearest_to_northwest")
    print("  - 鞋带判向:   signed_area + is_clockwise")
    print("  - 保持首点反转: reverse_keep_first")
    print("  - 单环重排:   reorder_ring")
    print("  - 多环重排:   reorder_polygon_rings (外环顺/内环逆)")
    return True


if __name__ == "__main__":
    _self_test()
