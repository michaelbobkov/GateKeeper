"""Vercel entry point (pyproject: [tool.vercel] entrypoint = "api.main:app").

Settings are read from the environment at import time, so a misconfigured deployment fails to start.
"""

from api.app import create_app
from api.config import ApiSettings

app = create_app(ApiSettings())
