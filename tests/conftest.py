"""Pytest configuration and fixtures."""
import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient

from src.gateway.server import app, lifespan


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def client():
    """Create async HTTP client for testing.

    The lifespan is entered explicitly: calling the app in-process skips
    startup, and without it the gateway singleton is never built.
    """
    async with lifespan(app):
        async with AsyncClient(app=app, base_url="http://test") as ac:
            yield ac
