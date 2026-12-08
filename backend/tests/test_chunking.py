from app.chunking import _markdown_sections, _pack_subsections, chunk_markdown, split_spans


def test_spans_cover_text_with_overlap():
    text = " ".join(f"word{i}" for i in range(2000))
    spans = split_spans(text, size=500, overlap=100)
    assert spans[0][0] == 0 and spans[-1][1] == len(text)
    for (s1, e1), (s2, _) in zip(spans, spans[1:]):
        assert s2 < e1, "neighbouring chunks should overlap"
        assert e1 - s2 <= 100
    assert all(e - s <= 500 for s, e in spans)


def test_spans_prefer_sentence_boundaries():
    text = ("This is a sentence that goes on for a while. " * 40).strip()
    for s, e in split_spans(text, size=300, overlap=50)[:-1]:
        assert text[s:e].rstrip().endswith(".")


def test_markdown_sections_track_heading_path_and_ignore_code():
    md = "# Guide\nintro\n## Setup\nsteps\n```\n# not a heading\n```\n### Docker\nrun it\n## Usage\nuse it\n"
    sections = dict(_markdown_sections(md))
    assert sections["Guide"] == "intro"
    assert "# not a heading" in sections["Guide > Setup"]
    assert sections["Guide > Setup > Docker"] == "run it"
    assert sections["Guide > Usage"] == "use it"


def test_markdown_chunks_carry_section():
    md = "# Doc\n## Part\n" + ("Lorem ipsum dolor sit amet. " * 100)
    chunks = chunk_markdown(md, size=400, overlap=80)
    assert len(chunks) > 1
    assert all(c.section == "Doc > Part" for c in chunks)


def test_short_subsections_fold_into_parent_but_siblings_stay_apart():
    md = (
        "# Doc\n## Threats\n### Fatigue\nAttackers send push prompts.\n"
        "#### Mitigations\n- Use number matching.\n"
        "### Phishing\nFake login pages that look like the real sign-in screen.\n"
    )
    chunks = chunk_markdown(md, size=400, overlap=50)
    by_section = {c.section: c.content for c in chunks}
    fatigue = by_section["Doc > Threats > Fatigue"]
    assert "push prompts" in fatigue and "Mitigations" in fatigue and "number matching" in fatigue
    assert "Fake login" not in fatigue, "siblings must not be merged"
    assert "Doc > Threats > Phishing" in by_section


def test_a_topic_stays_whole_when_its_parent_is_too_big_to_pack():
    # The parent's subtree doesn't fit, so it must split by child topic, keeping
    # each topic's intro with its own sub-sections.
    sections = [
        ("Attacks", "Overview. " * 20),
        ("Attacks > Fatigue", "Push bombing."),
        ("Attacks > Fatigue > Mitigations", "Number matching."),
        ("Attacks > Phishing", "Fake pages. " * 20),
    ]
    packed = dict(_pack_subsections(sections, size=250))
    assert "Number matching" in packed["Attacks > Fatigue"]
    assert "Attacks > Fatigue > Mitigations" not in packed
    assert "Push bombing" not in packed["Attacks"]


def test_subsections_that_do_not_fit_stay_separate():
    long_body = "Word " * 100
    sections = [("A", "intro"), ("A > B", long_body)]
    assert [p for p, _ in _pack_subsections(sections, size=200)] == ["A", "A > B"]
