import json
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address

from .client_protocol import ClientProtocol


class DeviceClient(ClientProtocol):
    def on_startup_initialization(self) -> None:
        pass

    def get_diagnostics(self, address: IPv4Address) -> bytes:
        connection = HTTPConnection(str(address), port=50051, timeout=5)
        try:
            connection.request('GET', '/diagnostics?format=compact', headers={'Accept': 'application/json'})
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise self.BadClientResponceException(f'Device {address} returned HTTP {response.status}')
                body = response.read()
        except (OSError, HTTPException) as exc:
            raise self.ClientUnreachableException(f'Device {address} did not return diagnostics') from exc
        finally:
            connection.close()

        try:
            json.loads(body.decode('utf-8'))
        except (ValueError, RecursionError) as exc:
            raise self.BadClientResponceException(f'Device {address} returned invalid JSON') from exc

        return body
