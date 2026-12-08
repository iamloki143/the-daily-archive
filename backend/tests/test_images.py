import struct

from app import image_service as im
from app.image_service import ImageCheck


def test_sniff_formats():
    png = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + struct.pack(">II", 800, 450)
    assert im.sniff_image(png) == ("png", 800, 450)
    jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xc0\x00\x11\x08\x01\xe0\x02\x80\x03"
    assert im.sniff_image(jpeg)[:3] == ("jpeg", 640, 480)
    assert im.sniff_image(b"<svg xmlns=...")[0] == ""


def test_generic_and_keys():
    assert im.is_generic_url("https://x.com/assets/logo.png")
    assert im.is_generic_url("https://x.com/img/default-image.jpg")
    assert not im.is_generic_url("https://img.example.com/muns/coventry-1200.jpg")
    assert im.image_key("https://ichef.bbci.co.uk/ace/standard/240/a/b.jpg") == im.image_key("https://ichef.bbci.co.uk/ace/standard/976/a/b.jpg?x=1")


def test_audit_blocks_shared_default_but_not_individual_images(client, db):
    from app.models import Article
    result = im.audit_duplicate_images(db)
    assert result["blocked_keys"] == 1                      # the BBC default shared by 4 unrelated stories
    served = {a.id: im.effective_image_url(a) for a in db.query(Article).all()}
    shared = [a.id for a in db.query(Article).filter(Article.image_url.like("%p0m1ww2j%"))]
    assert all(served[i] == "" for i in shared)             # never shown on any of them
    assert served[1] and served[2] and served[1] != served[2]  # specific images untouched
    generic = db.query(Article).filter(Article.image_url.like("%news-default%")).one()
    assert served[generic.id] == ""                          # generic URL pattern


def test_each_article_gets_its_own_validated_image(client, db, monkeypatch):
    from app.models import Article
    im.audit_duplicate_images(db)
    monkeypatch.setattr(im, "validate_image", lambda url: ImageCheck(True, "ok", final_url=url, width=1200, height=675))
    monkeypatch.setattr(im, "publisher_image_candidates", lambda url: [f"https://cdn.example.com/og/{url.rsplit('/', 1)[1]}.jpg"])
    monkeypatch.setattr(im, "find_commons_image", lambda h: {"image_url": ""})
    usage = im.usage_map(db)
    for a in db.query(Article).all():
        im.enrich_article_image(db, a, usage)
    urls = [im.effective_image_url(a) for a in db.query(Article).all()]
    assert all(urls) and len(set(urls)) == len(urls)        # every article: an image, and no two the same
    assert all("p0m1ww2j" not in u and "news-default" not in u for u in urls)


def test_broken_image_hidden_and_placeholder_not_random(client, db, monkeypatch):
    from app.models import Article
    monkeypatch.setattr(im, "validate_image", lambda url: ImageCheck(False, "http_404"))
    monkeypatch.setattr(im, "publisher_image_candidates", lambda url: [])
    monkeypatch.setattr(im, "find_commons_image", lambda h: {"image_url": ""})
    a = db.get(Article, 1)
    res = im.enrich_article_image(db, a, force=True)
    assert res["found"] is False
    db.refresh(a)
    assert a.image_status == "invalid" and im.effective_image_url(a) == ""
    api = client.get("/api/news/1?track=false").json()
    assert api["image_url"] == "" and api["image_status"] == "invalid"


def test_transient_network_error_does_not_condemn_image(client, db, monkeypatch):
    from app.models import Article
    monkeypatch.setattr(im, "validate_image", lambda url: ImageCheck(False, "unreachable", transient=True))
    monkeypatch.setattr(im, "publisher_image_candidates", lambda url: [])
    monkeypatch.setattr(im, "find_commons_image", lambda h: {"image_url": ""})
    a = db.get(Article, 1)
    im.enrich_article_image(db, a, force=True)
    db.refresh(a)
    assert a.image_status == "unchecked" and im.effective_image_url(a)


def test_unrelated_story_cannot_reuse_image(client, db, monkeypatch):
    from app.models import Article
    monkeypatch.setattr(im, "validate_image", lambda url: ImageCheck(True, "ok", final_url=url, width=1200, height=675))
    monkeypatch.setattr(im, "publisher_image_candidates", lambda url: [])
    monkeypatch.setattr(im, "find_commons_image", lambda h: {"image_url": ""})
    stealer = db.get(Article, 12)                      # Sensex story
    stealer.image_url = db.get(Article, 1).image_url   # tries to use the Man Utd photo
    db.commit()
    res = im.enrich_article_image(db, stealer, force=True)
    assert res["found"] is False


def test_api_endpoints(client, monkeypatch):
    monkeypatch.setattr(im, "validate_image", lambda url: ImageCheck(True, "ok", final_url=url, width=1200, height=675))
    assert client.get("/api/images/audit").json()["total_articles"] == 14
    assert client.post("/api/news/999/publisher-image").status_code == 404
