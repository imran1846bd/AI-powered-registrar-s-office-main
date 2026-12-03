"""Local Ollama document embeddings with a fingerprinted disk cache."""
import hashlib
import json
import logging
import math
import os
import time
from pathlib import Path
from threading import Lock
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

class OllamaEmbeddings:
    def __init__(self, base_url, model, cache_path, timeout=120):
        self.url = base_url.rstrip('/').removesuffix('/v1') + '/api/embed'
        self.model = model
        self.cache_path = Path(cache_path)
        self.timeout = timeout
        self._lock = Lock()
        self._fingerprint = None
        self._vectors = None
        self._retry_at = 0.0

    def _embed(self, texts):
        req = urllib.request.Request(self.url, json.dumps({'model': self.model, 'input': texts,
                  'keep_alive': os.getenv('LLM_KEEP_ALIVE', '30m')}).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            result = json.load(response).get('embeddings', [])
        if len(result) != len(texts) or not all(isinstance(v, list) and v for v in result):
            raise ValueError('invalid embedding response')
        return result

    def document_vectors(self, chunks):
        texts = [f'{c.title}\n{c.section}\n{c.text}' for c in chunks]
        digest = hashlib.sha256(json.dumps([self.model, texts], ensure_ascii=False).encode()).hexdigest()
        with self._lock:
            if self._fingerprint == digest and self._vectors is not None:
                return self._vectors
            try:
                saved = json.loads(self.cache_path.read_text())
                if saved.get('fingerprint') == digest and len(saved['vectors']) == len(texts):
                    self._fingerprint, self._vectors = digest, saved['vectors']
                    return self._vectors
            except (OSError, KeyError, ValueError, TypeError):
                pass
            vectors = self._embed(['search_document: ' + text for text in texts])
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + f'.{os.getpid()}.tmp')
            try:
                tmp.write_text(json.dumps({'fingerprint': digest, 'vectors': vectors}))
                os.replace(tmp, self.cache_path)
            except OSError:
                logger.warning('Could not persist embedding cache; continuing in memory')
            self._fingerprint, self._vectors = digest, vectors
            return vectors

    def similarities(self, query, chunks):
        if time.monotonic() < self._retry_at:
            return None
        try:
            vectors = self.document_vectors(chunks)
            q = self._embed(['search_query: ' + query])[0]
            def cosine(v):
                if len(q) != len(v):
                    raise ValueError('embedding dimensions differ')
                denom = math.sqrt(sum(x*x for x in q) * sum(x*x for x in v))
                return sum(a*b for a,b in zip(q,v)) / denom if denom else 0.0
            return [cosine(v) for v in vectors]
        except (OSError, urllib.error.URLError, ValueError, TypeError, KeyError) as error:
            # Avoid repeatedly blocking every request if the embedding model is missing.
            self._retry_at = time.monotonic() + 30
            logger.warning('Hybrid search unavailable; using BM25: %s', error)
            return None
