# The Daily Archive — Personalized Topics Update (v0.4.0)

This update adds personal topic following alongside the existing broad newspaper categories. Follow clubs, leagues, companies, AI labs, entertainment topics, people, or any custom phrase. A topic gets its own filtered story view and a topic-specific RSS search feed.

## What's new

- Follow individual topics such as Manchester United, Real Madrid, Champions League, La Liga, OpenAI, Anthropic, and Hollywood.
- Add any custom topic from the home page, choose its type, and unfollow it whenever you want.
- Click a followed topic in the sidebar or topic list to open its matching stories.
- Every followed topic creates a Google News RSS search feed. Manual **SYNC NEWS** and the regular 20-minute collector check these feeds.
- Google News is an aggregator. The app uses the publisher name from each RSS item when provided; always open the publisher report for the authoritative article.
- Adds Entertainment classification and improves football/technology classification. Existing live stories are reclassified from their headline and excerpt at backend startup.
- Existing article IDs, bookmarks, category preferences, and the current SQLite database are preserved.

## Update an existing installation on Ubuntu

1. Stop both running servers with `Ctrl+C`.
2. Optional but recommended: back up `backend/newspaper.db`.
3. Extract this ZIP into `~/Downloads` and allow the files in `personal-newspaper/` to overwrite the matching source files in your existing project. **This ZIP intentionally omits the database and virtual environments**, so your current news, bookmarks, and preferences are not replaced.
4. Start the backend:

```bash
cd ~/Downloads/personal-newspaper/backend
source .venv/bin/activate
uv pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

If you do not already have `backend/.venv`, create it first with `uv venv --python 3.13 .venv`, then activate it and install the requirements.

5. In a second terminal, update and start the frontend:

```bash
cd ~/Downloads/personal-newspaper/frontend
npm install
npm run dev
```

6. Open `http://localhost:5173`. On **Your Paper**, add the topics you want. Then press **SYNC NEWS** to fetch their first batch of stories. New topics are also checked automatically on the 20-minute schedule.

## Classification and source limitations

Classification uses transparent keyword rules over each headline, subheading, and available excerpt. It is not an AI fact-checker; ambiguous stories retain their configured feed category. Topic matching is based on the available headline and publisher excerpt, so a story may not match if the publisher omits the topic from its feed text. RSS feeds can be blocked, delayed, or incomplete. AI explanations remain limited to publisher material the app can retrieve and should not be treated as the publisher's original article.

The source excerpt's trailing “Continue reading…” text is now an actual link to that story's publisher report.
