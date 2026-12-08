from app.chunking import _markdown_sections, chunk_markdown, split_spans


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
