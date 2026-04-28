# 🥗 NutriBot MCP — Calorie & Macro Tracker

A professional **Model Context Protocol (MCP) server** for calorie and macro tracking. Built with **Qdrant** for vector persistence and **Langfuse** for observability. Designed to plug directly into Claude Desktop or any MCP-compatible client.

---

## ✨ Features

| Feature | Tool |
|--------|------|
| Log meals (breakfast / lunch / dinner / snack) | `log_meal` |
| Analyze food calories WITHOUT logging | `analyze_food` |
| Today's calorie & macro summary | `get_daily_summary` |
| Remaining budget for the day | `get_remaining_budget` |
| Set daily calorie + macro goals | `set_daily_goal` |
| User profile (age, weight, height, goal) | `set_user_profile` |
| TDEE & BMR calculation | `calculate_tdee` |
| Smart meal suggestions | `suggest_next_meal` |
| 7-day weekly report + adherence | `get_weekly_report` |
| Water / hydration tracking | `log_water` |
| GraphRAG Food Search | `graph_rag_search` |

---

## 🏗️ Architecture

- **Database**: Qdrant Cloud (Vector database for meals, profiles, and knowledge graph).
- **Observability**: Langfuse (Complete tracing of every tool call and RAG retrieval).
- **Core logic**: Modern Python with asynchronous MCP handlers.

## 📁 Project Structure

```
Calorie_Tracker/
├── server.py                   # MCP server entry point
├── requirements.txt
├── .env.example                # Environment variables template
│
├── db/
│   └── qdrant_client.py        # Qdrant persistence & GraphRAG seeding
│
├── tools/
│   ├── meal_logger.py          # log_meal, delete_meal, log_water
│   ├── calorie_analyzer.py     # analyze_food, suggest_next_meal
│   ├── profile_manager.py      # set/get profile, set goal, calculate_tdee
│   └── daily_summary.py        # get_daily_summary, get_remaining_budget, weekly_report
│
└── tracing/
    └── langfuse_tracer.py      # Langfuse tracing & decorators
```

---

## 🚀 Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

Create a `.env` file from `.env.example` and fill in your Qdrant and Langfuse credentials.

### 3. Connect to your MCP client

**Claude Desktop**:
```json
{
  "mcpServers": {
    "nutribot": {
      "command": "python",
      "args": ["/absolute/path/to/Calorie_Tracker/server.py"]
    }
  }
}
```

---

## 📊 Knowledge Graph (GraphRAG)

NutriBot includes a pre-seeded food knowledge graph that allows for relational queries like "high protein vegetarian Indian food". This uses vector similarity combined with relational metadata stored in Qdrant.

---

## 📈 Observability

Every interaction is traced in Langfuse, providing insights into:
- Tool execution latency.
- LLM input/output (via the client).
- Retrieval accuracy for GraphRAG.

---

