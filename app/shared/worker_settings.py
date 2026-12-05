"""Worker-only credentials. Request paths must never import this module."""

from typing import ClassVar

from pydantic import Field

from app.shared.settings import Settings


class WorkerSettings(Settings):
    # Distinct required usernames reject a shared app/worker URL in production
    # without exposing worker credentials to API Settings.
    database_role: ClassVar[str] = "talentflow_worker"
    database_url: str = Field(
        default="sqlite:///talentflow.db", validation_alias="WORKER_DATABASE_URL", repr=False
    )


settings = WorkerSettings()
