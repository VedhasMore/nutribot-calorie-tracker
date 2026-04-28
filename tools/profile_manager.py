"""
tools/profile_manager.py
Handles: set_user_profile, get_user_profile, set_daily_goal, calculate_tdee
"""

from __future__ import annotations

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tracing.langfuse_tracer import traced_tool

ACTIVITY_MULTIPLIERS = {
    "sedentary":        1.2,
    "lightly_active":   1.375,
    "moderately_active":1.55,
    "very_active":      1.725,
    "extra_active":     1.9,
}


class ProfileManager:
    def __init__(self, db) -> None:
        self.db = db

    @traced_tool
    async def set_profile(self, user_id: str, args: dict) -> str:
        profile = {k: v for k, v in args.items() if k != "user_id"}
        self.db.save_profile(user_id, profile)

        lines = [f"✅ Profile saved for **{args.get('name', user_id)}**!"]
        if all(k in args for k in ("weight_kg", "height_cm", "age", "gender", "activity_level")):
            bmr  = self._bmr(args)
            tdee = bmr * ACTIVITY_MULTIPLIERS.get(args.get("activity_level", "sedentary"), 1.2)
            lines.append(f"\n🔢 **BMR:** {bmr:.0f} kcal  |  **TDEE:** {tdee:.0f} kcal")
            lines.append("Run `calculate_tdee` for full macro recommendations.")
        return "\n".join(lines)

    @traced_tool
    async def get_profile(self, user_id: str) -> str:
        profile = self.db.get_profile(user_id)
        if not profile:
            return f"⚠️ No profile found for `{user_id}`. Use `set_user_profile` first."

        goals = self.db.get_goals(user_id) or {}
        lines = [
            f"👤 **Profile — {profile.get('name', user_id)}**",
            f"Age: {profile.get('age', '—')} | Weight: {profile.get('weight_kg', '—')} kg "
            f"| Height: {profile.get('height_cm', '—')} cm | Gender: {profile.get('gender', '—')}",
            f"Activity: {profile.get('activity_level', '—')} | Goal: {profile.get('goal', '—')}",
        ]
        if goals:
            lines += [
                "",
                f"🎯 **Daily Goals:** {goals.get('calories', '—')} kcal "
                f"| P:{goals.get('protein_g', '—')}g C:{goals.get('carbs_g', '—')}g F:{goals.get('fat_g', '—')}g",
            ]
        return "\n".join(lines)

    @traced_tool
    async def set_goal(self, user_id: str, args: dict) -> str:
        goals = {k: v for k, v in args.items() if k != "user_id"}
        self.db.save_goals(user_id, goals)
        return (
            f"🎯 Daily goals set!\n"
            f"Calories: **{args.get('calories', 0):.0f} kcal** "
            f"| Protein: {args.get('protein_g', '—')}g "
            f"| Carbs: {args.get('carbs_g', '—')}g "
            f"| Fat: {args.get('fat_g', '—')}g"
        )

    @traced_tool
    async def calculate_tdee(self, user_id: str) -> str:
        profile = self.db.get_profile(user_id)
        if not profile:
            return "⚠️ Set your profile first with `set_user_profile`."
        if not all(k in profile for k in ("weight_kg", "height_cm", "age", "gender")):
            return "⚠️ Profile incomplete. Need: weight, height, age, gender."

        bmr  = self._bmr(profile)
        mult = ACTIVITY_MULTIPLIERS.get(profile.get("activity_level", "sedentary"), 1.2)
        tdee = bmr * mult
        goal = profile.get("goal", "maintain")

        target_kcal = {"lose_weight": tdee - 500, "maintain": tdee, "gain_muscle": tdee + 250, "bulk": tdee + 500}.get(goal, tdee)
        protein_g   = round(profile["weight_kg"] * 2.0)
        fat_g       = round(target_kcal * 0.25 / 9)
        carbs_g     = round((target_kcal - protein_g * 4 - fat_g * 9) / 4)

        return (
            f"🔢 **TDEE — {profile.get('name', user_id)}**\n\n"
            f"BMR (Mifflin-St Jeor): **{bmr:.0f} kcal**\n"
            f"Activity ({profile.get('activity_level', 'sedentary')}): ×{mult} → TDEE **{tdee:.0f} kcal**\n\n"
            f"🎯 Goal: **{goal}** → Target: **{target_kcal:.0f} kcal/day**\n"
            f"  🥩 Protein: {protein_g}g  🌾 Carbs: {carbs_g}g  🧈 Fat: {fat_g}g\n\n"
            f"Use `set_daily_goal` to apply these targets."
        )

    @staticmethod
    def _bmr(p: dict) -> float:
        w, h, a = p.get("weight_kg", 70), p.get("height_cm", 170), p.get("age", 30)
        base = 10 * w + 6.25 * h - 5 * a
        return base + 5 if p.get("gender") == "male" else base - 161
