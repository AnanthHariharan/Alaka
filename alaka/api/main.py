from fastapi import FastAPI

from alaka.api import accounts, links

app = FastAPI(title="Alaka", docs_url="/docs")
app.include_router(links.router)
app.include_router(accounts.router)


@app.get("/api/health")
def health():
    return {"ok": True}
