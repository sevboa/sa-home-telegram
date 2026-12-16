from __future__ import annotations

from types import SimpleNamespace

import pytest
from botfix import load_shared
from drivers_w2b import import_optional, node_command_port
from drivers_w3c import drive_swarm
from sa_home_node.proto.describe import ActionSpec, ServiceDescription
from sa_home_node.proto.wire import Address, ProtoError, ServiceUnavailableError
from sa_home_node.wake.peers import NodeReport

from sa_home_telegram import swarmview
from sa_home_telegram.db import AppState, open_bot_db
from sa_home_telegram.subs import Subscription

DATA = load_shared("swarm/swarm.json")
NODELINKS = import_optional("nodelinks")
NS = SimpleNamespace(
    ActionSpec=ActionSpec,
    ServiceDescription=ServiceDescription,
    ProtoError=ProtoError,
    ServiceUnavailableError=ServiceUnavailableError,
    Address=Address,
    Subscription=Subscription,
)


async def open_state(path):
    db = await open_bot_db(path, ())
    return AppState(db), db.close


KIT = SimpleNamespace(
    mod=swarmview,
    ns=NS,
    NodeReport=NodeReport,
    open_state=open_state,
    state_set=lambda state, key, value: state.set(key, value),
    state_get=lambda state, key: state.get(key),
    patches=[] if NODELINKS is None else [(NODELINKS, "node_command", node_command_port)],
)


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
async def test_swarm_view_matches_prototype(case, tmp_path):
    assert await drive_swarm(case, KIT, tmp_path) == case["expected"]


def test_node_line_multi_cpu_sockets():
    report = NodeReport(
        node_id="worker",
        kind="compute",
        alive=True,
        left=False,
        state={"version": "1.7.12", "services": [{"status": "running"}]},
        monitor={
            "health": [
                {"component_id": "cpu:0", "kind": "cpu", "label": "CPU 0", "status": "ok", "temperature_c": 29.0},
                {"component_id": "cpu:1", "kind": "cpu", "label": "CPU 1", "status": "ok", "temperature_c": 45.0},
                {"component_id": "gpu:0", "kind": "gpu", "label": "GPU0", "status": "ok", "temperature_c": 22.0},
            ],
            "requirements": [],
        },
    )
    line = swarmview.node_line(report)
    assert "CPU 29/45°C" in line
    assert "GPU 22°C" in line
