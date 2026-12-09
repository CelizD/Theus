import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load_ingest_package() -> dict[str, ModuleType]:
    alias = "ingest_opcua_test"
    app_dir = ROOT / "services" / "ingest-api" / "app"
    pkg = ModuleType(alias)
    pkg.__path__ = [str(app_dir)]
    sys.modules[alias] = pkg
    loaded: dict[str, ModuleType] = {}
    for mod_name in ["models", "opcua_worker"]:
        full_name = f"{alias}.{mod_name}"
        spec = importlib.util.spec_from_file_location(full_name, app_dir / f"{mod_name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = mod
        spec.loader.exec_module(mod)
        loaded[mod_name] = mod
    return loaded


mods = _load_ingest_package()


class _FakeOpcUaNode:
    def __init__(self, value):
        self._value = value

    async def read_value(self):
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


class _FakeOpcUaClient:
    def __init__(self, node_values: dict):
        self._node_values = node_values

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def get_node(self, node_id: str):
        return _FakeOpcUaNode(self._node_values[node_id])


def test_opcua_worker_polls_nodes_and_emits_telemetry_readings() -> None:
    emitted = []
    fake_values = {
        "ns=2;s=PMP101A.VIB_NDE_V": 7.9,
        "ns=2;s=PMP101A.TMP_BRG_DE": 87.4,
    }
    worker = mods["opcua_worker"].OpcUaIngestWorker(
        endpoint_url="opc.tcp://plc-mock:4840",
        nodes=mods["opcua_worker"].DEFAULT_OPCUA_NODES,
        on_readings=lambda batch: emitted.extend(batch),
        client_factory=lambda _url: _FakeOpcUaClient(fake_values),
    )

    readings = asyncio.run(worker.poll_once())
    assert len(readings) == 2
    assert len(emitted) == 2
    assert all(r.protocol == "OPC_UA" for r in readings)
    by_sensor = {r.sensor_id: r.value for r in readings}
    assert by_sensor["VIB-101A-NDE-V"] == 7.9
    assert by_sensor["TMP-101A-BRG-DE"] == 87.4


def test_opcua_worker_isolates_single_bad_node() -> None:
    emitted = []
    fake_values = {
        "ns=2;s=PMP101A.VIB_NDE_V": RuntimeError("BadNodeIdUnknown"),
        "ns=2;s=PMP101A.TMP_BRG_DE": 64.0,
    }
    worker = mods["opcua_worker"].OpcUaIngestWorker(
        endpoint_url="opc.tcp://plc-mock:4840",
        nodes=mods["opcua_worker"].DEFAULT_OPCUA_NODES,
        on_readings=lambda batch: emitted.extend(batch),
        client_factory=lambda _url: _FakeOpcUaClient(fake_values),
    )

    readings = asyncio.run(worker.poll_once())
    assert len(readings) == 1
    assert readings[0].sensor_id == "TMP-101A-BRG-DE"
    assert readings[0].value == 64.0
