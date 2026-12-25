import pytest
from sqlalchemy import func, select

import ingest
from ai import AIError
from database import Document, Passage
from documents import DocumentError, Section
from ingest import delete_document, ingest_document, ingest_folder
from search import search


def count(sessions, table):
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(table))


def test_best_matching_passage_comes_first_with_its_source(sessions, embedder):
    ingest_document(sessions, embedder, "fees.md", b"# Fees\n\n## Lessons\n\nA lesson costs $45.")
    ingest_document(sessions, embedder, "contact.md", b"# Contact\n\nThe office opens at ten.")
    results = search(sessions, embedder, "What does a lesson cost?")
    assert (results[0].document, results[0].heading) == ("fees.md", "Lessons")
    assert results[0].text == "A lesson costs $45."
    assert 1 >= results[0].score > results[1].score


def test_search_returns_at_most_the_number_asked_for(sessions, embedder):
    ingest_document(sessions, embedder, "a.md", b"# A\n\none\n\n## B\n\ntwo\n\n## C\n\nthree")
    assert len(search(sessions, embedder, "one", limit=2)) == 2


def test_search_with_no_documents_finds_nothing(sessions, embedder):
    assert search(sessions, embedder, "anything") == []


def test_changed_document_replaces_its_old_passages(sessions, embedder):
    ingest_document(sessions, embedder, "fees.md", b"# Fees\n\n## Old\n\nIt was $40.\n\n## B\n\nx")
    ingest_document(sessions, embedder, "fees.md", b"# Fees\n\nNow it is $45.")
    assert count(sessions, Document) == count(sessions, Passage) == 1
    assert [r.text for r in search(sessions, embedder, "was $40")] == ["Now it is $45."]


def test_unchanged_document_is_not_embedded_again(sessions, embedder):
    assert ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.") is True
    assert ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.") is False
    assert embedder.embedded_texts == ["Same."]


def test_new_embedding_model_embeds_documents_again(sessions, embedder):
    ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.")
    embedder.name = "another-model"
    assert ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.") is True
    assert count(sessions, Passage) == 1


def test_better_splitting_embeds_documents_again(sessions, embedder, monkeypatch):
    ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.")
    monkeypatch.setattr(ingest, "split_document", lambda *_: ("A", [Section("New", "Same.")]))
    assert ingest_document(sessions, embedder, "a.md", b"# A\n\nSame.") is True
    assert count(sessions, Passage) == 1


def test_deleted_document_leaves_no_passages(sessions, embedder):
    ingest_document(sessions, embedder, "a.md", b"# A\n\nText.")
    assert delete_document(sessions, "a.md") is True
    assert delete_document(sessions, "a.md") is False
    assert count(sessions, Document) == count(sessions, Passage) == 0


def test_failed_embedding_keeps_the_old_version(sessions, embedder):
    ingest_document(sessions, embedder, "a.md", b"# A\n\nOld text.")

    def fail(passages):
        raise RuntimeError("service down")

    embedder.embed_documents = fail
    with pytest.raises(RuntimeError):
        ingest_document(sessions, embedder, "a.md", b"# A\n\nNew text.")
    assert [r.text for r in search(sessions, embedder, "text")] == ["Old text."]


def test_folder_adds_updates_and_removes(sessions, embedder, tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nOne.")
    (tmp_path / "b.md").write_text("# B\n\nTwo.")
    assert ingest_folder(sessions, embedder, tmp_path).updated == ["a.md", "b.md"]

    (tmp_path / "a.md").unlink()
    report = ingest_folder(sessions, embedder, tmp_path)
    assert (report.updated, report.unchanged, report.removed) == ([], ["b.md"], ["a.md"])


def test_unreadable_file_is_reported_and_keeps_its_old_version(sessions, embedder, tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nOne.")
    (tmp_path / "b.md").write_text("# B\n\nTwo.")
    ingest_folder(sessions, embedder, tmp_path)
    (tmp_path / "a.md").write_text("   ")
    (tmp_path / "b.md").write_text("# B\n\nTwo, updated.")
    report = ingest_folder(sessions, embedder, tmp_path)
    assert (report.updated, report.removed, list(report.failed)) == (["b.md"], [], ["a.md"])
    assert count(sessions, Document) == 2


def test_removed_file_is_gone_even_if_the_ai_then_fails(sessions, embedder, tmp_path):
    ingest_document(sessions, embedder, "withdrawn.md", b"# Old\n\nWithdrawn policy.")
    (tmp_path / "a.md").write_text("# A\n\nOne.")

    def fail(passages):
        raise AIError("free limit reached")

    embedder.embed_documents = fail
    with pytest.raises(AIError):
        ingest_folder(sessions, embedder, tmp_path)
    assert count(sessions, Document) == 0


def test_files_that_are_not_loaded_are_reported(sessions, embedder, tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nOne.")
    (tmp_path / "old.doc").write_bytes(b"x")
    (tmp_path / "2027").mkdir()
    (tmp_path / "2027" / "fees.md").write_text("# Fees\n\nNew.")
    (tmp_path / "~$a.docx").write_bytes(b"Word makes this while a file is open")
    (tmp_path / ".DS_Store").write_bytes(b"x")
    report = ingest_folder(sessions, embedder, tmp_path)
    assert (report.updated, report.failed) == (["a.md"], {})
    assert report.skipped == ["2027/fees.md", "old.doc"]


def test_empty_folder_does_not_wipe_the_documents(sessions, embedder, tmp_path):
    ingest_document(sessions, embedder, "a.md", b"# A\n\nText.")
    with pytest.raises(DocumentError):
        ingest_folder(sessions, embedder, tmp_path)
    assert count(sessions, Document) == 1
