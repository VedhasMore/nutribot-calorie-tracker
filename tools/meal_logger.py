"""
tools/meal_logger.py
Handles: log_meal, delete_meal, log_water
"""

from __future__ import annotations

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from datetime import date
from tracing.langfuse_tracer import traced_tool


def _bar(current: float, goal: float, width: int = 20) -> str:
    if goal <= 0:
        return "█" * width
    ratio  = min(current / goal, 1.0)
    filled = round(ratio * width)
    return "█" * filled + "░" * (width - filled) + f"  {ratio * 100:.0f}%"


class MealLogger:
    def __init__(self, db) -> None:
        self.db = db

    @traced_tool
    async def log_meal(self, user_id: str, args: dict) -> str:
        items     = args.get("items", [])
        meal_type = args.get("meal_type", "snack")
        today     = args.get("date") or date.today().isoformat()

        totals = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0, "fiber_g": 0.0}
        for item in items:
            for k in totals:
                totals[k] += float(item.get(k, 0))

        meal_id = self.db.save_meal(user_id, {
            "meal_type":      meal_type,
            "date":           today,
            "items":          items,
            "total_calories": totals["calories"],
            "total_protein":  totals["protein_g"],
            "total_carbs":    totals["carbs_g"],
            "total_fat":      totals["fat_g"],
            "total_fiber":    totals["fiber_g"],
            "notes":          args.get("notes", ""),
        })

        lines = [f"✅ **{meal_type.title()} logged** (ID: `{meal_id[:8]}`)", ""]
        for item in items:
            lines.append(
                f"  • {item.get('quantity', '')} {item.get('unit', '')} {item.get('food', '')} "
                f"— {item.get('calories', 0):.0f} kcal "
                f"| P:{item.get('protein_g', 0):.1f}g C:{item.get('carbs_g', 0):.1f}g F:{item.get('fat_g', 0):.1f}g"
            )
        lines += [
            "",
            f"**Total:** {totals['calories']:.0f} kcal "
            f"| P:{totals['protein_g']:.1f}g | C:{totals['carbs_g']:.1f}g "
            f"| F:{totals['fat_g']:.1f}g | Fiber:{totals['fiber_g']:.1f}g",
        ]
        return "\n".join(lines)

    @traced_tool
    async def delete_meal(self, user_id: str, meal_id: str) -> str:
        ok = self.db.delete_meal(user_id, str(meal_id))
        return f"🗑️ Meal `{meal_id}` deleted." if ok else f"⚠️ Meal `{meal_id}` not found for `{user_id}`."

    @traced_tool
    async def log_water(self, user_id: str, args: dict) -> str:
        amount_ml = float(args.get("amount_ml", 0))
        today     = args.get("date") or date.today().isoformat()
        result    = self.db.log_water(user_id, amount_ml, today)
        total_l   = result["amount_ml"] / 1000
        return (
            f"💧 +{amount_ml:.0f} ml logged\n"
            f"Today: **{total_l:.2f} L** / 3.0 L\n"
            f"{_bar(total_l, 3.0)}"
        )
