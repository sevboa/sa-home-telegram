from __future__ import annotations

import pytest
from botfix import load
from drivers_w2b import drive_status
from sa_home_node.monitor.models import ALERTING, KIND_CPU, OK, HealthState

from sa_home_telegram import monitor_parse, render_status

DATA = load("render/status.json")


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_status_text_matches_prototype(case):
    assert drive_status(case, render_status, monitor_parse) == case["expected"]


def test_render_cpu_lines_single_and_multi_socket():
    single = [HealthState("cpu:0", KIND_CPU, "CPU 0", OK, 42.5, 0, None)]
    assert render_status.render_cpu_lines(single, 80.0, 90.0) == ["✅ CPU: 42.5°C 🙂"]

    dual = [
        HealthState("cpu:0", KIND_CPU, "CPU 0", OK, 29.0, 0, None),
        HealthState("cpu:1", KIND_CPU, "CPU 1", ALERTING, 86.2, 3, None),
    ]
    assert render_status.render_cpu_lines(dual, 80.0, 90.0) == [
        "✅ CPU 0: 29.0°C 🥶",
        "🔥 CPU 1: 86.2°C 🥵",
    ]

    legacy_dual = [
        HealthState("cpu:coretemp:Package id 0", KIND_CPU, "Package id 0", OK, 31.0, 0, None),
        HealthState("cpu:coretemp:Package id 1", KIND_CPU, "Package id 1", OK, 37.5, 0, None),
    ]
    assert render_status.render_cpu_lines(legacy_dual, 80.0, 90.0) == [
        "✅ CPU 0: 31.0°C 🥶",
        "✅ CPU 1: 37.5°C 🙂",
    ]
