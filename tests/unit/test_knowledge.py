import pytest

from registrar_agent.config.settings import PROJECT_ROOT
from registrar_agent.knowledge.loader import load_chunks
from registrar_agent.knowledge.retriever import KnowledgeBase


@pytest.fixture(scope="module")
def kb():
    return KnowledgeBase.from_directory(PROJECT_ROOT / "knowledge_base")


@pytest.mark.parametrize(
    ("question", "source"),
    [
        ("what is the maximum number of credits I can take", "policies/registration.md"),
        ("how is GPA calculated", "policies/grading.md"),
        ("can my parents see my grades", "policies/ferpa.md"),
        ("how much does an official transcript cost", "policies/transcripts.md"),
        ("what GPA do I need for magna cum laude", "policies/graduation.md"),
        ("when is spring break", "calendar/academic_calendar_2026_2027.md"),
    ],
)
def test_questions_find_the_right_document(kb, question, source):
    assert kb.search(question)[0].chunk.source == source


def test_unrelated_question_finds_nothing(kb):
    assert kb.search("best pizza recipe") == []


def test_archive_folder_is_skipped(tmp_path):
    (tmp_path / "archive").mkdir()
    (tmp_path / "archive" / "old.md").write_text("# Old\n\n## Fees\nTranscripts cost $5.")
    (tmp_path / "current.md").write_text(
        "---\ntitle: Current\neffective: 2026-08-01\n---\n# Current\n\n## Fees\nTranscripts cost $10.")
    [chunk] = load_chunks(tmp_path)
    assert (chunk.title, chunk.section, chunk.effective) == ("Current", "Fees", "2026-08-01")
