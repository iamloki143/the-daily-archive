"""News providers. Each provider turns an upstream response into a list of plain entry dicts:

    title, link, summary, published, updated, date_basis, image, is_video,
    source (publisher name), source_url (publisher site/domain), language, source_country, category

Entries from every provider go through the same pipeline (app.ingestion.ingest_entries).
Providers never write to the database themselves.
"""
