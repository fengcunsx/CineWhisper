"""Bundled online ALS-result lookup; training remains in the offline project.

Preserves the recommendMCP tool's precomputed results and genre cold-start
contract, without importing a second checkout during local startup.
"""
import os
from mcp.server import FastMCP
from sqlalchemy import create_engine, text
from agent.config.settings import DB_URL

app = FastMCP("movie recommend", host="127.0.0.1", port=int(os.getenv("MCP_PORT", "8000")))
engine = create_engine(DB_URL, pool_pre_ping=True)


@app.tool(name="recommend")
def recommend(userID: str) -> list[tuple[int, float]]:
    """Return precomputed (movie_id, score) recommendations for a user."""
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT movie_id, rating FROM movierecommendation "
            "WHERE user_id = :user_id ORDER BY movie_rank"
        ), {"user_id": int(userID)}).all()
        if rows:
            return [(int(mid), float(score or 0)) for mid, score in rows if mid is not None]
        rows = connection.execute(text(
            "SELECT movie_id, rank FROM top WHERE rank <= 2 ORDER BY rank"
        )).all()
        return [(int(mid), (3 - int(rank)) / 2) for mid, rank in rows]


if __name__ == "__main__":
    app.run(transport="streamable-http")
