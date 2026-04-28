"""
tracing/langfuse_tracer.py
===========================
Langfuse tracing for NutriBot MCP — using current Langfuse Python SDK v4.
Traces every tool call with inputs, outputs, and latency using native decorators.
"""

from __future__ import annotations

import os
import time
from functools import wraps
from typing import Callable, Any

from dotenv import load_dotenv
import langfuse

load_dotenv()

# Note: Environment variables are read automatically by the SDK:
#   LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST / LANGFUSE_BASE_URL

def _is_configured() -> bool:
    """Check if Langfuse keys are present in the environment."""
    pk = os.getenv("LANGFUSE_PUBLIC_KEY")
    sk = os.getenv("LANGFUSE_SECRET_KEY")
    return bool(pk and sk and not pk.startswith("pk-lf-your"))


def trace_graph_rag(user_id: str, query: str, results: list[dict]) -> None:
    """Trace a GraphRAG retrieval call using the modern SDK context."""
    if not _is_configured():
        return

    # We use a manual function call here as it's often called inside other observed functions
    try:
        langfuse.langfuse_context.update_current_trace(
            user_id=user_id,
            tags=["graph_rag"]
        )
        # Using a sub-span for the retrieval itself
        with langfuse.langfuse_context.start_as_current_observation(
            name="nutribot:graph_rag_retrieval",
            as_type="span",
            input={"query": query},
            output={"results_count": len(results), "top_result": results[0] if results else {}}
        ) as span:
            span.update(metadata={"component": "graph_rag"})
    except Exception:
        pass


def traced_tool(fn: Callable) -> Callable:
    """
    Decorator for MCP tool handler methods.
    Auto-traces input / output / latency to Langfuse using the native @observe decorator.
    
    This follows Langfuse best practices by:
    1. Using the official @observe decorator for automatic nesting.
    2. Explicitly setting 'user_id' at the trace level.
    3. Respecting 'session_id' if provided in the tool arguments.
    """
    @wraps(fn)
    @langfuse.observe(as_type="span") # This span will be nested under any parent trace (like the one in the pipeline)
    async def wrapper(*args, **kwargs):
        if not _is_configured():
            return await fn(*args, **kwargs)

        # args[0] = self (the tool class)
        # args[1] = user_id (required by all NutriBot tools)
        # args[2] = tool_arguments (dict)
        user_id = str(args[1]) if len(args) > 1 else "unknown"
        args_dict = args[2] if len(args) > 2 else kwargs

        # Extract session_id if passed from the pipeline
        session_id = args_dict.get("session_id") if isinstance(args_dict, dict) else None

        try:
            # Update the trace-level context
            langfuse.langfuse_context.update_current_trace(
                user_id=user_id,
                session_id=session_id,
                input=args_dict, # Explicitly capture relevant input
                name=f"nutribot:{fn.__name__}"
            )

            result = await fn(*args, **kwargs)
            
            # Explicitly capture relevant output
            langfuse.langfuse_context.update_current_observation(output=result)
            return result
        except Exception as exc:
            langfuse.langfuse_context.update_current_observation(
                level="ERROR",
                status_message=str(exc)
            )
            raise
    return wrapper
