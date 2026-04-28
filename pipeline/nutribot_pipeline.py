"""
pipeline/nutribot_pipeline.py
Open WebUI Pipeline — Ollama × NutriBot MCP (multi-turn tool loop).

Install: Open WebUI → Admin → Pipelines → Upload this file
"""

from __future__ import annotations

import json
import os
from typing import Iterator

import httpx

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL",    "llama3.2")

SYSTEM_PROMPT = """You are NutriBot, a friendly and knowledgeable nutrition assistant.

You have access to tools for tracking calories, macros, and hydration.

Rules:
1. ALWAYS call `get_daily_summary` or `get_remaining_budget` before suggesting what to eat.
2. Calculate macros from your knowledge FIRST, then call `log_meal`.
3. Use `graph_rag_search` when unsure about a food's nutritional content.
4. For new users, call `set_user_profile` then `calculate_tdee`.
5. Be encouraging, specific, and data-driven.
6. User ID for this session: {user_id}

Use markdown. Show progress bars from tool results as-is."""

TOOLS = [
    {"type": "function", "function": {
        "name": "log_meal", "description": "Log a meal with calculated macros",
        "parameters": {"type": "object", "required": ["user_id", "meal_type", "items"], "properties": {
            "user_id":   {"type": "string"},
            "meal_type": {"type": "string", "enum": ["breakfast", "lunch", "dinner", "snack"]},
            "items":     {"type": "array", "items": {"type": "object", "required": ["food", "quantity", "unit", "calories", "protein_g", "carbs_g", "fat_g"], "properties": {
                "food": {"type": "string"}, "quantity": {"type": "number"}, "unit": {"type": "string"},
                "calories": {"type": "number"}, "protein_g": {"type": "number"}, "carbs_g": {"type": "number"},
                "fat_g": {"type": "number"}, "fiber_g": {"type": "number"},
            }}},
            "notes": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_daily_summary", "description": "Full calorie and macro summary with progress bars",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "string"}, "date": {"type": "string"}}},
    }},
    {"type": "function", "function": {
        "name": "get_remaining_budget", "description": "Remaining calories and macros for today",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "string"}}},
    }},
    {"type": "function", "function": {
        "name": "suggest_next_meal", "description": "Meal suggestions based on remaining budget and GraphRAG",
        "parameters": {"type": "object", "required": ["user_id", "meal_type"], "properties": {
            "user_id": {"type": "string"},
            "meal_type": {"type": "string", "enum": ["breakfast", "lunch", "dinner", "snack"]},
        }},
    }},
    {"type": "function", "function": {
        "name": "set_user_profile", "description": "Save physical profile for TDEE calculation",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {
            "user_id": {"type": "string"}, "name": {"type": "string"}, "age": {"type": "number"},
            "weight_kg": {"type": "number"}, "height_cm": {"type": "number"},
            "gender": {"type": "string", "enum": ["male", "female", "other"]},
            "activity_level": {"type": "string"}, "goal": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "calculate_tdee", "description": "Calculate BMR, TDEE and recommended daily macros",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "string"}}},
    }},
    {"type": "function", "function": {
        "name": "set_daily_goal", "description": "Set daily calorie and macro targets",
        "parameters": {"type": "object", "required": ["user_id", "calories"], "properties": {
            "user_id": {"type": "string"}, "calories": {"type": "number"},
            "protein_g": {"type": "number"}, "carbs_g": {"type": "number"}, "fat_g": {"type": "number"},
        }},
    }},
    {"type": "function", "function": {
        "name": "analyze_food", "description": "Preview nutrition without logging",
        "parameters": {"type": "object", "required": ["user_id", "items"], "properties": {
            "user_id": {"type": "string"}, "items": {"type": "array", "items": {"type": "object"}},
        }},
    }},
    {"type": "function", "function": {
        "name": "graph_rag_search", "description": "Search food knowledge graph for nutritional info",
        "parameters": {"type": "object", "required": ["user_id", "query"], "properties": {
            "user_id": {"type": "string"}, "query": {"type": "string"}, "top_k": {"type": "integer"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_weekly_report", "description": "7-day nutrition report with adherence stats",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "string"}, "end_date": {"type": "string"}}},
    }},
    {"type": "function", "function": {
        "name": "log_water", "description": "Log water intake in ml",
        "parameters": {"type": "object", "required": ["user_id", "amount_ml"], "properties": {
            "user_id": {"type": "string"}, "amount_ml": {"type": "number"},
        }},
    }},
    {"type": "function", "function": {
        "name": "visualize_food_graph", "description": "Generate a Mermaid diagram of the food knowledge graph",
        "parameters": {"type": "object", "required": ["user_id"], "properties": {"user_id": {"type": "string"}}},
    }},
]


class Pipeline:
    """Open WebUI Pipeline — NutriBot × Ollama × MCP."""

    class Valves:
        OLLAMA_BASE_URL: str = OLLAMA_BASE_URL
        OLLAMA_MODEL:    str = OLLAMA_MODEL
        DEFAULT_USER_ID: str = "default_user"

    def __init__(self) -> None:
        self.name   = "NutriBot — Calorie & Macro Tracker"
        self.valves = self.Valves()
        self._setup_mcp_tools()

    def _setup_mcp_tools(self) -> None:
        """Import and wire up MCP tool handlers."""
        try:
            import sys, os
            # Fallback to the absolute path on your machine if relative lookup fails
            project_root = os.getenv("NUTRIBOT_PROJECT_ROOT", "c:/Users/Vedhas/JIO/Calorie_Tracker")
            
            if project_root not in sys.path:
                sys.path.insert(0, project_root)

            import server as nutribot_server
            self._dispatch    = nutribot_server._dispatch
            self._tools_ready = True
        except Exception as e:
            self._tools_ready = False
            self._setup_error = f"Project root: {project_root if 'project_root' in locals() else 'unknown'} | Error: {e}"

    async def _call_mcp_tool(self, name: str, arguments: dict) -> str:
        if not self._tools_ready:
            return f"⚠️ MCP tools not available: {getattr(self, '_setup_error', 'unknown error')}"
        try:
            return await self._dispatch(name, arguments)
        except Exception as e:
            return f"❌ Tool error ({name}): {e}"

    async def pipe(self, user_message: str, model_id: str, messages: list[dict], body: dict) -> str | Iterator:
        user_id    = body.get("user", {}).get("id", self.valves.DEFAULT_USER_ID) or self.valves.DEFAULT_USER_ID
        ollama_url = self.valves.OLLAMA_BASE_URL or OLLAMA_BASE_URL
        model      = self.valves.OLLAMA_MODEL    or OLLAMA_MODEL

        conversation = [{"role": "system", "content": SYSTEM_PROMPT.replace("{user_id}", user_id)}]
        for msg in messages[:-1]:
            if msg.get("role") in ("user", "assistant"):
                conversation.append({"role": msg["role"], "content": msg["content"]})
        conversation.append({"role": "user", "content": user_message})

        async with httpx.AsyncClient(timeout=120) as client:
            for _ in range(5):
                resp = await client.post(
                    f"{ollama_url}/api/chat",
                    json={"model": model, "messages": conversation, "tools": TOOLS, "stream": False},
                )
                resp.raise_for_status()
                message    = resp.json().get("message", {})
                tool_calls = message.get("tool_calls", [])

                if not tool_calls:
                    return message.get("content", "_(no response)_")

                conversation.append({"role": "assistant", "content": message.get("content", ""), "tool_calls": tool_calls})

                for tc in tool_calls:
                    fn_name = tc.get("function", {}).get("name", "")
                    fn_args = tc.get("function", {}).get("arguments", {})
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            fn_args = {}

                    fn_args["user_id"] = fn_args.get("user_id") or user_id
                    fn_args["session_id"] = body.get("chat_id") # Map Open WebUI chat_id to Langfuse session_id
                    tool_result = await self._call_mcp_tool(fn_name, fn_args)
                    conversation.append({"role": "tool", "content": tool_result, "name": fn_name})

        return "_(Max tool iterations reached. Please try again.)_"
