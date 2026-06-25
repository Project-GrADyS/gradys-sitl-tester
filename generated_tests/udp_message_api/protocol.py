"""Two-node communication test for the QUIC/HTTP3 message-API transport.

Each node periodically BROADCASTs an identified heartbeat. With a 2-node fleet a
broadcast reaches exactly the other node, so receiving any peer heartbeat proves the
inter-node message API carried traffic between the two runners. When the fleet is
launched with `communication_protocol = "http3"` (and no certfile), that path is
QUIC/HTTP3 with an ephemeral self-signed certificate.

Validation: each node must receive at least one heartbeat from the other node.
Markers are emitted with print(..., flush=True) so they land in the per-drone log
regardless of logging configuration.
"""

from __future__ import annotations

import json

from gradys_embedded.encapsulator.interface import IProtocol
from gradys_embedded.protocol.messages.communication import BroadcastMessageCommand
from gradys_embedded.protocol.messages.telemetry import Telemetry

HEARTBEAT_INTERVAL = 2.0  # seconds


class UdpCommsProtocol(IProtocol):
    def initialize(self) -> None:
        self._id = self.provider.get_id()
        self._peers_heard: set[int] = set()
        self._sent = 0
        print(
            f"[TEST] node={self._id} EXPECT receive >=1 heartbeat from the peer node "
            f"over the UDP message API",
            flush=True,
        )
        self.provider.schedule_timer(
            "heartbeat", self.provider.current_time() + HEARTBEAT_INTERVAL
        )

    def handle_timer(self, timer: str) -> None:
        if timer == "heartbeat":
            self.provider.send_communication_command(
                BroadcastMessageCommand(json.dumps({"sender": self._id}))
            )
            self._sent += 1
            print(
                f"[TEST] node={self._id} EVENT sent heartbeat #{self._sent}", flush=True
            )
            self.provider.schedule_timer(
                "heartbeat", self.provider.current_time() + HEARTBEAT_INTERVAL
            )

    def handle_packet(self, message: str) -> None:
        try:
            sender = json.loads(message)["sender"]
        except (ValueError, KeyError):
            print(
                f"[TEST] node={self._id} EVENT received malformed packet: {message!r}",
                flush=True,
            )
            return
        print(
            f"[TEST] node={self._id} EVENT received heartbeat from {sender}", flush=True
        )
        if sender not in self._peers_heard:
            self._peers_heard.add(sender)
            print(
                f"[TEST] node={self._id} RESULT PASS confirmed UDP communication "
                f"from node {sender}",
                flush=True,
            )

    def handle_telemetry(self, telemetry: Telemetry) -> None:
        pass

    def finish(self) -> None:
        if self._peers_heard:
            print(
                f"[TEST] node={self._id} RESULT PASS heard from peers "
                f"{sorted(self._peers_heard)} (sent {self._sent})",
                flush=True,
            )
        else:
            print(
                f"[TEST] node={self._id} RESULT FAIL heard from no peers "
                f"(sent {self._sent})",
                flush=True,
            )
