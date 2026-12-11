"""Deterministic end-to-end recommendation scenario (brief section 17).

Follow Paleontology -> relevant stories rank first; follow Manchester United; read ONE unrelated
gaming article (a neutral open-world RPG story; deliberately NOT Rockstar/GTA) and check it does not
take over the feed; inspect scores/explanations; unfollow Paleontology and check its influence is gone.
"""
from test_recommendation_engine import follow, headlines, recs, story
from app.database import SessionLocal
from app.models import Article

PALEO = ["Palaeontologists unearth fossil of a new dinosaur species in Patagonia",
         "Prehistoric marine reptile fossil reveals how ichthyosaurs hunted"]
VENTS = ["Hydrothermal vents on the Atlantic seafloor host unknown microbes"]
UNITED = ["Manchester United beat Brighton 2-1 at Old Trafford"]
GAMING = ["Open-world RPG Ashen Realms tops the sales charts", "Ashen Realms patch fixes the horse-riding bug",
          "Ashen Realms studio confirms expansion for next spring"]
NOISE = ["Parliament passes the annual budget after a long debate", "Chelsea sign a new midfielder on a five-year deal",
         "Council approves new cycle lanes downtown", "Chip maker reports record quarterly profit"]


def _seed():
    for h in PALEO + VENTS + UNITED + GAMING + NOISE:
        story(h)


def _ids():
    db = SessionLocal()
    try:
        return {a.headline: a.id for a in db.query(Article).all()}
    finally:
        db.close()


def test_scenario_paleontology_manutd_game_read_unfollow(blank):
    _seed()
    # 2-3: follow Paleontology; relevant stories first, nothing unrelated in the feed
    follow(blank, "Paleontology", "Science", aliases=["fossil", "dinosaur", "prehistoric"])
    got = recs(blank, limit=30)
    top = headlines(got)
    assert set(top[:2]) == set(PALEO), top
    assert not set(top) & set(GAMING + NOISE + UNITED), top
    # 4-6: Manchester United joins
    follow(blank, "Manchester United", "Sports")
    top = headlines(recs(blank, limit=30))
    assert UNITED[0] in top and set(PALEO) <= set(top)
    assert not set(top) & set(GAMING)
    # 7-8: read ONE unrelated gaming story
    assert blank.get(f"/api/news/{_ids()[GAMING[0]]}").status_code == 200
    got = recs(blank, limit=30)
    top = headlines(got)
    followed = set(PALEO + UNITED)
    assert set(top[:3]) <= followed, f"followed topics must lead: {top}"
    assert sum(h in GAMING for h in top) <= 1, f"one read must not flood the feed: {top}"
    # 9: every explanation is backed by the scoring components
    for item in got:
        if item["headline"] in followed:
            assert item["recommendation_breakdown"], item
            assert item["recommendation_reason_details"], item
            assert item["matched_topics"], item
    # 10: unfollow Paleontology -> its articles drop out of the personalised set
    topics = {t["name"]: t["id"] for t in blank.get("/api/topics").json()}
    assert blank.delete(f"/api/topics/{topics['Paleontology']}").status_code == 200
    got = recs(blank, limit=30)
    for item in got:
        assert "Paleontology" not in item["matched_topics"]
    top = headlines(got)
    assert top[0] in UNITED


def test_hydrothermal_vents_topic_isolated_from_paleontology(blank):
    _seed()
    follow(blank, "Hydrothermal vents", "Science", aliases=["hydrothermal vent", "black smoker"])
    top = headlines(recs(blank, limit=30))
    assert top == VENTS, top
