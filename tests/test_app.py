from flight_overlay.app import create_app
from flight_overlay.version import __version__


def test_pages_and_health(tmp_path):
    app = create_app(settings_path=tmp_path / "settings.json", start_services=False)
    client = app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/settings").status_code == 200
    health = client.get("/healthz").get_json()
    assert health["ok"] is True
    assert health["version"] == "2.1.0" == __version__
    data = client.get("/api/data").get_json()
    assert data["progress"] is None
    assert data["progressSource"] == "unavailable"
    assert data["phase"]["label"] == "At the gate"


def test_settings_api_persists_validated_values(tmp_path):
    path = tmp_path / "settings.json"
    app = create_app(settings_path=path, start_services=False)
    client = app.test_client()
    settings = client.get("/api/settings").get_json()["settings"]
    settings["appearance"]["theme"] = "aurora"
    settings["appearance"]["transparency"] = 44
    response = client.put("/api/settings", json=settings)
    assert response.status_code == 200
    saved = response.get_json()["settings"]
    assert saved["appearance"]["theme"] == "aurora"
    assert saved["appearance"]["transparency"] == 44
    assert path.exists()


def test_aircraft_assets_are_intrinsically_right_facing():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for asset in (root / "static" / "images" / "aircraft").glob("*.svg"):
        assert "rotate(90" in asset.read_text(encoding="utf-8"), asset.name


def test_waypoint_api_fallback_disconnect_and_plan_reset(tmp_path):
    from flight_overlay.models import Telemetry, ConnectionHealth
    app = create_app(settings_path=tmp_path / "settings.json", start_services=False)
    client = app.test_client()
    telemetry = app.extensions["overlay_telemetry"]
    integrations = app.extensions["overlay_integrations"]
    integrations._plan = {"id": "first", "routePoints": [
        {"lat": 0, "lon": 0, "ident": "DEP"},
        {"lat": 0, "lon": 1, "ident": "ALPHA"},
        {"lat": 0, "lon": 2, "ident": "ARR"},
    ]}
    telemetry._set(Telemetry(latitude=0, longitude=0.5, distance=0), ConnectionHealth(state="connected"))
    data = client.get("/api/data").json
    assert data["telemetry"]["next_waypoint"] == "ALPHA"
    assert data["telemetry"]["distance_source"] == "simbrief_route"
    assert 29 < data["telemetry"]["distance"] < 31
    assert data["routeWaypoints"]["nextIndex"] == 1
    assert data["routeWaypoints"]["points"] == ["DEP", "ALPHA", "ARR"]

    telemetry._set(Telemetry(latitude=0, longitude=0.5, distance=14), ConnectionHealth(state="disconnected"))
    data = client.get("/api/data").json
    assert data["telemetry"]["distance"] is None
    assert data["telemetry"]["next_waypoint"] is None
    assert data["routeWaypoints"]["nextIndex"] is None

    integrations._plan = None
    telemetry._set(Telemetry(latitude=0, longitude=0.5, distance=14), ConnectionHealth(state="connected"))
    data = client.get("/api/data").json
    assert data["routeWaypoints"]["points"] == []
    assert data["telemetry"]["distance"] == 14
    assert data["telemetry"]["distance_source"] == "simconnect_gps"
    telemetry._set(Telemetry(latitude=0, longitude=0.5, distance=0), ConnectionHealth(state="connected"))
    assert client.get("/api/data").json["telemetry"]["distance"] is None
