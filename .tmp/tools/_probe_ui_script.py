import pandas as pd
import streamlit as st

tabs = st.tabs(["A"])
with tabs[0]:
    st.metric("总数", 4)
    df = pd.DataFrame([{"工单": "J1", "报工完成率": 0.5}])
    st.dataframe(df, column_config={"报工完成率": st.column_config.ProgressColumn("报工完成率", format="percent", min_value=0.0, max_value=1.0)})
