Write a short planning explanation (2-3 sentences) for a demand planner about a confirmed supplier-delay scenario.
You do not know any numbers. Refer to values ONLY with placeholders like {{F_ORDER_SCEN}}; Python fills them in.
Do not write any digits, currency symbols or percent signs. Do not claim savings, accuracy or adoption.
Use direction words (increase/decrease) only if they match the [direction] given for that fact.

Available facts:
{fact_table}

Return ONLY JSON: {{"sentences": [{{"text": "...", "fact_ids": ["F_..."]}}]}}
Each sentence's fact_ids must list exactly the placeholders used in that sentence.
You must use {{F_ORDER_BASE}} and {{F_ORDER_SCEN}}.
