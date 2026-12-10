import unittest
from ipaddress import IPv4Address
from unittest.mock import patch

from src.clients.device_client import DeviceClient
from src.services.device_service import DeviceService
from src.services.service_protocol import ServiceProtocol


class DeviceServiceTest(unittest.TestCase):
    def setUp(self):
        self.service = DeviceService(DeviceClient())
        connection_patch = patch('src.clients.device_client.HTTPConnection')
        self.connection_factory = connection_patch.start()
        self.addCleanup(connection_patch.stop)
        self.connection = self.connection_factory.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200

    def test_requests_diagnostics_and_preserves_json_bytes(self):
        payload = b'{"hostname": "pc-1", "version": 1.00}\n'
        self.response.read.return_value = payload

        self.assertEqual(self.service.get_info(3232235777), payload)
        self.connection_factory.assert_called_once_with('192.168.1.1', port=50051, timeout=5)
        self.connection.request.assert_called_once_with(
            'GET', '/diagnostics?format=compact', headers={'Accept': 'application/json'},
        )
        self.connection.close.assert_called_once_with()

    def test_invalid_ipv4_ids_fail_before_connecting(self):
        for computer_id in (-1, 2**32):
            with self.subTest(computer_id=computer_id), self.assertRaises(ServiceProtocol.ValidationException):
                self.service.get_info(computer_id)
        self.connection_factory.assert_not_called()

    def test_addresses_outside_private_networks_fail_before_connecting(self):
        for address in ('8.8.8.8', '127.0.0.1', '169.254.169.254', '172.32.0.1', '224.0.0.1'):
            with self.subTest(address=address), self.assertRaises(ServiceProtocol.AccessDeniedException):
                self.service.get_info(int(IPv4Address(address)))
        self.connection_factory.assert_not_called()

    def test_redirect_is_a_device_error(self):
        self.response.status = 302

        with self.assertRaises(ServiceProtocol.StorageException):
            self.service.get_info(3232235777)
        self.connection.request.assert_called_once()
        self.response.read.assert_not_called()

    def test_invalid_json_and_timeouts_are_device_errors(self):
        self.response.read.return_value = b'not JSON'
        with self.assertRaises(ServiceProtocol.StorageException):
            self.service.get_info(3232235777)

        self.connection.request.side_effect = TimeoutError
        with self.assertRaises(ServiceProtocol.StorageException):
            self.service.get_info(3232235777)
