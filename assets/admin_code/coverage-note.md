# 字典覆盖度说明

本文件说明 `assets/admin_code/county_data.json` 与 `assets/admin_code/township_data.json` 的覆盖范围与已知缺漏。

---

## 一、实测覆盖情况(2026-08-09 核验)

### county_data.json(县级)

- **总条目数**:3601 个县级区划(去重后仍 3601,无重复)
- **省级覆盖**:31 个省级行政区(拼音 key),无空省
  - beijing/tianjin/hebei/shanxi/neimenggu/liaoning/jilin/heilongjiang/shanghai/jiangsu/zhejiang/anhui/fujian/jiangxi/shandong/henan/hubei/hunan/guangdong/guangxi/hainan/chongqing/sichuan/guizhou/yunnan/xizang/shaanxi/gansu/qinghai/ningxia/xinjiang
- **各省县数分布**(节选):
  - 大省:四川 225 / 河南 216 / 河北 212 / 山东 185 / 湖南 163 / 广东 162
  - 中省:云南 153 / 黑龙江 152 / 安徽 151 / 江西 122 / 福建 102 / 陕西 127
  - 小省:海南 33 / 宁夏 32 / 青海 54 / 北京 17 / 天津 17 / 上海 17

### township_data.json(乡镇级)

- **总条目数**:39932 个乡镇/街道
- **省级覆盖**:30 个省级行政区(某省合并到其他 key)
- **各省乡镇数分布**(节选):
  - 大省:四川/山东/河南各数千乡镇
  - 直辖市:北京 349 / 天津 297 / 上海较少

---

## 二、关键县实测(全部命中)

| 代码 | 名称 | 状态 |
|------|------|------|
| 420921 | 湖北孝昌县 | OK |
| 110108 | 北京海淀区 | OK |
| 310115 | 上海浦东新区 | OK |
| 440304 | 深圳福田区 | OK |
| 540102 | 西藏拉萨城关区 | OK |
| 650102 | 新疆乌鲁木齐天山区 | OK |
| 659011 | 新疆新星市(2021 设立) | OK |

---

## 三、已知缺漏(使用时注意)

### 3.1 港澳台未收录

| 代码 | 名称 | 状态 |
|------|------|------|
| 710000 | 台湾省 | 缺失 |
| 810000 | 香港特别行政区 | 缺失 |
| 820000 | 澳门特别行政区 | 缺失 |

**说明**:CCTool 字典聚焦大陆行政区划。涉及港澳台的项目(罕见),用户需另查民政部公开数据。

### 3.2 数据时效性

- **数据时间点**:约 2021-2022 年
- **已含**:2021 年新设立的新疆新星市(659011)、新疆兵团师市(659006-659010)
- **可能未含**:2022 年后的区划调整(县改区/新设县级市/乡镇撤并)
  - 如遇查不到的县/乡镇,优先怀疑是近年区划调整,查民政部最新数据核对

### 3.3 乡镇层更易过期

乡镇级行政区划撤并频繁(如乡改镇、镇改街道)。如遇:
- 查到代码但名称对不上 → 可能已更名
- 查不到代码 → 可能已合并到其他乡镇

建议核对当地最新行政区划。

---

## 四、数据更新方法

如需更新字典到最新区划:

1. 从民政部或 `modood/Administrative-divisions-of-China`(GitHub,MIT)获取最新 JSON
2. 转成本 skill 的结构:`{省拼音: {代码: 名称}}`(两级:county 级 6 位、township 级 9 位)
3. 覆盖 `assets/admin_code/county_data.json` 与 `assets/admin_code/township_data.json`
4. 脚本无需改动(读取结构未变)

更新后在 `coverage-note.md` 注明新数据时间点。

---

## 五、协议

字典数据源自 CCTool 项目,LGPL-3.0 协议。详见 `assets/admin_code/lgpl-notice.txt`。
