"""Thin wrapper around the Gmail API: search message ids and fetch messages in batches."""

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import httplib2
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.ingest.message import FetchedEmail

log = logging.getLogger(__name__)

BATCH_SIZE = 50  # Gmail's recommended maximum per batch request
PAGE_SIZE = 500  # Gmail's maximum for messages.list
NUM_RETRIES = 3  # client library retries 429/5xx with exponential backoff
_RETRYABLE = {429, 500, 502, 503, 504}


class GmailClient(Protocol):
    def list_message_ids(self, query: str) -> list[str]: ...

    def fetch(self, ids: list[str]) -> list[FetchedEmail]: ...


class GmailApiClient:
    def __init__(self, credentials: Credentials) -> None:
        self._service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self._messages = self._service.users().messages()

    def account_email(self) -> str:
        profile: dict[str, str] = (
            self._service.users().getProfile(userId="me").execute(num_retries=NUM_RETRIES)
        )
        return profile["emailAddress"]

    def list_message_ids(self, query: str) -> list[str]:
        ids: list[str] = []
        page_token: str | None = None
        while True:
            resp = self._messages.list(
                userId="me", q=query, maxResults=PAGE_SIZE, pageToken=page_token
            ).execute(num_retries=NUM_RETRIES)
            ids += [m["id"] for m in resp.get("messages", [])]
            page_token = resp.get("nextPageToken")
            if not page_token:
                return ids

    def fetch(self, ids: list[str]) -> list[FetchedEmail]:
        """Fetch messages (raw MIME incl. attachments). Messages deleted meanwhile are skipped."""
        results: dict[str, dict[str, Any]] = {}
        retry: list[str] = []

        def on_response(request_id: str, response: dict[str, Any], exc: HttpError | None) -> None:
            if exc is None:
                results[request_id] = response
            elif exc.status_code in _RETRYABLE:
                retry.append(request_id)
            elif exc.status_code == 404:
                log.info("Gmail message %s no longer exists; skipped", request_id)
            else:
                raise exc

        for start in range(0, len(ids), BATCH_SIZE):
            self._execute_batch(ids[start : start + BATCH_SIZE], results, on_response)

        # Batches don't retry sub-requests; retry rate-limited ones one by one with backoff.
        for msg_id in dict.fromkeys(retry):
            if msg_id not in results:
                results[msg_id] = self._get(msg_id).execute(num_retries=NUM_RETRIES)

        return [FetchedEmail.from_gmail(results[i]) for i in ids if i in results]

    def _execute_batch(
        self,
        ids: list[str],
        results: dict[str, dict[str, Any]],
        on_response: Callable[[str, dict[str, Any], HttpError | None], None],
    ) -> None:
        """Run one batch; on a network error (e.g. a DNS blip) retry the ids that have no result yet."""
        for attempt in range(NUM_RETRIES + 1):
            batch = self._service.new_batch_http_request(callback=on_response)
            for msg_id in ids:
                if msg_id not in results:
                    batch.add(self._get(msg_id), request_id=msg_id)
            try:
                batch.execute()
                return
            except httplib2.HttpLib2Error, OSError:
                if attempt == NUM_RETRIES:
                    raise
                log.warning("Gmail batch failed with a network error; retrying (%d)", attempt + 1)
                time.sleep(2**attempt)

    def _get(self, msg_id: str) -> Any:
        return self._messages.get(userId="me", id=msg_id, format="raw")
