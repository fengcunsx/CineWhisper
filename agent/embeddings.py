"""Zhipu embedding HTTP adapter without the legacy SDK's conflicting JWT pin."""
import requests
from langchain_core.embeddings import Embeddings


class ZhipuEmbeddings(Embeddings):
    def __init__(self, *, model="embedding-3", api_key: str):
        if not api_key:
            raise ValueError("ZHIPU_API_KEY is required")
        self.model = model
        self.api_key = api_key

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for start in range(0, len(texts), 64):
            batch = texts[start:start + 64]
            response = requests.post(
                "https://open.bigmodel.cn/api/paas/v4/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": batch}, timeout=60,
            )
            response.raise_for_status()
            items = sorted(response.json()["data"], key=lambda item: item["index"])
            if len(items) != len(batch):
                raise ValueError("Embedding API returned an unexpected number of vectors")
            vectors.extend(item["embedding"] for item in items)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
