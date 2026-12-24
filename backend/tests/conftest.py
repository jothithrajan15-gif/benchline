import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from app.main import app
from app import main as main_module
from app.db import Base, get_db

@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_benchline.sqlite"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False, "timeout": 30}, poolclass=NullPool)
    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=test_engine)
    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override_get_db
    original_session_factory = main_module.SessionLocal
    main_module.SessionLocal = TestingSessionLocal
    with TestClient(app) as test_client:
        test_client._benchline_session_factory = TestingSessionLocal
        yield test_client
    app.dependency_overrides.clear()
    main_module.SessionLocal = original_session_factory
    test_engine.dispose()
