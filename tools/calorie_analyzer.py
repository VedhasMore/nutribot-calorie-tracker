"""
tools/calorie_analyzer.py
Handles: analyze_food, suggest_next_meal
Uses GraphRAG to enrich responses with knowledge-graph context.
"""

from __future__ import annotations

import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import date
from tracing.langfuse_tracer import traced_tool, trace_graph_rag


class CalorieAnalyzer:
    def __init__(self, db) -> None:
        self.db = db

    @traced_tool
    async def analyze(self, user_id: str, args: dict) -> str:
        items = args.get("items", [])
        today = date.today().isoformat()

        totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
        for item in items:
            for k in totals:
                totals[k] += float(item.get(k, 0))

        food_names = " ".join(i.get("food", "") for i in items)
        graph_hits = self.db.graph_search(food_names, top_k=3)
        trace_graph_rag(user_id, food_names, graph_hits)

        lines = ["🔍 **Food Analysis** _(not logged)_", ""]
        for item in items:
            lines.append(
                f"  • {item.get('quantity', '')} {item.get('unit', '')} {item.get('food', '')} "
                f"— {item.get('calories', 0):.0f} kcal "
                f"| P:{item.get('protein_g', 0):.1f}g C:{item.get('carbs_g', 0):.1f}g F:{item.get('fat_g', 0):.1f}g"
            )
        lines += [
            "",
            f"**Total:** {totals['calories']:.0f} kcal "
            f"| P:{totals['protein_g']:.1f}g C:{totals['carbs_g']:.1f}g F:{totals['fat_g']:.1f}g",
        ]

        if graph_hits:
            lines += ["", "📊 **Knowledge Graph Context** (GraphRAG):"]
            for hit in graph_hits[:2]:
                tags     = hit.get("tags", "[]")
                tag_list = json.loads(tags) if isinstance(tags, str) else tags
                lines.append(
                    f"  ≈ {hit.get('food', '?')} ({hit.get('calories_per_100g', '?')} kcal/100g) "
                    f"| {', '.join(tag_list[:3])}"
                )

        goals = self.db.get_goals(user_id)
        meals = self.db.get_meals_for_date(user_id, today)
        eaten = sum(m.get("total_calories", 0) for m in meals)
        if goals:
            budget = goals.get("calories", 0)
            after  = eaten + totals["calories"]
            emoji  = "⚠️" if after > budget else "✅"
            lines += ["", f"{emoji} If logged: {after:.0f} / {budget:.0f} kcal ({'over' if after > budget else 'within'} budget)"]

        return "\n".join(lines)

    @traced_tool
    async def suggest_next_meal(self, user_id: str, meal_type: str) -> str:
        today  = date.today().isoformat()
        goals  = self.db.get_goals(user_id) or {}
        meals  = self.db.get_meals_for_date(user_id, today)

        eaten_cal = sum(m.get("total_calories", 0) for m in meals)
        eaten_p   = sum(m.get("total_protein",  0) for m in meals)
        eaten_c   = sum(m.get("total_carbs",    0) for m in meals)
        eaten_f   = sum(m.get("total_fat",      0) for m in meals)

        goal_cal = goals.get("calories",  2000)
        goal_p   = goals.get("protein_g", 150)
        goal_c   = goals.get("carbs_g",   250)
        goal_f   = goals.get("fat_g",     65)

        remain_cal = max(goal_cal - eaten_cal, 0)
        remain_p   = max(goal_p   - eaten_p,   0)
        remain_c   = max(goal_c   - eaten_c,   0)
        remain_f   = max(goal_f   - eaten_f,   0)

        query      = f"{meal_type} food high protein {remain_p:.0f}g remaining calories {remain_cal:.0f}"
        graph_hits = self.db.graph_search(query, top_k=5)
        trace_graph_rag(user_id, query, graph_hits)

        lines = [
            f"🍽️ **Remaining Budget for {meal_type.title()}**", "",
            f"Calories: **{remain_cal:.0f} kcal remaining**",
            f"Protein: {remain_p:.0f}g | Carbs: {remain_c:.0f}g | Fat: {remain_f:.0f}g",
        ]

        if graph_hits:
            lines += ["", "💡 **Suggested foods** (from Knowledge Graph):"]
            for hit in graph_hits[:4]:
                tags     = hit.get("tags", "[]")
                tag_list = json.loads(tags) if isinstance(tags, str) else tags
                lines.append(
                    f"  • {hit['food']} — {hit['calories_per_100g']} kcal/100g, "
                    f"P:{hit['protein_g']}g [{', '.join(tag_list[:2])}]"
                )

        lines += ["", "_Based on remaining budget above, suggest a balanced meal for this user._"]
        return "\n".join(lines)
