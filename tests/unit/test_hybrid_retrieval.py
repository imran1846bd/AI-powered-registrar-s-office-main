import json
from registrar_agent.knowledge.loader import Chunk
from registrar_agent.knowledge.retriever import KnowledgeBase
from registrar_agent.knowledge.embeddings import OllamaEmbeddings

def chunk(section, text):
    return Chunk('policies/test.md', 'Test Policy', section, text, '2026', '')

def test_hybrid_finds_semantic_match_without_keyword_overlap():
    chunks = [chunk('Withdrawal', 'Leave a course before the deadline.'), chunk('Other', 'Dining and residence.')]
    class Embeddings:
        def similarities(self, query, documents): return [0.9, 0.2]
    hits = KnowledgeBase(chunks, embedder=Embeddings()).search('abandon class')
    assert hits[0].chunk.section == 'Withdrawal'
    assert hits[0].chunk.source == 'policies/test.md'

def test_hybrid_falls_back_when_embeddings_unavailable():
    chunks = [chunk('Registration', 'Registration course credit limit and registration load.')]
    class Embeddings:
        def similarities(self, query, documents): return None
    assert KnowledgeBase(chunks, embedder=Embeddings()).search('registration', min_score=0.1)[0].chunk.section == 'Registration'

def test_cache_invalidation_when_document_changes(tmp_path, monkeypatch):
    model = OllamaEmbeddings('http://localhost:11434', 'embed', tmp_path / 'cache.json')
    seen = []
    def embed(texts):
        seen.append(texts)
        return [[1.0, 0.0] for _ in texts]
    monkeypatch.setattr(model, '_embed', embed)
    model.document_vectors([chunk('A', 'old')]); model.document_vectors([chunk('A', 'old')])
    model.document_vectors([chunk('A', 'new')])
    assert len(seen) == 2
    assert json.loads((tmp_path / 'cache.json').read_text())['fingerprint']


def test_policy_changes_are_reindexed_without_restart(tmp_path):
    path = tmp_path / 'policy.md'
    path.write_text('# Policy\n\n## Fees\nTranscript processing fee is ten dollars.')
    kb = KnowledgeBase.from_directory(tmp_path)
    assert kb.search('transcript processing fee', min_score=0.1)
    path.write_text('# Policy\n\n## Deadlines\nAppeals close in November.')
    assert kb.search('appeals november', min_score=0.1)[0].chunk.section == 'Deadlines'
    assert not kb.search('transcript processing fee', min_score=0.1)
