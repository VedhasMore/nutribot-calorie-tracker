"""
NutriBot MCP Server v3.0
Multi-user calorie and macro tracking via Qdrant + Langfuse + GraphRAG.
"""

from __future__ import annotations

import asyncio
import os

from dotenv import load_dotenv
from mcp.server import Server
from mcp.server.lowlevel.server import NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

load_dotenv()

from db.qdrant_client import QdrantDB
from tools.calorie_analyzer import CalorieAnalyzer
from tools.daily_summary import DailySummary
from tools.meal_logger import MealLogger
from tools.profile_manager import ProfileManager

import sys

# Startup Connectivity Check
from tracing.langfuse_tracer import _is_configured
if _is_configured():
    sys.stderr.write("Langfuse Tracing: READY (Skill-based v4)\n")
else:
    sys.stderr.write("Langfuse Tracing: NOT CONFIGURED (Check keys in .env)\n")

app = Server("nutribot-mcp")
db  = QdrantDB()

meal_logger   = MealLogger(db)
analyzer      = CalorieAnalyzer(db)
profile_mgr   = ProfileManager(db)
daily_summary = DailySummary(db)

_USER_ID = {
    "user_id": {
        "type": "string",
        "description": "Unique identifier for this user (e.g. 'alice', 'vedhas'). Required for all tools.",
    }
}

_FOOD_ITEM = {
    "type": "object",
    "properties": {
        "food":      {"type": "string",  "description": "Food name, e.g. 'grilled chicken breast'"},
        "quantity":  {"type": "number",  "description": "Amount, e.g. 200"},
        "unit":      {"type": "string",  "description": "Unit: grams, oz, cup, piece, etc."},
        "calories":  {"type": "number",  "description": "Kcal — calculated by the LLM"},
        "protein_g": {"type": "number",  "description": "Protein in grams"},
        "carbs_g":   {"type": "number",  "description": "Carbohydrates in grams"},
        "fat_g":     {"type": "number",  "description": "Fat in grams"},
        "fiber_g":   {"type": "number",  "description": "Fiber in grams (optional, default 0)"},
    },
    "required": ["food", "quantity", "unit", "calories", "protein_g", "carbs_g", "fat_g"],
}


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="log_meal",
            description=(
                "Log a meal (breakfast, lunch, dinner, or snack). "
                "Calculate calories and macros from your knowledge BEFORE calling. "
                "GraphRAG will cross-check accuracy."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "meal_type": {"type": "string", "enum": ["breakfast", "lunch", "dinner", "snack"]},
                    "items":     {"type": "array", "items": _FOOD_ITEM},
                    "notes":     {"type": "string"},
                    "date":      {"type": "string", "description": "YYYY-MM-DD (default: today)."},
                },
                "required": ["user_id", "meal_type", "items"],
            },
        ),
        Tool(
            name="analyze_food",
            description="Preview nutrition of food items WITHOUT logging. Uses GraphRAG for context.",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID, "items": {"type": "array", "items": _FOOD_ITEM}},
                "required": ["user_id", "items"],
            },
        ),
        Tool(
            name="get_daily_summary",
            description="Full daily breakdown: progress bars, per-meal list, water intake.",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID, "date": {"type": "string"}},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="get_remaining_budget",
            description="How many calories and macros can this user still eat today?",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID, "date": {"type": "string"}},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="set_daily_goal",
            description="Set the user's daily calorie and macro targets (persisted to Qdrant).",
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "calories":  {"type": "number"},
                    "protein_g": {"type": "number"},
                    "carbs_g":   {"type": "number"},
                    "fat_g":     {"type": "number"},
                },
                "required": ["user_id", "calories"],
            },
        ),
        Tool(
            name="set_user_profile",
            description="Store physical profile (age, weight, height, goal). Persisted to Qdrant.",
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "name":           {"type": "string"},
                    "age":            {"type": "number"},
                    "weight_kg":      {"type": "number"},
                    "height_cm":      {"type": "number"},
                    "gender":         {"type": "string", "enum": ["male", "female", "other"]},
                    "activity_level": {"type": "string", "enum": ["sedentary", "lightly_active", "moderately_active", "very_active", "extra_active"]},
                    "goal":           {"type": "string", "enum": ["lose_weight", "maintain", "gain_muscle", "bulk"]},
                },
                "required": ["user_id"],
            },
        ),
        Tool(
            name="get_user_profile",
            description="Retrieve the user's profile, goals, and TDEE from Qdrant.",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="delete_meal",
            description="Delete a logged meal by its ID (shown in daily summary).",
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "meal_id": {"type": "string", "description": "Meal ID (first 8 chars shown in summary)."},
                },
                "required": ["user_id", "meal_id"],
            },
        ),
        Tool(
            name="get_weekly_report",
            description="7-day calorie table with goal adherence statistics.",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID, "end_date": {"type": "string"}},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="suggest_next_meal",
            description="Remaining macro budget + GraphRAG food suggestions for the next meal.",
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "meal_type": {"type": "string", "enum": ["breakfast", "lunch", "dinner", "snack"]},
                },
                "required": ["user_id", "meal_type"],
            },
        ),
        Tool(
            name="log_water",
            description="Log water intake (ml) for hydration tracking.",
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "amount_ml": {"type": "number"},
                    "date":      {"type": "string"},
                },
                "required": ["user_id", "amount_ml"],
            },
        ),
        Tool(
            name="calculate_tdee",
            description="Compute BMR, TDEE, and recommended macros from the user's profile.",
            inputSchema={
                "type": "object",
                "properties": {**_USER_ID},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="graph_rag_search",
            description=(
                "Search the food knowledge graph for nutritional context. "
                "Returns related foods, tags, and per-100g macros."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    **_USER_ID,
                    "query": {"type": "string", "description": "e.g. 'high protein vegetarian Indian food'"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["user_id", "query"],
            },
        ),
        Tool(
            name="visualize_food_graph",
            description="Generate a Mermaid diagram of the food knowledge graph structure.",
            inputSchema={"type": "object", "properties": {"user_id": {"type": "string"}}, "required": ["user_id"]},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    try:
        result = await _dispatch(name, arguments)
    except Exception as exc:
        result = f"❌ Error in {name}: {exc}"
    return [TextContent(type="text", text=result)]


async def _dispatch(name: str, args: dict) -> str:
    user_id = (args.get("user_id") or "").strip()
    if not user_id:
        return "❌ Missing `user_id`. Every tool call must include a user identifier."

    match name:
        case "log_meal":             return await meal_logger.log_meal(user_id, args)
        case "analyze_food":         return await analyzer.analyze(user_id, args)
        case "get_daily_summary":    return await daily_summary.get_summary(user_id, args.get("date"))
        case "get_remaining_budget": return await daily_summary.get_remaining(user_id, args.get("date"))
        case "set_daily_goal":       return await profile_mgr.set_goal(user_id, args)
        case "set_user_profile":     return await profile_mgr.set_profile(user_id, args)
        case "get_user_profile":     return await profile_mgr.get_profile(user_id)
        case "delete_meal":          return await meal_logger.delete_meal(user_id, args["meal_id"])
        case "get_weekly_report":    return await daily_summary.get_weekly_report(user_id, args.get("end_date"))
        case "suggest_next_meal":    return await analyzer.suggest_next_meal(user_id, args["meal_type"])
        case "log_water":            return await meal_logger.log_water(user_id, args)
        case "calculate_tdee":       return await profile_mgr.calculate_tdee(user_id)
        case "graph_rag_search":     return _graph_rag_response(user_id, args)
        case "visualize_food_graph": return db.get_graph_mermaid()
        case _:                      return f"❌ Unknown tool: {name!r}"


def _graph_rag_response(user_id: str, args: dict) -> str:
    import json
    query = args.get("query", "")
    top_k = int(args.get("top_k", 5))
    hits  = db.graph_search(query, top_k=top_k)

    if not hits:
        return "No matching foods found in knowledge graph."

    lines = [f"🧠 **GraphRAG Results** for: _{query}_", ""]
    for h in hits:
        tags     = h.get("tags", "[]")
        related  = h.get("related_foods", "[]")
        tag_list = json.loads(tags)    if isinstance(tags, str)    else tags
        rel_list = json.loads(related) if isinstance(related, str) else related
        lines.append(
            f"**{h['food']}** (score: {h['score']:.2f})\n"
            f"  📊 {h['calories_per_100g']} kcal/100g | P:{h['protein_g']}g C:{h['carbs_g']}g F:{h['fat_g']}g\n"
            f"  🏷️  {', '.join(tag_list)}\n"
            f"  🔗 Related: {', '.join(rel_list[:3])}"
        )
    return "\n\n".join(lines)


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="nutribot-mcp",
                server_version="3.0.0",
                capabilities=app.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main())
