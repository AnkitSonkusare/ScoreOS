from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import get_session_factory
from app.main import create_app
from app.services.adaptive_service import build_adaptive_context_block
from app.services.pyq_service import is_pyq_module_enabled


def _make_app(tmp_path: Path, name: str):
    settings = Settings(data_dir=tmp_path / name, auto_seed_local_embeddings=False)
    return create_app(settings_override=settings, use_keyring=False)


def test_pyq_parse_cluster_analytics_gaps_and_module_toggle(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "pyq_e2e")
    with TestClient(app) as client:
        # 1. Create subject + syllabus units/topics
        subj_id = client.post("/api/v1/subjects", json={"name": "Quantum Computing"}).json()["id"]
        u1_id = client.post(
            f"/api/v1/subjects/{subj_id}/units",
            json={"unit_number": 1, "title": "Wave Mechanics"},
        ).json()["id"]
        t_debroglie = client.post(
            f"/api/v1/units/{u1_id}/topics",
            json={"title": "de-Broglie wavelength"},
        ).json()["id"]
        client.post(
            f"/api/v1/units/{u1_id}/topics",
            json={"title": "Quantum Teleportation"},
        )

        # 2. Preview 2023 paper via raw text (free local regex parser)
        paper_2023 = (
            "End Sem Examination 2023\n"
            "Max Marks: 50\n"
            "Section A\n"
            "Q1. Define wave-particle duality and calculate the de-Broglie wavelength of an electron. [5 marks]\n"
            "Q2. Compare classical bits and qubits with examples. [5 marks]\n"
        )
        prev_2023 = client.post(
            "/api/v1/pyq/import/preview",
            data={"subject_id": subj_id, "raw_text": paper_2023, "title_hint": "End Sem 2023"},
        )
        assert prev_2023.status_code == 200
        draft1 = prev_2023.json()
        assert draft1["exam_year"] == 2023
        assert len(draft1["questions"]) == 2
        assert draft1["questions"][0]["marks"] == 5.0
        assert draft1["questions"][0]["topic_id"] == t_debroglie
        assert draft1["questions"][1]["question_type"] == "comparison"

        save1 = client.post("/api/v1/pyq/import/commit", json={
            "subject_id": subj_id,
            "title": draft1["title"],
            "exam_name": draft1["exam_name"],
            "exam_year": draft1["exam_year"],
            "total_marks": draft1["total_marks"],
            "parser_used": draft1["parser_used"],
            "questions": draft1["questions"],
        })
        assert save1.status_code == 200
        assert save1.json()["questions_saved"] == 2

        # 3. Import 2025 paper repeating Q1 almost verbatim -> must cluster!
        paper_2025 = (
            "End Sem Examination 2025\n"
            "Q1. Define wave-particle duality and calculate the de-Broglie wavelength of an electron. [7 marks]\n"
        )
        prev_2025 = client.post(
            "/api/v1/pyq/import/preview",
            data={"subject_id": subj_id, "raw_text": paper_2025, "title_hint": "End Sem 2025"},
        ).json()
        save2 = client.post("/api/v1/pyq/import/commit", json={
            "subject_id": subj_id,
            "title": prev_2025["title"],
            "exam_year": 2025,
            "parser_used": prev_2025["parser_used"],
            "questions": prev_2025["questions"],
        })
        assert save2.status_code == 200
        assert save2.json()["clusters_found"] == 1

        # 4. Analytics: 2 papers, 3 questions, 1 exact repeat cluster, 1 untested topic ("Quantum Teleportation")
        an = client.get(f"/api/v1/pyq/analytics?subject_id={subj_id}").json()
        assert an["papers_count"] == 2
        assert an["questions_count"] == 3
        assert an["repeated_clusters_count"] == 1
        assert an["clusters"][0]["match_type"] == "exact"
        assert an["clusters"][0]["year_span"] == "2023–2025"
        assert an["clusters"][0]["total_marks_seen"] == 12.0
        assert len(an["by_paper"]) == 2
        assert {bp["paper_label"] for bp in an["by_paper"]} == {"End Sem 2023", "End Sem 2025"}
        assert {ev["paper_label"] for ev in an["clusters"][0]["questions"]} == {"End Sem 2023", "End Sem 2025"}
        assert any(rt["topic_title"] == "de-Broglie wavelength" for rt in an["repeated_topics"])
        assert any(ut["topic_title"] == "Quantum Teleportation" for ut in an["untested_topics"])
        assert an["top_topics"][0]["topic_title"] == "de-Broglie wavelength"

        # 5. Practice attempt: rating Missed twice softly adds a Phase 2 KnowledgeGap!
        qs = client.get(f"/api/v1/pyq/questions?subject_id={subj_id}&repeats_only=true").json()
        assert len(qs) == 2
        qid = qs[0]["id"]
        att1 = client.post(f"/api/v1/pyq/questions/{qid}/attempts", json={"self_rating": "missed"}).json()
        assert att1["gap_created"] is False
        att2 = client.post(f"/api/v1/pyq/questions/{qid}/attempts", json={"self_rating": "missed"}).json()
        assert att2["gap_created"] is True

        gaps = client.get(f"/api/v1/adaptive/gaps?subject_id={subj_id}").json()
        assert any("de-Broglie" in g["concept"] for g in gaps)

        # 6. PYQ module toggle controls AI Chat pyq_hot hook dynamically
        with get_session_factory()() as db:
            assert is_pyq_module_enabled(db) is True
            block_on, _ = build_adaptive_context_block(db, subject_id=subj_id)
        assert "pyq_hot=" in block_on
        assert "de-Broglie" in block_on

        off = client.patch("/api/v1/modules/pyq_intelligence", json={"enabled": False})
        assert off.status_code == 200
        with get_session_factory()() as db:
            assert is_pyq_module_enabled(db) is False
            block_off, _ = build_adaptive_context_block(db, subject_id=subj_id)
        assert "pyq_hot=" not in block_off

        # Re-enable and delete 2025 paper -> clusters recompute cleanly to 0
        client.patch("/api/v1/modules/pyq_intelligence", json={"enabled": True})
        del_r = client.delete(f"/api/v1/pyq/papers/{save2.json()['paper_id']}")
        assert del_r.status_code == 204
        an_after = client.get(f"/api/v1/pyq/analytics?subject_id={subj_id}").json()
        assert an_after["papers_count"] == 1
        assert an_after["repeated_clusters_count"] == 0


def test_pyq_audit_repair_tabular_marks_and_zero_false_repeats(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "pyq_audit")
    with TestClient(app) as client:
        subj_id = client.post(
            "/api/v1/subjects", json={"name": "Introduction to Quantum Computing"}
        ).json()["id"]

        # 1. Audit endpoint detects duplicated parent marks, orphaned sub-parts, garbled markdown & doubled title
        audit_res = client.post(
            "/api/v1/pyq/import/audit",
            json={
                "subject_id": subj_id,
                "title": "Introduction to Quantum Computing Introduction to Quantum Computing 2025",
                "exam_name": "Introduction to Quantum Computing",
                "exam_year": 2025,
                "total_marks": 30,
                "raw_text": "MID-SEMESTER EXAMINATION\nMax Marks: 30\n| Q.1 | (i) State de Broglie | 5 | CO-1 |",
                "auto_fix": False,
                "questions": [
                    {"question_number": "Q1", "sub_label": "(i)", "question_text": "State de Broglie hypothesis.", "marks": 5},
                    {"question_number": "Q1", "sub_label": "(ii)", "question_text": "Find wavelength of electron.", "marks": 5},
                    {"question_number": "Q1", "sub_label": "(iii)", "question_text": "Comment on the results.", "marks": 5},
                    {"question_number": "Q2", "sub_label": None, "question_text": "Find output matrix **AND \\* (NOT ⊗ OR)**", "marks": 5},
                ],
            },
        )
        assert audit_res.status_code == 200
        codes = {i["code"] for i in audit_res.json()["draft"]["audit_issues"]}
        assert "DUPLICATE_EXAM_TITLE" in codes
        assert "DUPLICATE_GROUP_MARKS" in codes
        assert "ORPHANED_SUBPART" in codes
        assert "GARBLED_MARKDOWN" in codes

        # Auto-fix merges Q1(i)+(ii)+(iii) back into single Q1 (5M), cleans \* and title!
        fix_res = client.post(
            "/api/v1/pyq/import/audit",
            json={
                "subject_id": subj_id,
                "title": "Introduction to Quantum Computing Introduction to Quantum Computing 2025",
                "exam_name": "Introduction to Quantum Computing",
                "exam_year": 2025,
                "total_marks": 30,
                "raw_text": "MID-SEMESTER EXAMINATION\nMax Marks: 30\n| Q.1 | (i) State de Broglie | 5 | CO-1 |",
                "auto_fix": True,
                "questions": [
                    {"question_number": "Q1", "sub_label": "(i)", "question_text": "State de Broglie hypothesis.", "marks": 5},
                    {"question_number": "Q1", "sub_label": "(ii)", "question_text": "Find wavelength of electron.", "marks": 5},
                    {"question_number": "Q1", "sub_label": "(iii)", "question_text": "Comment on the results.", "marks": 5},
                    {"question_number": "Q2", "sub_label": None, "question_text": "Find output matrix **AND \\* (NOT ⊗ OR)**", "marks": 5},
                ],
            },
        ).json()
        fixed_draft = fix_res["draft"]
        assert fixed_draft["exam_name"] == "Mid Sem"
        assert fixed_draft["title"] == "Introduction to Quantum Computing · Mid Sem 2025"
        assert len(fixed_draft["questions"]) == 2
        assert fixed_draft["questions"][0]["marks"] == 5.0
        assert "Comment on the results." in fixed_draft["questions"][0]["question_text"]
        assert r"\*" not in fixed_draft["questions"][1]["question_text"]

        # 2. Tabular paper keeps sub-parts grouped with 1 mark cell (never 3×5M!)
        tbl_paper = (
            "MID-SEMESTER EXAMINATION\nDate of Exam: 17-10-25\nMax Marks: 30\n"
            "| Q. No. | Question | Marks | COs |\n|---|---|---|---|\n"
            "| Q.1 | (i) State de Broglie.<br>(ii) Find wavelength.<br>(iii) Comment on the results. | 5 | CO-1 |\n"
            "| Q.2 | Draw a well-labeled set-up of Davisson-Germer Experiment. | 5 | CO-1 |\n"
            "| Q.3 | Obtain second order differential, time-dependent Schrodinger Wave Equation. | 5 | CO-1 |\n"
        )
        prev_tbl = client.post(
            "/api/v1/pyq/import/preview",
            data={"subject_id": subj_id, "raw_text": tbl_paper, "auto_refine": "false"},
        ).json()
        assert prev_tbl["exam_year"] == 2025
        assert prev_tbl["exam_name"] == "Mid Sem"
        assert len(prev_tbl["questions"]) == 3
        assert sum(q["marks"] for q in prev_tbl["questions"]) == 15.0

        # 3. Single paper with similar questions -> STRICTLY 0 repeat clusters!
        save_a = client.post("/api/v1/pyq/import/commit", json={
            "subject_id": subj_id,
            "title": prev_tbl["title"],
            "exam_name": prev_tbl["exam_name"],
            "exam_year": 2025,
            "total_marks": 30,
            "parser_used": prev_tbl["parser_used"],
            "questions": [
                {"question_number": "Q1", "question_text": "Find the distance between the two vectors in complex space.", "marks": 5},
                {"question_number": "Q2", "question_text": "Find the angle between the two vectors in complex space.", "marks": 5},
                {"question_number": "Q3", "question_text": "Draw a well-labeled set-up of Davisson-Germer Experiment. Explain matter waves.", "marks": 5},
                {"question_number": "Q4", "question_text": "Obtain second order differential, time-dependent Schrodinger Wave Equation.", "marks": 5},
            ],
        }).json()
        assert save_a["clusters_found"] == 0

        # 4. Second paper with Stern-Gerlach & time-independent Schrodinger -> 0 same-question repeats,
        #    while honestly surfacing `same_type` patterns (e.g. Labeled Experiment Diagram)!
        save_b = client.post("/api/v1/pyq/import/commit", json={
            "subject_id": subj_id,
            "title": "Introduction to Quantum Computing · End Sem 2024",
            "exam_name": "End Sem",
            "exam_year": 2024,
            "total_marks": 50,
            "parser_used": "local_regex",
            "questions": [
                {"question_number": "Q1", "question_text": "Draw a neat labeled diagram for the Stern-Gerlach Experiment. Explain spin property.", "marks": 5},
                {"question_number": "Q2", "question_text": "Write the time-independent Schrodinger equation for a particle in a box.", "marks": 5},
            ],
        }).json()
        an_ab = client.get(f"/api/v1/pyq/analytics?subject_id={subj_id}").json()
        assert an_ab["same_question_clusters_count"] == 0
        assert an_ab["same_type_clusters_count"] >= 1
        assert all(c["match_type"] == "same_type" for c in an_ab["clusters"])

        # 5. LaTeX CO tags `5(\text{CO3,4/L3})` & `5(\text{CO3,4/L4})` stay SEPARATE (never merged!)
        co_audit = client.post(
            "/api/v1/pyq/import/audit",
            json={
                "subject_id": subj_id,
                "title": "End Sem 2024",
                "exam_name": "End Sem",
                "exam_year": 2024,
                "total_marks": 10,
                "raw_text": (
                    "3. (a) Unitary matrix U question. 5(\\text{CO3,4/L3})\n"
                    "(b) Classical billiard ball question. 5(\\text{CO3,4/L4})\n"
                ),
                "auto_fix": True,
                "questions": [
                    {"question_number": "Q3", "sub_label": "(a)", "question_text": "Unitary matrix U question.", "marks": 5},
                    {"question_number": "Q3", "sub_label": "(b)", "question_text": "Classical billiard ball question.", "marks": 5},
                ],
            },
        ).json()
        assert len(co_audit["draft"]["questions"]) == 2
        assert sum(q["marks"] for q in co_audit["draft"]["questions"]) == 10.0


def test_library_pyq_upload_auto_imports(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "pyq_auto")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Discrete Math"}).json()["id"]
        pyq_md = (
            "End Sem Examination 2024\nMax Marks: 20\n"
            "Q1. State and prove the Pigeonhole Principle with an example. [10 marks]\n"
            "Q2. Compare Sum Rule and Product Rule in combinatorics. [10 marks]\n"
        ).encode("utf-8")
        up = client.post(
            "/api/v1/documents/upload",
            files={"files": ("DM_EndSem_2024.md", pyq_md, "text/markdown")},
            data={"subject_id": subj_id, "category": "pyq"},
        )
        assert up.status_code == 201
        # Wait briefly for async worker to finish extraction + auto-import
        import time
        for _ in range(40):
            papers = client.get(f"/api/v1/pyq/papers?subject_id={subj_id}").json()
            if papers:
                break
            time.sleep(0.15)
        assert len(papers) == 1
        assert papers[0]["question_count"] == 2
        assert papers[0]["exam_year"] == 2024


def test_auto_repair_and_reimport_update_in_place_preserving_attempts(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "pyq_inplace")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Algorithms"}).json()["id"]
        # Create a paper with document_id=None
        saved = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": subj_id,
                "document_id": None,
                "title": "Algorithms Algorithms 2024",
                "exam_name": "Algorithms",
                "exam_year": 2024,
                "total_marks": 20,
                "parser_used": "local_regex",
                "questions": [
                    {"question_number": "Q1", "sub_label": "(a)", "question_text": "Explain dynamic programming.", "marks": 10},
                    {"question_number": "Q2", "sub_label": None, "question_text": "State greedy choice property.", "marks": 10},
                ],
            },
        ).json()
        orig_paper_id = saved["paper_id"]
        qs_before = client.get(f"/api/v1/pyq/questions?paper_id={orig_paper_id}").json()
        q1 = next(q for q in qs_before if q["question_number"] == "Q1")
        client.patch(f"/api/v1/pyq/questions/{q1['id']}", json={"is_flagged_revision": True})
        client.post(f"/api/v1/pyq/questions/{q1['id']}/attempts", json={"self_rating": "missed"})
        client.post(f"/api/v1/pyq/questions/{q1['id']}/attempts", json={"self_rating": "missed"})

        rep = client.post(f"/api/v1/pyq/papers/{orig_paper_id}/auto-repair")
        assert rep.status_code == 200
        assert rep.json()["paper_id"] == orig_paper_id

        papers = client.get(f"/api/v1/pyq/papers?subject_id={subj_id}").json()
        assert len(papers) == 1
        assert papers[0]["id"] == orig_paper_id

        qs_after = client.get(f"/api/v1/pyq/questions?paper_id={orig_paper_id}").json()
        q1_after = next(q for q in qs_after if q["question_number"] == "Q1")
        assert q1_after["id"] == q1["id"]
        assert q1_after["is_flagged_revision"] is True
        assert q1_after["missed_count"] == 2
        assert q1_after["attempt_count"] == 2

        # Also verify reimport updates a document-linked paper in place & preserves attempts
        doc_bytes = (
            "End Sem Examination 2024\nMax Marks: 20\n"
            "Q1. Explain merge sort recurrence. [10 marks]\n"
            "Q2. State master theorem. [10 marks]\n"
        ).encode("utf-8")
        up = client.post(
            "/api/v1/documents/upload",
            files={"files": ("Algo_2024.md", doc_bytes, "text/markdown")},
            data={"subject_id": subj_id, "category": "pyq"},
        )
        assert up.status_code == 201
        doc_id = up.json()["results"][0]["document"]["id"]
        import time
        for _ in range(40):
            ps = [p for p in client.get(f"/api/v1/pyq/papers?subject_id={subj_id}").json() if p["document_id"] == doc_id]
            if ps:
                break
            time.sleep(0.15)
        assert len(ps) == 1
        linked_paper_id = ps[0]["id"]
        lqs = client.get(f"/api/v1/pyq/questions?paper_id={linked_paper_id}").json()
        lq1 = next(q for q in lqs if q["question_number"] == "Q1")
        client.patch(f"/api/v1/pyq/questions/{lq1['id']}", json={"is_flagged_revision": True})
        client.post(f"/api/v1/pyq/questions/{lq1['id']}/attempts", json={"self_rating": "missed"})

        reimp = client.post(f"/api/v1/pyq/papers/{linked_paper_id}/reimport")
        assert reimp.status_code == 200
        assert reimp.json()["paper_id"] == linked_paper_id
        lqs_after = client.get(f"/api/v1/pyq/questions?paper_id={linked_paper_id}").json()
        lq1_after = next(q for q in lqs_after if q["question_number"] == "Q1")
        assert lq1_after["is_flagged_revision"] is True
        assert lq1_after["missed_count"] == 1
        assert lq1_after["attempt_count"] == 1


def test_ai_json_escaping_and_chunking() -> None:
    import pytest
    from app.core.exceptions import ScoreOSError
    from app.services.pyq_parser_service import _chunk_paper_by_pages, _parse_ai_json_response

    raw_fenced = (
        "```json\n"
        '{"exam_name":"End Sem","exam_year":2024,"total_marks":20,"questions":['
        '{"question_number":"Q1","question_text":"Find $\\frac{1}{\\sqrt{2}} \\psi$ for \\text{CO1}","marks":10}'
        "]}\n```"
    )
    parsed = _parse_ai_json_response(raw_fenced)
    assert parsed["exam_year"] == 2024
    assert r"\frac" in parsed["questions"][0]["question_text"]
    assert r"\psi" in parsed["questions"][0]["question_text"]
    assert r"\text" in parsed["questions"][0]["question_text"]

    with pytest.raises(ScoreOSError):
        _parse_ai_json_response("Sorry, I cannot extract JSON from this.")

    big_pages = "\n\n".join(f"<!-- page:{p} -->\n" + ("word " * 800) for p in range(1, 7))
    chunks = _chunk_paper_by_pages(big_pages, max_chars=6000)
    assert len(chunks) >= 4
    assert "<!-- page:6 -->" in chunks[-1]


def test_parser_co_marks_decimals_and_table_column_autodetect(tmp_path: Path) -> None:
    from app.services.pyq_parser_service import _extract_marks, _parse_pyq_locally
    from app.database.session import get_session_factory

    cleaned, marks = _extract_marks(r"Calculate the output. 5(\text{CO3,4/L3})")
    assert marks == 5.0
    assert "CO3" not in cleaned

    app = _make_app(tmp_path, "pyq_parser_fixes")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Physics"}).json()["id"]
        with get_session_factory()() as db:
            # Decimal 2.5 must NOT split as question Q2!
            txt = (
                "1. Consider a parallel plate capacitor with spacing.\n"
                "2.5 cm is the gap between the two plates.\n"
                "Calculate capacitance. [5 marks]\n"
                "2. State Gauss law in integral form. [5 marks]\n"
            )
            d = _parse_pyq_locally(txt, subject_id=subj_id, subject_name="Physics", db=db)
            assert [q.question_number for q in d.questions] == ["Q1", "Q2"]
            assert "2.5 cm" in d.questions[0].question_text

            # Table where question text is in column 3 (cols[2]), not cols[1]!
            tbl = (
                "MID-SEMESTER EXAMINATION\nMax Marks: 10\n"
                "| Q.No | CO | Question Text | Marks |\n|---|---|---|---|\n"
                "| Q.1 | CO1 | Explain Newton's second law with a clear example. | 5 |\n"
                "| Q.2 | CO2 | Derive the kinetic energy formula for a rigid body. | 5 |\n"
            )
            dt = _parse_pyq_locally(tbl, subject_id=subj_id, subject_name="Physics", db=db)
            assert len(dt.questions) == 2
            assert "Newton's second law" in dt.questions[0].question_text
            assert dt.questions[0].marks == 5.0


def test_no_hardcoded_aliases_or_proper_noun_rejection() -> None:
    import app.services.pyq_validator as pv
    import app.services.pyq_clustering_service as pc

    assert not hasattr(pv, "_TOPIC_ALIAS_RULES")
    assert not hasattr(pc, "_proper_nouns")
    assert pc._has_concept_conflict("Explain Alice method in networking.", "Explain Bob method in networking.") is False
    assert pc._has_concept_conflict("Find minimum value of function.", "Find maximum value of function.") is True


def test_recluster_after_delete_and_edit_uses_vectors_and_incremental_embed(tmp_path: Path) -> None:
    from unittest.mock import patch
    from app.services import pyq_clustering_service as pc

    app = _make_app(tmp_path, "pyq_vec_recluster")
    with TestClient(app) as client:
        subj_id = client.post("/api/v1/subjects", json={"name": "Networks"}).json()["id"]
        s1 = client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": subj_id,
                "title": "Mid Sem 2024",
                "exam_name": "Mid Sem",
                "exam_year": 2024,
                "parser_used": "local_regex",
                "questions": [
                    {"question_number": "Q1", "question_text": "Describe congestion control in TCP networks.", "marks": 5},
                    {"question_number": "Q2", "question_text": "Explain subnet masking with CIDR notation.", "marks": 5},
                ],
            },
        ).json()
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": subj_id,
                "title": "End Sem 2025",
                "exam_name": "End Sem",
                "exam_year": 2025,
                "parser_used": "local_regex",
                "questions": [
                    {"question_number": "Q1", "question_text": "How does congestion control work in TCP networks?", "marks": 5},
                ],
            },
        )
        qs = client.get(f"/api/v1/pyq/questions?paper_id={s1['paper_id']}").json()
        q2 = next(q for q in qs if q["question_number"] == "Q2")

        captured_vecs: list[object] = []
        orig_recomp = pc.recompute_subject_clusters

        def _spy(*args, **kwargs):
            captured_vecs.append(kwargs.get("vectors_by_qid"))
            return orig_recomp(*args, **kwargs)

        with patch("app.services.pyq_clustering_service.recompute_subject_clusters", side_effect=_spy), patch(
            "app.services.pyq_service.recompute_subject_clusters", side_effect=_spy
        ):
            r_del = client.delete(f"/api/v1/pyq/questions/{q2['id']}")
            assert r_del.status_code == 204
            assert len(captured_vecs) >= 1 and captured_vecs[-1] is not None

            q1 = next(q for q in qs if q["question_number"] == "Q1")
            captured_vecs.clear()
            r_patch = client.patch(
                f"/api/v1/pyq/questions/{q1['id']}",
                json={"question_text": "Explain congestion control mechanisms in TCP networks."},
            )
            assert r_patch.status_code == 200
            assert len(captured_vecs) >= 1 and captured_vecs[-1] is not None


def test_analytics_respects_saved_topic_and_subject_scoped_gaps(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "pyq_analytics_truth")
    with TestClient(app) as client:
        s1 = client.post("/api/v1/subjects", json={"name": "Subject One"}).json()["id"]
        s2 = client.post("/api/v1/subjects", json={"name": "Subject Two"}).json()["id"]
        u1 = client.post(f"/api/v1/subjects/{s1}/units", json={"unit_number": 1, "title": "Unit One"}).json()["id"]
        t_saved = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Alpha Topic"}).json()["id"]
        t_other = client.post(f"/api/v1/units/{u1}/topics", json={"title": "Thermodynamics Entropy"}).json()["id"]

        # Question explicitly saved with t_saved, even though wording mentions t_other
        client.post(
            "/api/v1/pyq/import/commit",
            json={
                "subject_id": s1,
                "title": "Mid Sem 2025",
                "exam_name": "Mid Sem",
                "exam_year": 2025,
                "parser_used": "manual",
                "questions": [
                    {
                        "question_number": "Q1",
                        "question_text": "Explain Thermodynamics Entropy in detail.",
                        "marks": 10,
                        "topic_id": t_saved,
                        "unit_id": u1,
                    }
                ],
            },
        )
        # Gap in s2 with identical concept name must NOT bleed into s1 analytics!
        client.post(
            "/api/v1/adaptive/gaps",
            json={"concept": "Alpha Topic", "subject_id": s2, "gap_type": "understanding", "source": "manual"},
        )
        an = client.get(f"/api/v1/pyq/analytics?subject_id={s1}").json()
        assert [t["topic_id"] for t in an["top_topics"]] == [t_saved]
        assert an["top_topics"][0]["has_open_gap"] is False
        assert any(ut["topic_id"] == t_other for ut in an["untested_topics"])


def test_preview_dedup_ignores_failed_document(tmp_path: Path) -> None:
    import hashlib
    from app.database.session import get_session_factory
    from app.models.document import Document

    app = _make_app(tmp_path, "pyq_dedup_status")
    with TestClient(app) as client:
        s1 = client.post("/api/v1/subjects", json={"name": "Biology"}).json()["id"]
        body = b"End Sem 2025\nMax Marks: 10\nQ1. Explain cell mitosis clearly. [10 marks]\n"
        sha = hashlib.sha256(body).hexdigest()
        with get_session_factory()() as db:
            db.add(
                Document(
                    subject_id=s1,
                    original_filename="failed_copy.txt",
                    stored_path="uploads/missing/failed_copy.txt",
                    mime_type="text/plain",
                    file_ext="txt",
                    file_size=len(body),
                    sha256_hash=sha,
                    category="pyq",
                    status="failed",
                    progress=0,
                )
            )
            db.commit()
        res = client.post(
            "/api/v1/pyq/import/preview",
            data={"subject_id": s1, "auto_refine": "false"},
            files={"file": ("good_copy.txt", body, "text/plain")},
        )
        assert res.status_code == 200
        assert len(res.json()["questions"]) == 1
