import unittest
from unittest.mock import Mock, patch

import requests
from agent.embeddings import ZhipuEmbeddings


class EmbeddingsTest(unittest.TestCase):
    @patch("agent.embeddings.requests.post")
    def test_batches_and_restores_api_index_order(self, post):
        def reply(*args, **kwargs):
            batch = kwargs["json"]["input"]
            response = Mock()
            response.json.return_value = {"data": [
                {"index": i, "embedding": [float(value)]}
                for i, value in reversed(list(enumerate(batch)))
            ]}
            return response
        post.side_effect = reply
        vectors = ZhipuEmbeddings(api_key="test-only").embed_documents([str(i) for i in range(65)])
        self.assertEqual(vectors, [[float(i)] for i in range(65)])
        self.assertEqual(post.call_count, 2)

    @patch("agent.embeddings.requests.post")
    def test_empty_documents_make_no_request(self, post):
        self.assertEqual(ZhipuEmbeddings(api_key="test-only").embed_documents([]), [])
        post.assert_not_called()

    @patch("agent.embeddings.requests.post")
    def test_http_failure_is_not_silently_treated_as_vectors(self, post):
        post.return_value.raise_for_status.side_effect = requests.HTTPError("unavailable")
        with self.assertRaises(requests.HTTPError):
            ZhipuEmbeddings(api_key="test-only").embed_query("movie")

    @patch("agent.embeddings.requests.post")
    def test_missing_vector_is_rejected(self, post):
        post.return_value.json.return_value = {"data": []}
        with self.assertRaises(ValueError):
            ZhipuEmbeddings(api_key="test-only").embed_query("movie")


if __name__ == "__main__":
    unittest.main()
