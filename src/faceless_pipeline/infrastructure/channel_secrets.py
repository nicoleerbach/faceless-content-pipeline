from __future__ import annotations

import os
from dataclasses import dataclass

from faceless_pipeline.channels.domain.model import ChannelSecrets

UNPREFIXED = {
    "client_id": "YOUTUBE_CLIENT_ID",
    "client_secret": "YOUTUBE_CLIENT_SECRET",
    "refresh_token": "YOUTUBE_REFRESH_TOKEN",
}


@dataclass(frozen=True, slots=True)
class ResolvedYoutubeSecrets:
    client_id_env: str
    client_secret_env: str
    refresh_token_env: str

    def present(self) -> bool:
        return all(
            os.getenv(name, "").strip()
            for name in (self.client_id_env, self.client_secret_env, self.refresh_token_env)
        )


def resolve_youtube_secrets(secrets: ChannelSecrets) -> ResolvedYoutubeSecrets:
    prefixed = secrets.env_names()
    if _all_present(prefixed):
        return ResolvedYoutubeSecrets(
            client_id_env=prefixed["client_id"],
            client_secret_env=prefixed["client_secret"],
            refresh_token_env=prefixed["refresh_token"],
        )
    if secrets.fallback_unprefixed and _all_present(UNPREFIXED):
        return ResolvedYoutubeSecrets(
            client_id_env=UNPREFIXED["client_id"],
            client_secret_env=UNPREFIXED["client_secret"],
            refresh_token_env=UNPREFIXED["refresh_token"],
        )
    return ResolvedYoutubeSecrets(
        client_id_env=prefixed["client_id"],
        client_secret_env=prefixed["client_secret"],
        refresh_token_env=prefixed["refresh_token"],
    )


def _all_present(names: dict[str, str]) -> bool:
    return all(os.getenv(name, "").strip() for name in names.values())
