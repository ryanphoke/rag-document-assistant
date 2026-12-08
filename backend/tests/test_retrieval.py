from app.retrieval import Hit, fuse


def hit(chunk_id: int) -> Hit:
    return Hit(chunk_id, "doc.md", "Doc", "markdown", None, None, "Doc > Part", "text", 0.7)


def ids(hits: list[Hit]) -> list[int]:
    return [h.chunk_id for h in hits]


def test_fusion_rewards_chunks_both_searches_agree_on():
    vector = [hit(1), hit(2), hit(3)]
    keyword = [hit(3), hit(4)]
    # 3 is third by vector but first by keyword, so it beats chunks only one search found.
    assert ids(fuse(vector, keyword))[0] == 3


def test_fusion_keeps_results_found_by_only_one_search():
    fused = ids(fuse([hit(1), hit(2)], [hit(9)]))
    assert set(fused) == {1, 2, 9}
    assert len(fused) == len(set(fused)), "a chunk appears once"


def test_fusion_of_a_single_ranking_keeps_its_order():
    assert ids(fuse([hit(5), hit(1), hit(7)])) == [5, 1, 7]
