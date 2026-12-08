from app import grounding as g


def test_numbers_quotes_names():
    ev = ["Manchester United beat Coventry City 3-1 on Saturday."]
    out = g.enforce("United won 3-1 [1]. They also scored 5 times against Arsenal in 2019.", ev)
    assert "3-1" in out.text and "Arsenal" not in out.text and "2019" not in out.text


def test_question_numbers_allowed():
    out = g.enforce("The 2008 squad is not covered by the sources.", ["x"], extra_allowed="compare with the 2008 squad")
    assert "2008" in out.text


def test_inline_sources_block_stripped():
    assert g.strip_model_sources_block("Fact [1].\n\n**Sources:** 1. Made up") == "Fact [1]."
    assert g.strip_model_sources_block("Fact [1].\n\nSources:\n1. A\n2. B") == "Fact [1]."


def test_citation_validation():
    text, cited = g.valid_citations("A [1]. B [7]. C [1, 2].", 2)
    assert "[7]" not in text and cited == {1, 2}
