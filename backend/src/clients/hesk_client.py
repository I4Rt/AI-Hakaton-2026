import json
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from pydantic import JsonValue

from .client_protocol import ClientProtocol


MAX_HESK_BODY_BYTES = 2 * 1024 * 1024


def encode_hesk_payload(payload: dict[str, JsonValue]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


class HeskClient(ClientProtocol):
    def __init__(self, url: str, token: str, timeout_seconds: float) -> None:
        self._url = urlsplit(url)
        self._token = token
        self._timeout_seconds = timeout_seconds

    def on_startup_initialization(self) -> None:
        url = self._url
        local_http = url.scheme == 'http' and url.hostname in ('localhost', '127.0.0.1', '::1')
        if not (url.scheme == 'https' or local_http) or not url.hostname or url.username or url.password:
            raise ValueError('HESK_BRIDGE_URL must use HTTPS or loopback HTTP')
        if not url.path or url.query or url.fragment:
            raise ValueError('HESK_BRIDGE_URL must contain only the server and bridge path')
        if len(self._token) < 32 or not self._token.isascii() or not self._token.isalnum():
            raise ValueError('HESK_BRIDGE_TOKEN must contain at least 32 ASCII letters or digits')

    def create_ticket(self, payload: dict[str, JsonValue]) -> tuple[int, str]:
        connection_type = HTTPSConnection if self._url.scheme == 'https' else HTTPConnection
        connection = connection_type(self._url.hostname, self._url.port, timeout=self._timeout_seconds)
        try:
            connection.request(
                'POST', self._url.path, body=encode_hesk_payload(payload),
                headers={'Authorization': f'Bearer {self._token}', 'Content-Type': 'application/json'},
            )
            response = connection.getresponse()
            if response.status not in (200, 201):
                raise self.BadClientResponceException(f'HESK bridge returned HTTP {response.status}')
            reply = json.loads(response.read(4096))
        except (OSError, HTTPException) as exc:
            raise self.ClientUnreachableException('HESK bridge connection failed') from exc
        except (ValueError, UnicodeError) as exc:
            raise self.BadClientResponceException('HESK bridge returned invalid JSON') from exc
        finally:
            connection.close()
        if not isinstance(reply, dict):
            raise self.BadClientResponceException('HESK bridge returned invalid ticket data')
        hesk_id, trackid = reply.get('hesk_id'), reply.get('trackid')
        if (
            type(hesk_id) is not int or not 1 <= hesk_id <= 16_777_215
            or not isinstance(trackid, str) or not 1 <= len(trackid) <= 13
        ):
            raise self.BadClientResponceException('HESK bridge returned invalid ticket identifiers')
        return hesk_id, trackid
