def explain(client, aid=1, **kw):
    return client.post(f"/api/news/{aid}/detail", json=kw or None)


def fake_page(monkeypatch, text=""):
    from app import explanation_service as es
    monkeypatch.setattr(es, "extract_publisher_page", lambda url: {"article_text": text, "image_url": ""})


def test_unsupported_details_removed(client, fake_ollama, monkeypatch):
    fake_page(monkeypatch)
    fake_ollama["replies"] += [
        "## What happened?\nManchester United's match against Coventry City was delayed [x].\n\n## Background\nThe club spent 85 million in 2012 under Sir Alex Ferguson.",
        "## What happened?\nManchester United's match against Coventry City was delayed after fans blocked the bus.\n\n## Background\nThe club spent 85 million in 2012.",
    ]
    d = explain(client).json()
    assert "85" not in d["summary"] and "2012" not in d["summary"] and "Ferguson" not in d["summary"]
    assert "## Background" not in d["summary"]          # emptied section removed
    assert d["sources"][0]["kind"] == "publisher" and d["sources"][0]["url"].startswith("https://publisher.example.com/")
    assert len(fake_ollama["prompts"]) == 2             # retried once, told what to omit
    assert "85" in fake_ollama["prompts"][1]


def test_cached_then_regenerate(client, fake_ollama, monkeypatch):
    fake_page(monkeypatch)
    first = explain(client).json()
    again = explain(client).json()
    assert len(fake_ollama["prompts"]) == 1 and again["cached"] is True
    explain(client, regenerate=True)
    assert len(fake_ollama["prompts"]) == 2


def test_headline_only_gives_useful_message(client, fake_ollama, monkeypatch, db):
    from app.models import Article
    fake_page(monkeypatch)
    a = db.get(Article, 1); a.content = "Open the publisher's original report for the full story."; db.commit()
    r = explain(client)
    assert r.status_code == 422 and "only a headline" in r.json()["detail"]
    assert fake_ollama["prompts"] == []


def test_legacy_explain_route(client, fake_ollama, monkeypatch):
    fake_page(monkeypatch)
    r = client.post("/api/news/1/explain")
    assert r.status_code == 200 and r.json()["explanation"]
