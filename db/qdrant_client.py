"""
db/qdrant_client.py
Qdrant persistence for NutriBot v3.

Collections:
  nutribot_meals    — logged meals per user per day
  nutribot_profiles — user profile + daily goals
  nutribot_graph    — food knowledge graph (GraphRAG)
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime

from dotenv import load_dotenv
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from sentence_transformers import SentenceTransformer

load_dotenv()

QDRANT_URL     = os.getenv("QDRANT_URL", "")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "")

COL_MEALS    = "nutribot_meals"
COL_PROFILES = "nutribot_profiles"
COL_GRAPH    = "nutribot_graph"
EMBED_DIM    = 384  # all-MiniLM-L6-v2


class QdrantDB:
    def __init__(self) -> None:
        self.client   = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=30)
        self._encoder = SentenceTransformer("all-MiniLM-L6-v2")
        self._ensure_collections()
        self._seed_food_graph()

    def _ensure_collections(self) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        for name in (COL_MEALS, COL_PROFILES, COL_GRAPH):
            if name not in existing:
                self.client.create_collection(
                    collection_name=name,
                    vectors_config=qmodels.VectorParams(size=EMBED_DIM, distance=qmodels.Distance.COSINE),
                )
                # Create payload indices for efficient filtering
                for field in ("user_id", "date", "type", "record_type", "meal_id"):
                    self.client.create_payload_index(
                        collection_name=name,
                        field_name=field,
                        field_schema=qmodels.PayloadSchemaType.KEYWORD,
                    )

    def embed(self, text: str) -> list[float]:
        return self._encoder.encode(text).tolist()

    # ── Meals ────────────────────────────────────────────────────────────────

    def save_meal(self, user_id: str, meal_data: dict) -> str:
        meal_id    = str(uuid.uuid4())
        today      = meal_data.get("date") or date.today().isoformat()
        items      = meal_data.get("items", [])
        food_names = ", ".join(i.get("food", "") for i in items)
        summary    = f"{meal_data.get('meal_type', 'meal')} on {today}: {food_names} — {meal_data.get('total_calories', 0):.0f} kcal"

        self.client.upsert(
            collection_name=COL_MEALS,
            points=[qmodels.PointStruct(
                id=meal_id,
                vector=self.embed(summary),
                payload={
                    "user_id":        user_id,
                    "meal_id":        meal_id,
                    "date":           today,
                    "meal_type":      meal_data.get("meal_type", "snack"),
                    "items":          json.dumps(items),
                    "total_calories": meal_data.get("total_calories", 0),
                    "total_protein":  meal_data.get("total_protein", 0),
                    "total_carbs":    meal_data.get("total_carbs", 0),
                    "total_fat":      meal_data.get("total_fat", 0),
                    "total_fiber":    meal_data.get("total_fiber", 0),
                    "notes":          meal_data.get("notes", ""),
                    "logged_at":      datetime.utcnow().isoformat(),
                },
            )],
        )
        return meal_id

    def get_meals_for_date(self, user_id: str, target_date: str) -> list[dict]:
        results = self.client.scroll(
            collection_name=COL_MEALS,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="date",    match=qmodels.MatchValue(value=target_date)),
            ]),
            limit=50, with_payload=True, with_vectors=False,
        )
        meals = []
        for point in results[0]:
            p = point.payload
            p["items"] = json.loads(p.get("items", "[]"))
            meals.append(p)
        return meals

    def get_meals_date_range(self, user_id: str, start: str, end: str) -> list[dict]:
        results = self.client.scroll(
            collection_name=COL_MEALS,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="date",    range=qmodels.Range(gte=start, lte=end)),
            ]),
            limit=200, with_payload=True, with_vectors=False,
        )
        meals = []
        for point in results[0]:
            p = point.payload
            p["items"] = json.loads(p.get("items", "[]"))
            meals.append(p)
        return sorted(meals, key=lambda m: m["date"])

    def delete_meal(self, user_id: str, meal_id: str) -> bool:
        results = self.client.scroll(
            collection_name=COL_MEALS,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="meal_id", match=qmodels.MatchValue(value=str(meal_id))),
            ]),
            limit=1, with_payload=False, with_vectors=False,
        )
        points = results[0]
        if not points:
            return False
        self.client.delete(
            collection_name=COL_MEALS,
            points_selector=qmodels.PointIdsList(points=[points[0].id]),
        )
        return True

    # ── Water ────────────────────────────────────────────────────────────────

    def log_water(self, user_id: str, amount_ml: float, target_date: str) -> dict:
        existing = self._get_water_point(user_id, target_date)
        if existing:
            new_total = existing["payload"]["amount_ml"] + amount_ml
            self.client.set_payload(
                collection_name=COL_MEALS,
                payload={"amount_ml": new_total},
                points=[existing["id"]],
            )
            return {"amount_ml": new_total, "date": target_date}

        wid = str(uuid.uuid4())
        self.client.upsert(
            collection_name=COL_MEALS,
            points=[qmodels.PointStruct(
                id=wid,
                vector=self.embed(f"water log {target_date} {user_id}"),
                payload={"user_id": user_id, "record_type": "water", "date": target_date, "amount_ml": amount_ml},
            )],
        )
        return {"amount_ml": amount_ml, "date": target_date}

    def get_water_for_date(self, user_id: str, target_date: str) -> float:
        rec = self._get_water_point(user_id, target_date)
        return rec["payload"]["amount_ml"] if rec else 0.0

    def _get_water_point(self, user_id: str, target_date: str) -> dict | None:
        results = self.client.scroll(
            collection_name=COL_MEALS,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id",     match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="date",        match=qmodels.MatchValue(value=target_date)),
                qmodels.FieldCondition(key="record_type", match=qmodels.MatchValue(value="water")),
            ]),
            limit=1, with_payload=True, with_vectors=False,
        )
        pts = results[0]
        return {"id": pts[0].id, "payload": pts[0].payload} if pts else None

    # ── Profiles & Goals ─────────────────────────────────────────────────────

    def save_profile(self, user_id: str, profile: dict) -> None:
        pid     = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"profile:{user_id}"))
        summary = f"profile for {user_id}: {profile.get('name', '')} {profile.get('goal', '')}"
        self.client.upsert(
            collection_name=COL_PROFILES,
            points=[qmodels.PointStruct(
                id=pid,
                vector=self.embed(summary),
                payload={"user_id": user_id, "type": "profile", **profile},
            )],
        )

    def get_profile(self, user_id: str) -> dict | None:
        results = self.client.scroll(
            collection_name=COL_PROFILES,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="type",    match=qmodels.MatchValue(value="profile")),
            ]),
            limit=1, with_payload=True, with_vectors=False,
        )
        pts = results[0]
        return pts[0].payload if pts else None

    def save_goals(self, user_id: str, goals: dict) -> None:
        gid     = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"goals:{user_id}"))
        summary = f"daily goals for {user_id}: {goals.get('calories', 0)} kcal"
        self.client.upsert(
            collection_name=COL_PROFILES,
            points=[qmodels.PointStruct(
                id=gid,
                vector=self.embed(summary),
                payload={"user_id": user_id, "type": "goals", **goals},
            )],
        )

    def get_goals(self, user_id: str) -> dict | None:
        results = self.client.scroll(
            collection_name=COL_PROFILES,
            scroll_filter=qmodels.Filter(must=[
                qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=user_id)),
                qmodels.FieldCondition(key="type",    match=qmodels.MatchValue(value="goals")),
            ]),
            limit=1, with_payload=True, with_vectors=False,
        )
        pts = results[0]
        return pts[0].payload if pts else None

    # ── GraphRAG ─────────────────────────────────────────────────────────────

    def graph_search(self, query: str, top_k: int = 5) -> list[dict]:
        results = self.client.search(
            collection_name=COL_GRAPH,
            query_vector=self.embed(query),
            limit=top_k,
            with_payload=True,
        )
        return [{"score": r.score, **r.payload} for r in results]

    def _seed_food_graph(self) -> None:
        if self.client.count(collection_name=COL_GRAPH).count > 0:
            return

        food_nodes = [
            {"food": "chicken breast",       "category": "protein",    "calories_per_100g": 165, "protein_g": 31,  "carbs_g": 0,    "fat_g": 3.6, "fiber_g": 0,    "related_foods": ["turkey breast", "tofu", "eggs"],           "tags": ["lean", "high-protein", "muscle-building"]},
            {"food": "eggs",                 "category": "protein",    "calories_per_100g": 155, "protein_g": 13,  "carbs_g": 1.1,  "fat_g": 11,  "fiber_g": 0,    "related_foods": ["chicken breast", "paneer", "greek yogurt"], "tags": ["complete-protein", "keto-friendly"]},
            {"food": "paneer",               "category": "protein",    "calories_per_100g": 265, "protein_g": 18,  "carbs_g": 3,    "fat_g": 20,  "fiber_g": 0,    "related_foods": ["tofu", "cottage cheese", "eggs"],           "tags": ["vegetarian", "indian", "high-protein"]},
            {"food": "tofu",                 "category": "protein",    "calories_per_100g": 76,  "protein_g": 8,   "carbs_g": 1.9,  "fat_g": 4.8, "fiber_g": 0.3,  "related_foods": ["paneer", "chicken breast", "tempeh"],       "tags": ["vegan", "plant-protein"]},
            {"food": "dal (lentil soup)",    "category": "protein",    "calories_per_100g": 116, "protein_g": 9,   "carbs_g": 20,   "fat_g": 0.4, "fiber_g": 8,    "related_foods": ["rajma", "chickpeas", "moong dal"],          "tags": ["indian", "high-fiber", "vegetarian"]},
            {"food": "rajma (kidney beans)", "category": "protein",    "calories_per_100g": 127, "protein_g": 8.7, "carbs_g": 22,   "fat_g": 0.5, "fiber_g": 7,    "related_foods": ["dal", "chickpeas", "black beans"],          "tags": ["indian", "high-fiber", "vegetarian"]},
            {"food": "greek yogurt",         "category": "protein",    "calories_per_100g": 59,  "protein_g": 10,  "carbs_g": 3.6,  "fat_g": 0.4, "fiber_g": 0,    "related_foods": ["curd", "cottage cheese", "milk"],           "tags": ["probiotic", "low-fat", "high-protein"]},
            {"food": "tuna (canned)",        "category": "protein",    "calories_per_100g": 116, "protein_g": 26,  "carbs_g": 0,    "fat_g": 1,   "fiber_g": 0,    "related_foods": ["chicken breast", "salmon", "sardines"],     "tags": ["lean", "omega-3", "muscle-building"]},
            {"food": "white rice (cooked)",  "category": "grains",     "calories_per_100g": 130, "protein_g": 2.7, "carbs_g": 28,   "fat_g": 0.3, "fiber_g": 0.4,  "related_foods": ["brown rice", "roti", "quinoa"],             "tags": ["staple", "indian", "high-carb"]},
            {"food": "brown rice (cooked)",  "category": "grains",     "calories_per_100g": 112, "protein_g": 2.6, "carbs_g": 23,   "fat_g": 0.9, "fiber_g": 1.8,  "related_foods": ["white rice", "quinoa", "oats"],             "tags": ["whole-grain", "high-fiber"]},
            {"food": "roti / chapati",       "category": "grains",     "calories_per_100g": 297, "protein_g": 9,   "carbs_g": 56,   "fat_g": 4,   "fiber_g": 2.7,  "related_foods": ["white rice", "paratha", "naan"],            "tags": ["indian", "staple", "whole-wheat"]},
            {"food": "oats (dry)",           "category": "grains",     "calories_per_100g": 389, "protein_g": 17,  "carbs_g": 66,   "fat_g": 7,   "fiber_g": 10.6, "related_foods": ["muesli", "brown rice", "quinoa"],           "tags": ["high-fiber", "breakfast", "heart-healthy"]},
            {"food": "quinoa (cooked)",      "category": "grains",     "calories_per_100g": 120, "protein_g": 4.4, "carbs_g": 21,   "fat_g": 1.9, "fiber_g": 2.8,  "related_foods": ["brown rice", "oats", "lentils"],            "tags": ["complete-protein", "gluten-free"]},
            {"food": "whole wheat bread",    "category": "grains",     "calories_per_100g": 247, "protein_g": 13,  "carbs_g": 41,   "fat_g": 4.2, "fiber_g": 6,    "related_foods": ["roti", "multigrain bread", "oats"],         "tags": ["high-fiber", "breakfast"]},
            {"food": "spinach",              "category": "vegetables",  "calories_per_100g": 23,  "protein_g": 2.9, "carbs_g": 3.6,  "fat_g": 0.4, "fiber_g": 2.2,  "related_foods": ["kale", "palak", "broccoli"],                "tags": ["leafy-green", "iron", "low-calorie"]},
            {"food": "broccoli",             "category": "vegetables",  "calories_per_100g": 34,  "protein_g": 2.8, "carbs_g": 7,    "fat_g": 0.4, "fiber_g": 2.6,  "related_foods": ["cauliflower", "spinach", "green beans"],    "tags": ["cruciferous", "high-fiber", "vitamin-C"]},
            {"food": "banana",               "category": "fruits",     "calories_per_100g": 89,  "protein_g": 1.1, "carbs_g": 23,   "fat_g": 0.3, "fiber_g": 2.6,  "related_foods": ["apple", "mango", "dates"],                  "tags": ["potassium", "pre-workout", "high-carb"]},
            {"food": "mango",                "category": "fruits",     "calories_per_100g": 60,  "protein_g": 0.8, "carbs_g": 15,   "fat_g": 0.4, "fiber_g": 1.6,  "related_foods": ["banana", "papaya", "pineapple"],            "tags": ["indian", "vitamin-C", "summer"]},
            {"food": "almonds",              "category": "fats",       "calories_per_100g": 579, "protein_g": 21,  "carbs_g": 22,   "fat_g": 50,  "fiber_g": 12.5, "related_foods": ["walnuts", "cashews", "peanut butter"],       "tags": ["healthy-fat", "snack", "vitamin-E"]},
            {"food": "ghee",                 "category": "fats",       "calories_per_100g": 900, "protein_g": 0,   "carbs_g": 0,    "fat_g": 100, "fiber_g": 0,    "related_foods": ["butter", "coconut oil", "olive oil"],        "tags": ["indian", "cooking-fat", "keto-friendly"]},
            {"food": "milk (whole)",         "category": "dairy",      "calories_per_100g": 61,  "protein_g": 3.2, "carbs_g": 4.8,  "fat_g": 3.3, "fiber_g": 0,    "related_foods": ["curd", "paneer", "greek yogurt"],           "tags": ["calcium", "protein", "indian"]},
            {"food": "curd / dahi",          "category": "dairy",      "calories_per_100g": 98,  "protein_g": 11,  "carbs_g": 3.4,  "fat_g": 4.3, "fiber_g": 0,    "related_foods": ["greek yogurt", "milk", "buttermilk"],       "tags": ["probiotic", "indian", "cooling"]},
        ]

        points = []
        for node in food_nodes:
            text = (
                f"{node['food']} — {node['calories_per_100g']} kcal/100g, "
                f"P:{node['protein_g']}g C:{node['carbs_g']}g F:{node['fat_g']}g — "
                f"tags: {', '.join(node['tags'])}"
            )
            nid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"food:{node['food']}"))
            points.append(qmodels.PointStruct(
                id=nid,
                vector=self.embed(text),
                payload={**node, "related_foods": json.dumps(node["related_foods"]), "tags": json.dumps(node["tags"])},
            ))

        self.client.upsert(collection_name=COL_GRAPH, points=points)
        
    def get_graph_mermaid(self) -> str:
        """Return a Mermaid representation of the food graph."""
        res = self.client.scroll(collection_name=COL_GRAPH, limit=30, with_payload=True)[0]
        if not res: return "graph TD\n    NoGraphData[No food graph nodes found.]"
        
        lines = ["graph TD", '    classDef protein fill:#f96,stroke:#333,stroke-width:2px;']
        for p in res:
            f = p.payload.get("food", "Unknown")
            cat = p.payload.get("category", "Other")
            f_safe = f.replace(" ", "_").replace("/", "_").replace("(", "").replace(")", "")
            lines.append(f'    {f_safe}["{f}"] --> {cat}')
            
            related = p.payload.get("related_foods", "[]")
            rel_list = json.loads(related) if isinstance(related, str) else related
            for r in rel_list[:1]:
                r_safe = r.replace(" ", "_").replace("/", "_").replace("(", "").replace(")", "")
                lines.append(f'    {f_safe} -.-> {r_safe}')
        
        return "\n".join(lines)
