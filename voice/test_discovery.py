"""Check what the helper gives LiveKit, without starting a server or a call."""

import ipaddress
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import host


async def livekit_settings(address):
    config = {}

    async def start(_binary, flag, path, **_kwargs):
        assert flag == "--config"
        config.update(json.loads(Path(path).read_text()))
        return Mock(returncode=None, wait=AsyncMock())

    writer = Mock(close=Mock(), wait_closed=AsyncMock())
    with (
        patch("asyncio.create_subprocess_exec", side_effect=start),
        patch("asyncio.open_connection", return_value=(None, writer)),
    ):
        async with host.server("livekit-server", address, "test", "unused"):
            return config


class DiscoveryTest(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_only_has_no_discovery_listener(self):
        settings = await livekit_settings(host.LOOPBACK)
        self.assertFalse(settings.get("turn", {}).get("enabled"))
        self.assertFalse(settings["rtc"].get("stun_servers"))
        self.assertTrue(settings["rtc"]["enable_loopback_candidate"])
        self.assertEqual(settings["rtc"]["ips"]["includes"], ["127.0.0.1/32"])

    async def test_private_media_binds_only_the_advertised_address(self):
        address = "192.0.2.17"
        settings = await livekit_settings(address)
        rtc = settings["rtc"]
        self.assertEqual(rtc["node_ip"], address)
        self.assertEqual(rtc["ips"]["includes"], [f"{address}/32"])
        self.assertFalse(rtc["enable_loopback_candidate"])

    async def test_discovery_is_private_and_cannot_relay_to_other_hosts(self):
        address = "192.0.2.17"
        settings = await livekit_settings(address)
        self.assertEqual(settings["bind_addresses"], [host.LOOPBACK])
        self.assertEqual(settings["rtc"]["tcp_port"], 0)
        turn = settings.get("turn", {})
        self.assertTrue(turn.get("enabled"), "No private LiveKit discovery endpoint")
        self.assertEqual(turn["bind_addresses"], [address])
        self.assertEqual(turn["udp_port"], host.PORT)
        self.assertEqual(turn["tls_port"], 0)
        self.assertEqual(
            settings["rtc"].get("stun_servers"), [f"{address}:{host.PORT}"]
        )
        self.assertEqual(turn["allow_restricted_peer_cidrs"], [address + "/32"])
        blocked = [ipaddress.ip_network(cidr) for cidr in turn["deny_peer_cidrs"]]
        self.assertFalse(any(ipaddress.ip_address(address) in net for net in blocked))
        for version, count in ((4, 2**32 - 1), (6, 2**128)):
            networks = [net for net in blocked if net.version == version]
            covered = ipaddress.collapse_addresses(networks)
            self.assertEqual(sum(net.num_addresses for net in covered), count)
