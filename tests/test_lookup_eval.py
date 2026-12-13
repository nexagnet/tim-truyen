"""Lệnh đo độ chính xác tìm truyện qua video: đọc file mẫu, tính đúng các số mục 8.2."""
import json

import pytest

from app.lookup import store
from app.lookup.models import SolutionCandidate, VideoSolution, VnLink, VnSite
from app.lookup.store import utcnow
from scripts import lookup_eval

A, B, C, D, E = "aaaaaaaaaa1", "bbbbbbbbbb2", "cccccccccc3", "dddddddddd4", "eeeeeeeeee5"


def _line(video, **fields):
    return json.dumps({"url": f"https://youtu.be/{video}", "kind": "short", **fields}, ensure_ascii=False)


def _work(key, zh=None, vi=None, hv=None):
    return {"work_key": key, "title_zh": zh, "title_vi": vi, "title_hv": hv}


def test_load_gold_skips_blank_and_checks_lines():
    rows, blank = lookup_eval.load_gold([_line(A, answer_title_vi="Kiếm Lai"), json.dumps({"url": ""}), ""])
    assert blank == 1 and rows[0]["video_id"] == A and rows[0]["is_novel"] is True
    with pytest.raises(lookup_eval.GoldError, match="dòng 1"):
        lookup_eval.load_gold([_line(A)])                       # truyện mà không có đáp án
    with pytest.raises(lookup_eval.GoldError, match="rút gọn"):
        lookup_eval.load_gold([json.dumps({"url": "https://vt.tiktok.com/ZSabc123/", "answer_title_vi": "X"})])
    with pytest.raises(lookup_eval.GoldError, match="JSON"):
        lookup_eval.load_gold(["{không phải json"])


def test_is_answer_by_key_zh_then_vietnamese_name():
    row = {"answer_title_zh": "剑来", "answer_title_vi": "", "answer_work_key": ""}
    assert lookup_eval.is_answer(row, _work("w1", zh="剑来"))
    assert lookup_eval.is_answer({"answer_title_vi": "kiem lai"}, _work("w1", hv="Kiếm Lai"))
    assert not lookup_eval.is_answer({"answer_work_key": "w2", "answer_title_zh": "剑来"}, _work("w1", zh="剑来"))
    assert not lookup_eval.is_answer(row, None)


def test_measure_counts_every_metric():
    gold, _ = lookup_eval.load_gold([
        _line(A, answer_title_vi="Kiếm Lai"),                      # chốt đúng, có link sống
        _line(B, answer_title_vi="Đấu Phá"),                       # đúng ở vị trí 2
        _line(C, answer_title_vi="Kiếm Lai", kind="long"),         # chốt sai truyện
        _line(D, is_novel=False),                                  # từ chối đúng
        _line(E, is_novel=False),                                  # bị chốt nhầm
        json.dumps({"url": "https://www.youtube.com/watch?v=ffffffffff6", "answer_title_vi": "Truyện Lạ"}),
    ])
    kiem, dau, other = _work("w1", hv="Kiếm Lai"), _work("w2", vi="Đấu Phá Thương Khung", hv="Đấu Phá"), _work("w3", hv="Khác")
    results = {
        ("youtube", A): {"status": "solved", "ranked": [kiem], "live_links": 2},
        ("youtube", B): {"status": "candidates", "ranked": [other, dau], "live_links": 0},
        ("youtube", C): {"status": "solved", "ranked": [other], "live_links": 1},
        ("youtube", D): {"status": "not_novel", "ranked": [], "live_links": 0},
        ("youtube", E): {"status": "solved", "ranked": [other], "live_links": 1},
    }
    report = lookup_eval.measure(gold, results, [kiem, dau, other])
    counts, metrics = report["counts"], report["metrics"]
    assert counts["in_library"] == 3 and counts["not_in_library"] == 1 and counts["missing"] == 1
    assert metrics["top1"] == round(1 / 3, 4) and metrics["top3"] == round(2 / 3, 4)
    assert metrics["wrong_confident"] == round(2 / 3, 4)
    assert metrics["reject"] == 0.5 and metrics["live_link"] == 1.0
    assert report["pass"] == {"top1": False, "top3": False, "wrong_confident": False, "reject": False, "live_link": True}
    assert report["by_kind"]["long"] == {"videos": 1, "top1": 0, "in_library": 1, "top1_rate": 0.0}
    whys = {(m["line"], m["why"]) for m in report["misses"]}
    assert (3, "chốt sai") in whys and (6, "chưa có kết quả") in whys
    assert "Đúng ở vị trí 1" in lookup_eval.render(report, blank=24)


def test_measure_with_nothing_measurable():
    report = lookup_eval.measure([], {}, [])
    assert all(value is None for value in report["metrics"].values())
    assert "chưa đo được" in lookup_eval.render(report, blank=30)


def test_template_file_is_valid_and_blank():
    from pathlib import Path
    lines = Path("docs/lookup-gold.jsonl").read_text(encoding="utf-8").splitlines()
    rows, blank = lookup_eval.load_gold(lines)
    assert rows == [] and blank == 30
    kinds = [json.loads(line)["kind"] for line in lines]
    assert kinds.count("short") == kinds.count("long") == kinds.count("tiktok") == 10


@pytest.mark.asyncio
async def test_load_results_reads_saved_answers(db):
    kiem = await store.upsert_work(db, work_key="w1", title_hv="Kiếm Lai", title_zh="剑来")
    dau = await store.upsert_work(db, work_key="w2", title_hv="Đấu Phá")
    site = VnSite(host="truyen-a.vn", name="A", enabled=True)
    db.add(site)
    await db.flush()
    db.add(VnLink(work_id=kiem.id, site_id=site.id, url="https://truyen-a.vn/kiem-lai", status="alive", last_ok_at=utcnow()))
    solved = VideoSolution(platform="youtube", video_id=A, url=f"https://youtu.be/{A}", status="solved", work_id=kiem.id)
    pending = VideoSolution(platform="youtube", video_id=B, url=f"https://youtu.be/{B}", status="candidates")
    db.add_all([solved, pending])
    await db.flush()
    db.add_all([SolutionCandidate(solution_id=pending.id, work_id=dau.id, rank=2),
                SolutionCandidate(solution_id=pending.id, work_id=kiem.id, rank=1)])
    await db.commit()
    gold, _ = lookup_eval.load_gold([_line(A, answer_title_zh="剑来"), _line(B, answer_title_vi="Đấu Phá"), _line(C, is_novel=False)])
    results, library = await lookup_eval.load_results(db, gold)
    assert results[("youtube", A)]["live_links"] == 1
    assert [w["work_key"] for w in results[("youtube", B)]["ranked"]] == ["w1", "w2"]
    assert ("youtube", C) not in results
    assert sorted(w["work_key"] for w in library) == ["w1", "w2"]
    report = lookup_eval.measure(gold, results, library)
    assert report["metrics"]["top1"] == 0.5 and report["metrics"]["top3"] == 1.0
