"""
tools/daily_summary.py
Handles: get_daily_summary, get_remaining_budget, get_weekly_report
"""

from __future__ import annotations

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import date, timedelta
from tracing.langfuse_tracer import traced_tool


def _bar(current: float, goal: float, width: int = 20) -> str:
    if goal <= 0:
        return "N/A"
    ratio  = min(current / goal, 1.0)
    filled = round(ratio * width)
    return "█" * filled + "░" * (width - filled) + f" {current:.0f}/{goal:.0f}"


class DailySummary:
    def __init__(self, db) -> None:
        self.db = db

    @traced_tool
    async def get_summary(self, user_id: str, target_date: str | None) -> str:
        d     = target_date or date.today().isoformat()
        meals = self.db.get_meals_for_date(user_id, d)
        goals = self.db.get_goals(user_id) or {}
        water = self.db.get_water_for_date(user_id, d)

        total_cal = sum(m.get("total_calories", 0) for m in meals)
        total_p   = sum(m.get("total_protein",  0) for m in meals)
        total_c   = sum(m.get("total_carbs",    0) for m in meals)
        total_f   = sum(m.get("total_fat",      0) for m in meals)

        lines = [
            f"📊 **Daily Summary — {d}**", "",
            f"🔥 Calories:  {_bar(total_cal, goals.get('calories', 0))}",
            f"🥩 Protein:   {_bar(total_p,   goals.get('protein_g', 0))} g",
            f"🌾 Carbs:     {_bar(total_c,   goals.get('carbs_g',   0))} g",
            f"🧈 Fat:       {_bar(total_f,   goals.get('fat_g',     0))} g",
            f"💧 Water:     {_bar(water / 1000, 3.0)} L",
            "", "**Meals logged:**",
        ]

        if not meals:
            lines.append("  _(no meals yet today)_")
        else:
            for m in sorted(meals, key=lambda x: x.get("meal_type", "")):
                items_str = ", ".join(i.get("food", "?") for i in m.get("items", []))
                lines.append(
                    f"  [{m.get('meal_type', '?').upper()}] {items_str} "
                    f"— {m.get('total_calories', 0):.0f} kcal  (ID: {m.get('meal_id', '?')[:8]})"
                )

        return "\n".join(lines)

    @traced_tool
    async def get_remaining(self, user_id: str, target_date: str | None) -> str:
        d     = target_date or date.today().isoformat()
        meals = self.db.get_meals_for_date(user_id, d)
        goals = self.db.get_goals(user_id) or {}

        eaten_cal = sum(m.get("total_calories", 0) for m in meals)
        eaten_p   = sum(m.get("total_protein",  0) for m in meals)
        eaten_c   = sum(m.get("total_carbs",    0) for m in meals)
        eaten_f   = sum(m.get("total_fat",      0) for m in meals)

        rem_cal = max(goals.get("calories",  2000) - eaten_cal, 0)
        rem_p   = max(goals.get("protein_g", 150)  - eaten_p,   0)
        rem_c   = max(goals.get("carbs_g",   250)  - eaten_c,   0)
        rem_f   = max(goals.get("fat_g",     65)   - eaten_f,   0)

        status = "✅ On track!" if rem_cal > 0 else "⚠️ Over budget!"
        return (
            f"💰 **Remaining Budget — {d}**  {status}\n\n"
            f"Calories: **{rem_cal:.0f} kcal** remaining\n"
            f"Protein: {rem_p:.0f}g | Carbs: {rem_c:.0f}g | Fat: {rem_f:.0f}g"
        )

    @traced_tool
    async def get_weekly_report(self, user_id: str, end_date: str | None) -> str:
        end   = end_date or date.today().isoformat()
        start = (date.fromisoformat(end) - timedelta(days=6)).isoformat()
        meals = self.db.get_meals_date_range(user_id, start, end)
        goals = self.db.get_goals(user_id) or {}
        g_cal = goals.get("calories", 2000)

        by_date: dict[str, dict] = {}
        for m in meals:
            d = m.get("date", "")
            if d not in by_date:
                by_date[d] = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0}
            by_date[d]["calories"] += m.get("total_calories", 0)
            by_date[d]["protein"]  += m.get("total_protein",  0)
            by_date[d]["carbs"]    += m.get("total_carbs",    0)
            by_date[d]["fat"]      += m.get("total_fat",      0)

        lines = [
            f"📅 **Weekly Report** ({start} → {end})", "",
            f"{'Date':<12} {'Cal':>6} {'Goal':>6} {'%':>5} {'P':>5} {'C':>5} {'F':>5}",
            "─" * 50,
        ]

        days_on_track = 0
        for i in range(7):
            d   = (date.fromisoformat(start) + timedelta(days=i)).isoformat()
            row = by_date.get(d, {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "fat": 0.0})
            pct = (row["calories"] / g_cal * 100) if g_cal else 0
            if 90 <= pct <= 110:
                days_on_track += 1
            emoji = "✅" if 90 <= pct <= 110 else "⚠️" if row["calories"] > 0 else "—"
            lines.append(
                f"{d}  {row['calories']:>6.0f} {g_cal:>6} {pct:>4.0f}%{emoji} "
                f"{row['protein']:>4.0f}g {row['carbs']:>4.0f}g {row['fat']:>4.0f}g"
            )

        logged_days = len([d for d in by_date if by_date[d]["calories"] > 0])
        adherence   = (days_on_track / 7 * 100) if logged_days else 0
        lines += [
            "─" * 50,
            f"\n📈 **Adherence:** {adherence:.0f}%  ({days_on_track}/7 days on target)",
            f"📝 **Days logged:** {logged_days}/7",
        ]
        return "\n".join(lines)
