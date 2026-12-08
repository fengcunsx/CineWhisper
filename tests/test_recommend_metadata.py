"""RAG documents may have null cast/director fields in the restored index."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import agent  # Sets up the project's existing flat import paths.
from langchain_core.documents import Document
from agent.subagent.recommandAgent import RecommendAgentBuilder


class DocumentsReady(Exception):
    """Stop before external reranking and database calls."""


class RecommendMetadataTest(unittest.TestCase):
    def test_rag_handles_missing_cast_and_director(self):
        for metadata in (
            {"id": 2520, "actor": None, "director": ["Director"]},
            {"id": 219, "actor": ["Actor"], "director": None},
            {"id": 1},
        ):
            with self.subTest(metadata=metadata):
                builder = RecommendAgentBuilder.__new__(RecommendAgentBuilder)
                builder.rag_movie_count = 1
                builder.rag = Mock()
                builder.rag.similarity_search.return_value = [
                    Document(page_content="Movie overview", metadata=metadata)
                ]
                builder._RecommendAgentBuilder__ragPromptTool = lambda state: "comedy"

                def rerank(ids, documents, query):
                    self.assertEqual(ids, [metadata["id"]])
                    self.assertIn("Movie overview", documents[0])
                    self.assertNotIn("None", documents[0])
                    raise DocumentsReady

                builder._RecommendAgentBuilder__ragRerankTool = rerank
                node = builder._ragBuilder()
                with self.assertRaises(DocumentsReady):
                    asyncio.run(node(SimpleNamespace(user_id="test")))


if __name__ == "__main__":
    unittest.main()
