from fastapi import FastAPI

from server.demo import router as demo_router


def create_app() -> FastAPI:
    app = FastAPI(title="AccessProof")
    app.include_router(demo_router)
    return app


app = create_app()
