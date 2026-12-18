# -*- coding: utf-8 -*-
"""10b-1 UI 探针：AppTest 走签收、选工序、开工、冲突。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_store as ps
import workshop_store as wst
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out10b1"
OUT.mkdir(parents=True, exist_ok=True)
db = OUT / "probe_ui.sqlite3"
if db.exists():
    db.unlink()
ps.DB_PATH = db
CASE_A, CASE_B = dp.CASE_A, dp.CASE_B

for i, (case, kind) in enumerate([(CASE_A, "worker"), (CASE_B, "device"), (CASE_A, None)], start=1):
    out = dp.run_compare(case)
    row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"]) if kind else dp.base_row(out["base"])
    ps.publish_version(case_code="A" if case == CASE_A else "B", case_label=case,
                       run_id=f"probe-{i}", row=row, base=out["base"], reason="探针",
                       db_path=db, now=f"2026-12-17T10:0{i}:00+08:00")


def scene_tab(at):
    return at.tabs[-1]


def all_text(at):
    t = scene_tab(at)
    parts = []
    for group in (t.markdown, t.caption, t.error, t.info, t.success, t.warning):
        parts.extend(e.value for e in group if isinstance(e.value, str))
    return "\n".join(parts)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def has_btn(at, key):
    return any(b.key == key for b in at.button)


def show_at(tag, at):
    print(f"--- {tag} exc={[e.value for e in at.exception]}")
    print("buttons:", [(b.key, b.label) for b in at.button])
    print("selectboxes:", [(s.key, getattr(s, "value", None), len(getattr(s, "options", []))) for s in at.selectbox])
    t = scene_tab(at)
    print("errors:", [e.value for e in t.error])
    print("success:", [e.value for e in t.success][:4])


at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
at.run()
next(r for r in at.radio if r.key == "sch_scene").set_value(ws.SCENE_WORKSHOP).run()
show_at("enter workshop", at)
print("txt head:", all_text(at)[:500])

print("sign button label:", btn(at, "workshop_sign_btn").label if has_btn(at, "workshop_sign_btn") else None)
s = sb(at, "workshop_start_sel")
print("start sel options:", s.options)
print("start sel value:", s.value)

# 未签收尝试开工：选 J1#20 再点击
s.set_value("3|J1|20").run()
show_at("after select J1#20", at)
if has_btn(at, "workshop_start_btn"):
    btn(at, "workshop_start_btn").click().run()
    show_at("after unsigned start click", at)
    print("db starts:", wst.starts_for_version(3, db))

# 签收
btn(at, "workshop_sign_btn").click().run()
show_at("after sign click", at)
print("signoff:", wst.get_signoff(3, db))
print("txt:", all_text(at)[-900:])

# 选 J1#20 再开工
sb(at, "workshop_start_sel").set_value("3|J1|20").run()
btn(at, "workshop_start_btn").click().run()
show_at("after start J1#20", at)
print("db starts:", wst.starts_for_version(3, db))
df = next(d for d in scene_tab(at).dataframe if list(d.value.columns) == list(ws.DISPLAY_COLS))
print(df[["工单", "工序号", "计划状态", "冻结", "报工状态", "实际开工时间"]].to_string())
print("txt tail:", all_text(at)[-1200:])

# 选 J2#20 → 冲突
sb(at, "workshop_start_sel").set_value("3|J2|20").run()
btn(at, "workshop_start_btn").click().run()
show_at("after conflict J2#20", at)
print("db starts:", wst.starts_for_version(3, db))
