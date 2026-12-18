# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r"决赛\software")
import resource_data as rd

erows = [
    ["主要加工设备清单（合成样例，虚构）"],
    ["序号", "设备名称", "设备编号", "品牌", "数量", "设备型号", "行程范围", "备注", "隶属车间"],
    ["1", "加工中心", "EQ-A、B", "品牌X", "2", "M-1", "500x400", "合成备注", "精工车间"],
    ["2", "锯床", "EQ-C", "品牌Y", "1", "GB-1", "", "", "钳工"],
    ["", "", "", "", "", "", "", "", ""],
    ["3", "车铣复合", "", "", "", "MT-1", "中心孔通46", "", "车铣车间"],
]
items, meta = rd.parse_equipment(erows, "t")
print(meta)
for e in items:
    print(e.row, repr(e.category), repr(e.code), repr(e.qty), e.missing)
