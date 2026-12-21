from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator

from app.shared.settings import Settings


class SearchSettings(Settings):
    worker_poll_seconds: float = 0.1
    worker_max_backoff_seconds: float = 1.0
    opensearch_url: str = "http://opensearch:9200"
    opensearch_username: str | None = None
    opensearch_password: SecretStr | None = None
    opensearch_verify_certs: bool = True
    search_probe_port: int = Field(default=8006, ge=1, le=65535)

    @model_validator(mode="after")
    def search_transport(self):
        url = urlsplit(self.opensearch_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("OpenSearch requires an HTTP(S) URL without embedded credentials")
        if bool(self.opensearch_username) != bool(self.opensearch_password):
            raise ValueError("Both OpenSearch credential settings are required")
        if self.app_env == "production" and (
            (url.scheme == "http" and not self.opensearch_username)
            or not self.opensearch_verify_certs
        ):
            raise ValueError("Non-local OpenSearch requires authentication or verified TLS")
        return self
