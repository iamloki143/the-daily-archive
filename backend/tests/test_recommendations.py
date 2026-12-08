from app.models import Article, FollowedTopic
from app.recommendation_service import extract_article_signals, index_article, recommendations


def test_multiword_entities_are_kept_as_single_entities(db):
    article = Article(id=9001, category="Technology", headline="A.P.J. Abdul Kalam inspires a new science programme",
                      subheading="", content="The life of A.P.J. Abdul Kalam is remembered.", is_demo=False,
                      published_at="2026-12-08")
    entities, topics = extract_article_signals(article, db)
    assert any(e["key"] == "a p j abdul kalam" for e in entities)
    assert not any(t["name"].lower() in {"abdul", "kalam"} for t in topics)


def test_recommendations_prioritize_followed_entities(db):
    first = Article(id=9002, category="Football", headline="Manchester United announce a new manager",
                    subheading="", content="Manchester United confirm the appointment.", is_demo=False,
                    published_at="2026-12-08")
    second = Article(id=9003, category="World Politics", headline="Parliament debates a new bill",
                     subheading="", content="Lawmakers debated the proposal.", is_demo=False,
                     published_at="2026-12-08")
    db.add_all([first, second, FollowedTopic(name="Manchester United", topic_type="Team", created_at="")])
    db.commit()
    index_article(db, first); index_article(db, second); db.commit()
    result = recommendations(db, 10)
    assert result[0]["article_id"] == first.id
    assert "Manchester United" in result[0]["matched_entities"]
