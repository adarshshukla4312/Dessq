"""Zero-dependency Cloudflare R2 S3 client (pure-Python AWS SigV4) and async voice mirror."""

from __future__ import annotations

import hashlib
import hmac
import queue
import threading
import time
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree as ET

import httpx

from dessq.config import Settings
from dessq.observability.logging import get_logger

logger = get_logger("dessq.voice.r2")

_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_KNOWN_KEYS_MAX = 4096

_MIME_TO_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/flac": "flac",
    "audio/aac": "aac",
}


def build_voice_r2_key(sha256_hex: str, mime_type: str, *, prefix: str = "voice") -> str:
    """Content-addressed object key so duplicate audio uploads deduplicate automatically."""
    clean_mime = mime_type.split(";", 1)[0].strip().lower()
    ext = _MIME_TO_EXT.get(clean_mime, "bin")
    h = sha256_hex.strip().lower()
    clean_prefix = prefix.strip("/")
    return f"{clean_prefix}/{h[:2]}/{h}.{ext}" if clean_prefix else f"{h[:2]}/{h}.{ext}"


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_access_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _canonical_uri(path: str) -> str:
    raw = path if path.startswith("/") else f"/{path}"
    return "/".join(quote(seg, safe="-_.~") for seg in raw.split("/")) or "/"


def _canonical_query_string(params: dict[str, str] | None) -> str:
    if not params:
        return ""
    encoded = sorted((quote(str(k), safe="-_.~"), quote(str(v), safe="-_.~")) for k, v in params.items())
    return "&".join(f"{k}={v}" for k, v in encoded)


def sign_s3_v4_headers(
    *,
    method: str,
    endpoint_url: str,
    path: str,
    query_params: dict[str, str] | None = None,
    payload: bytes = b"",
    access_key_id: str,
    secret_access_key: str,
    region: str = "auto",
    service: str = "s3",
    extra_headers: dict[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """Generate AWS Signature Version 4 headers using Python stdlib only."""
    parsed = urlsplit(endpoint_url)
    host = parsed.netloc
    dt = (now or datetime.now(UTC)).astimezone(UTC)
    amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = dt.strftime("%Y%m%d")
    content_hash = hashlib.sha256(payload).hexdigest() if payload else _EMPTY_SHA256

    canonical_map: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": content_hash,
        "x-amz-date": amz_date,
    }
    outgoing: dict[str, str] = {}
    for k, v in (extra_headers or {}).items():
        if v is None:
            continue
        clean_k = k.strip().lower()
        clean_v = " ".join(str(v).strip().split())
        canonical_map[clean_k] = clean_v
        outgoing[k] = clean_v

    sorted_keys = sorted(canonical_map)
    canonical_headers = "".join(f"{k}:{canonical_map[k]}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)
    canonical_req = "\n".join(
        [
            method.upper(),
            _canonical_uri(path),
            _canonical_query_string(query_params),
            canonical_headers,
            signed_headers,
            content_hash,
        ]
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_req.encode("utf-8")).hexdigest(),
        ]
    )
    signature = hmac.new(
        _signing_key(secret_access_key, date_stamp, region, service),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return {
        **outgoing,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": content_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key_id}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }


class CloudflareR2Client:
    """Thread-safe keep-alive S3 client targeting Cloudflare R2."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        timeout_s: float = 10.0,
    ) -> None:
        self._endpoint = endpoint_url.rstrip("/")
        self._bucket = bucket.strip()
        self._access_key_id = access_key_id.strip()
        self._secret_access_key = secret_access_key.strip()
        self._region = region.strip() or "auto"
        self._timeout_s = float(timeout_s)
        self._tls = threading.local()

    @property
    def bucket(self) -> str:
        return self._bucket

    def _client(self) -> httpx.Client:
        cli = getattr(self._tls, "client", None)
        if cli is None:
            cli = httpx.Client(timeout=self._timeout_s)
            self._tls.client = cli
        return cli

    def _request(
        self,
        method: str,
        key: str = "",
        *,
        query_params: dict[str, str] | None = None,
        payload: bytes = b"",
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        rel_path = f"/{self._bucket}/{key.lstrip('/')}" if key else f"/{self._bucket}"
        headers = sign_s3_v4_headers(
            method=method,
            endpoint_url=self._endpoint,
            path=rel_path,
            query_params=query_params,
            payload=payload,
            access_key_id=self._access_key_id,
            secret_access_key=self._secret_access_key,
            region=self._region,
            extra_headers=extra_headers,
        )
        url = f"{self._endpoint}{_canonical_uri(rel_path)}"
        if query_params:
            url = f"{url}?{_canonical_query_string(query_params)}"

        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                resp = self._client().request(
                    method.upper(),
                    url,
                    headers=headers,
                    content=payload if payload else None,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(0.25)
                    continue
                raise RuntimeError(f"R2 {method} failed: {type(exc).__name__}") from exc

            if resp.status_code in _RETRYABLE_STATUSES and attempt == 0:
                time.sleep(0.25)
                continue
            return resp
        raise RuntimeError(f"R2 {method} failed: {last_exc}")

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        cache_control: str = "private, max-age=31536000, immutable",
        if_none_match_star: bool = True,
    ) -> bool:
        """Upload bytes; returns True if newly written, False if already present (HTTP 412)."""
        extra = {
            "Content-Type": content_type,
            "Cache-Control": cache_control,
        }
        if if_none_match_star:
            extra["If-None-Match"] = "*"
        resp = self._request("PUT", key, payload=data, extra_headers=extra)
        if resp.status_code == 412 and if_none_match_star:
            return False
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"R2 PUT {key} HTTP {resp.status_code}")
        return True

    def get_bytes(self, key: str) -> bytes:
        resp = self._request("GET", key)
        if resp.status_code != 200:
            raise RuntimeError(f"R2 GET {key} HTTP {resp.status_code}")
        return resp.content

    def delete_object(self, key: str) -> None:
        resp = self._request("DELETE", key)
        if resp.status_code not in (200, 204, 404):
            raise RuntimeError(f"R2 DELETE {key} HTTP {resp.status_code}")

    def list_objects(self, *, prefix: str = "") -> list[dict[str, Any]]:
        """Paginated S3 ListObjectsV2 returning key, size, etag, and last_modified."""
        items: list[dict[str, Any]] = []
        continuation: str | None = None
        ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
        while True:
            qp: dict[str, str] = {"list-type": "2", "max-keys": "1000"}
            if prefix:
                qp["prefix"] = prefix
            if continuation:
                qp["continuation-token"] = continuation
            resp = self._request("GET", "", query_params=qp)
            if resp.status_code != 200:
                raise RuntimeError(f"R2 LIST HTTP {resp.status_code}")
            root = ET.fromstring(resp.content)
            for node in root.findall(f"{ns}Contents"):
                k = node.findtext(f"{ns}Key") or ""
                sz = int(node.findtext(f"{ns}Size") or "0")
                etag = (node.findtext(f"{ns}ETag") or "").strip('"')
                lm = node.findtext(f"{ns}LastModified") or ""
                if k:
                    items.append({"key": k, "size": sz, "etag": etag, "last_modified": lm})
            is_trunc = (root.findtext(f"{ns}IsTruncated") or "").lower() == "true"
            continuation = root.findtext(f"{ns}NextContinuationToken")
            if not is_trunc or not continuation:
                break
        return items

    def put_abort_multipart_only_lifecycle(self, *, abort_days: int = 1) -> None:
        """Clear blind object-expiration rules, keeping only incomplete-multipart cleanup."""
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<LifecycleConfiguration>"
            "<Rule>"
            "<ID>abort-incomplete-multipart</ID>"
            "<Status>Enabled</Status>"
            "<Filter><Prefix></Prefix></Filter>"
            f"<AbortIncompleteMultipartUpload><DaysAfterInitiation>{int(abort_days)}</DaysAfterInitiation></AbortIncompleteMultipartUpload>"
            "</Rule>"
            "</LifecycleConfiguration>"
        ).encode("utf-8")
        resp = self._request(
            "PUT",
            "",
            query_params={"lifecycle": ""},
            payload=xml,
            extra_headers={"Content-Type": "application/xml"},
        )
        if resp.status_code not in (200, 204):
            raise RuntimeError(f"R2 PUT lifecycle HTTP {resp.status_code}")


class VoiceR2Mirror:
    """Non-blocking background uploader mirroring voice recordings into Cloudflare R2."""

    def __init__(
        self,
        client: CloudflareR2Client | None,
        *,
        prefix: str = "voice",
        max_queue_items: int = 128,
        max_pending_bytes: int = 32 * 1024 * 1024,
    ) -> None:
        self._client = client
        self._prefix = prefix
        self._max_pending_bytes = max_pending_bytes
        self._pending_bytes = 0
        self._bytes_lock = threading.Lock()
        self._known_keys: OrderedDict[str, None] = OrderedDict()
        self._keys_lock = threading.Lock()
        self._queue: queue.Queue[tuple[str, bytes, str] | None] = queue.Queue(maxsize=max_queue_items)
        self._stop = threading.Event()
        self._uploaded = 0
        self._deduped = 0
        self._dropped = 0
        self._errors = 0
        self._last_error: str | None = None
        self._worker: threading.Thread | None = None
        if self._client is not None:
            self._worker = threading.Thread(
                target=self._run, name="dessq-r2-writer", daemon=True
            )
            self._worker.start()

    @classmethod
    def from_settings(cls, settings: Settings) -> VoiceR2Mirror:
        if not settings.cf_r2_enabled:
            return cls(None, prefix=settings.cf_voice_prefix)
        client = CloudflareR2Client(
            endpoint_url=settings.resolved_r2_endpoint,
            bucket=settings.cloudflare_r2_bucket,
            access_key_id=settings.cloudflare_r2_access_key_id.get_secret_value(),
            secret_access_key=settings.cloudflare_r2_secret_access_key.get_secret_value(),
            region=settings.cloudflare_r2_region,
            timeout_s=settings.cf_r2_timeout_s,
        )
        logger.info("cloudflare_r2_mirror_enabled", bucket=settings.cloudflare_r2_bucket)
        return cls(client, prefix=settings.cf_voice_prefix)

    @property
    def enabled(self) -> bool:
        return self._client is not None

    @property
    def client(self) -> CloudflareR2Client | None:
        return self._client

    def _mark_known(self, key: str) -> None:
        with self._keys_lock:
            self._known_keys[key] = None
            self._known_keys.move_to_end(key)
            while len(self._known_keys) > _KNOWN_KEYS_MAX:
                self._known_keys.popitem(last=False)

    def _is_known(self, key: str) -> bool:
        with self._keys_lock:
            if key in self._known_keys:
                self._known_keys.move_to_end(key)
                return True
            return False

    def enqueue_audio(self, *, sha256: str, audio_bytes: bytes, mime_type: str) -> str | None:
        """Queue audio bytes for background R2 upload; returns the target R2 key if enabled."""
        if not self.enabled:
            return None
        key = build_voice_r2_key(sha256, mime_type, prefix=self._prefix)
        if self._is_known(key):
            self._deduped += 1
            return key
        size = len(audio_bytes)
        with self._bytes_lock:
            if self._pending_bytes + size > self._max_pending_bytes:
                self._dropped += 1
                logger.warning("cloudflare_r2_queue_bytes_cap_dropped", key=key, size=size)
                return key
            self._pending_bytes += size
        try:
            self._queue.put_nowait((key, audio_bytes, mime_type))
        except queue.Full:
            with self._bytes_lock:
                self._pending_bytes = max(0, self._pending_bytes - size)
            self._dropped += 1
            logger.warning("cloudflare_r2_queue_full_dropped", key=key)
        return key

    def _run(self) -> None:
        assert self._client is not None
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                self._queue.task_done()
                break
            key, data, mime_type = item
            try:
                created = self._client.put_bytes(
                    key,
                    data,
                    content_type=mime_type,
                    if_none_match_star=True,
                )
                self._mark_known(key)
                if created:
                    self._uploaded += 1
                else:
                    self._deduped += 1
            except Exception as exc:  # noqa: BLE001
                self._errors += 1
                self._last_error = f"{type(exc).__name__}: {str(exc)[:140]}"
                logger.warning("cloudflare_r2_upload_failed", key=key, error=self._last_error)
            finally:
                with self._bytes_lock:
                    self._pending_bytes = max(0, self._pending_bytes - len(data))
                self._queue.task_done()

    def flush(self, timeout_s: float = 5.0) -> None:
        if not self.enabled:
            return
        deadline = time.monotonic() + timeout_s
        while self._queue.unfinished_tasks > 0 and time.monotonic() < deadline:
            time.sleep(0.05)

    def close(self, timeout_s: float = 3.0) -> None:
        if not self.enabled or self._worker is None:
            return
        self.flush(timeout_s=timeout_s)
        self._stop.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._worker.join(timeout=timeout_s)

    def health(self) -> dict[str, Any]:
        if not self.enabled or self._client is None:
            return {"status": "disabled"}
        return {
            "status": "ok" if self._errors == 0 else "degraded",
            "bucket": self._client.bucket,
            "uploaded": self._uploaded,
            "deduped": self._deduped,
            "dropped": self._dropped,
            "errors": self._errors,
            "last_error": self._last_error,
        }
