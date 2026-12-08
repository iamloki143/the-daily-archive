H = {"X-Client-Id": "testclient12345"}


def post(client, msg, **kw):
    return client.post("/api/chat", json={"message": msg, **kw}, headers=H)


def test_chat_answer_has_real_sources_and_persists(client, fake_ollama):
    r = post(client, "Why is Manchester United struggling?", article_id=1)
    assert r.status_code == 200
    d = r.json()
    ids = {s["id"] for s in d["message"]["sources"]}
    assert ids and all(s["url"].startswith("https://publisher.example.com/") for s in d["message"]["sources"])
    assert "Sources" not in d["message"]["content"].split("\n")[-1]
    assert any(s["cited"] for s in d["message"]["sources"])
    restored = client.get("/api/chat/article/1/latest", headers=H).json()
    assert [m["role"] for m in restored["messages"]] == ["user", "assistant"]


def test_followup_remembers_conversation(client, fake_ollama):
    d = post(client, "Why is Manchester United struggling?", article_id=1).json()
    post(client, "and why is that?", article_id=1, conversation_id=d["conversation_id"])
    prompt = fake_ollama["prompts"][-1]
    assert "READER: Why is Manchester United struggling?" in prompt
    assert "EARLIER ANSWER (unverified, not a source)" in prompt


def test_hallucinated_numbers_names_quotes_removed(client, fake_ollama):
    fake_ollama["replies"].append("**From the sources:** Manchester United faced Coventry City [1]. They lost 7-0 to Arsenal in 1999 [1]. "
                                  "Gary Neville said \"this is the worst team I have ever seen\" [2].")
    d = post(client, "Why is Manchester United struggling?").json()
    text = d["message"]["content"]
    assert "Coventry" in text and "7-0" not in text and "Neville" not in text and "1999" not in text
    assert d["message"]["meta"]["grounding_removed"] == 2


def test_citations_to_unretrieved_sources_stripped(client, fake_ollama):
    fake_ollama["replies"].append("**From the sources:** Fans blocked the bus [9]. Coventry were the opponent [1].")
    d = post(client, "Why is Manchester United struggling?").json()
    assert "[9]" not in d["message"]["content"]


def test_no_evidence_does_not_call_model(client, fake_ollama):
    d = post(client, "Explain the Glazer takeover history of Barcelona's youth academy").json()
    assert "won't guess" in d["message"]["content"]
    assert fake_ollama["prompts"] == []
    assert d["message"]["meta"]["evidence_status"] == "none"


def test_model_failure_then_retry_reuses_user_message(client, fake_ollama):
    fake_ollama["replies"].append(RuntimeError("x"))
    from app.ollama_service import OllamaError
    fake_ollama["replies"][0] = OllamaError("Could not reach Ollama.")
    r = post(client, "Why is Manchester United struggling?")
    assert r.status_code == 503 and r.json()["detail"]["conversation_id"]
    cid = r.json()["detail"]["conversation_id"]
    ok = client.post("/api/chat", json={"message": "", "conversation_id": cid, "retry": True}, headers=H)
    assert ok.status_code == 200
    msgs = client.get(f"/api/chat/conversations/{cid}", headers=H).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]   # not duplicated


def test_validation_and_privacy(client, fake_ollama):
    assert post(client, "").status_code == 422
    assert post(client, "x" * 4001).status_code == 422
    assert post(client, "hi", article_id=9999).status_code == 404
    cid = post(client, "Why is Manchester United struggling?").json()["conversation_id"]
    assert client.get(f"/api/chat/conversations/{cid}", headers={"X-Client-Id": "another-client-99"}).status_code == 404
    assert client.delete(f"/api/chat/conversations/{cid}", headers=H).status_code == 200
    assert client.get(f"/api/chat/conversations/{cid}", headers=H).status_code == 404
    assert client.get("/api/news").json()  # clearing chat never touches articles


def test_conversation_persists_across_restart(app_module, client, fake_ollama):
    from fastapi.testclient import TestClient
    cid = post(client, "Why is Manchester United struggling?", article_id=1).json()["conversation_id"]
    with TestClient(app_module.app) as fresh:   # new lifespan = backend restart (same SQLite file)
        got = fresh.get("/api/chat/article/1/latest", headers=H).json()
        assert got["conversation"]["id"] == cid and len(got["messages"]) == 2
