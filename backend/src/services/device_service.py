from ipaddress import AddressValueError, IPv4Address, IPv4Network

from src.clients.client_protocol import ClientProtocol
from src.clients.device_client import DeviceClient
from src.services.service_protocol import ServiceProtocol


LOCAL_DEVICE_NETWORKS = (
    IPv4Network('10.0.0.0/8'),
    IPv4Network('172.16.0.0/12'),
    IPv4Network('192.168.0.0/16'),
)


class DeviceService(ServiceProtocol):
    def __init__(self, client: DeviceClient):
        self._client = client

    def on_startup_initialization(self) -> None:
        pass

    def get_info(self, computer_id: int) -> bytes:
        try:
            address = IPv4Address(computer_id)
        except AddressValueError as exc:
            raise self.ValidationException('Computer ID must be an unsigned 32-bit IPv4 integer') from exc

        if not any(address in network for network in LOCAL_DEVICE_NETWORKS):
            raise self.AccessDeniedException(f'Device {address} is outside the allowed local networks')

        try:
            return self._client.get_diagnostics(address)
        except (ClientProtocol.ClientUnreachableException, ClientProtocol.BadClientResponceException) as exc:
            raise self.StorageException(str(exc)) from exc
