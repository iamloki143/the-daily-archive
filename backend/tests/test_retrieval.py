from app.models import Article
from app.retrieval import retrieve_evidence


def ask(db, q, section="Football", article=None, hist=None):
    return retrieve_evidence(db, q, section=section, article=article, history_user_messages=hist, allow_external=False)


def test_man_utd_only_returns_man_utd(client, db):
    r = ask(db, "Why is Manchester United struggling?")
    titles = [i["title"] for i in r.items]
    assert len(titles) == 3 and all("Man" in t or "Pochettino" in t for t in titles)
    assert not any("Inverurie" in t or "Senate" in t or "Parliament" in t for t in titles)


def test_cross_section_ai_and_football(client, db):
    r = ask(db, "How is artificial intelligence changing football?")
    cats = {i["category"] for i in r.items}
    assert "Technology" in cats
    assert any("scout" in i["title"] for i in r.items)
    assert r.stats["layers"]["cross_section"] >= 1


def test_womens_world_cup_not_polluted(client, db):
    r = ask(db, "Tell me the history of the FIFA Women's World Cup")
    assert [i["title"] for i in r.items] == ["Scotland's World Cup dream ends despite win in Sweden"]


def test_comparison_covers_both_sides(client, db):
    r = ask(db, "Compare Real Madrid and Manchester City")
    titles = " ".join(i["title"] for i in r.items)
    assert "Real Madrid" in titles and "Man City" in titles


def test_followup_inherits_entity(client, db):
    art = db.get(Article, 3)
    r = ask(db, "Why is that happening?", article=art, hist=["Why is Manchester United struggling?"])
    assert r.plan.is_followup and r.plan.inherited_entities == ["manchester united"]
    assert all("Inverurie" not in i["title"] for i in r.items)


def test_views_never_promote_irrelevant(client, db):
    from app.models import ArticleView
    inv = db.query(Article).filter(Article.headline.like("Local side%")).one()
    db.add(ArticleView(article_id=inv.id, viewed_at="2026-12-05", view_count=500)); db.commit()
    r = ask(db, "Why is Manchester United struggling?")
    assert inv.id not in [i["id"] for i in r.items]


def test_word_boundary_topic(client):
    # "ucl" must not match "nuclear"; Champions League only matches the real article
    assert [a["headline"] for a in client.get("/api/news?topic=Champions League").json()] == ["Real Madrid win Champions League tie"]


def test_retrieval_limit_respected(client, db, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "RETRIEVAL_LIMIT", 2)
    assert len(ask(db, "football").items) <= 2
