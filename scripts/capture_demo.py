"""Capture release screenshots from the real local Flask application.

Optional developer dependency: playwright (and a Chromium installation).
No simulator, external integrations, credentials, or network calls are used.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from flight_overlay.app import create_app
from flight_overlay.integrations import IntegrationManager
from flight_overlay.models import ConnectionHealth, Telemetry

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium", help="Path to installed Chromium (optional)")
    parser.add_argument("--output", type=Path, default=ROOT / "screenshots")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        app = create_app(settings_path=Path(tmp) / "settings.json", start_services=False)
        integrations = app.extensions["overlay_integrations"]
        telemetry = app.extensions["overlay_telemetry"]
        # Illustrative route and sample values, not an actual flight or navigation plan.
        plan = IntegrationManager._parse_simbrief({
            "params": {"request_id": "release-demo"},
            "general": {"icao_airline": "DEMO", "flight_number": "210", "route_distance": 270,
                        "initial_altitude": 35000, "route": "PEACH GUNTR BLD"},
            "origin": {"icao_code": "KGCN", "name": "Grand Canyon", "pos_lat": 35.95, "pos_long": -112.15},
            "destination": {"icao_code": "KLAS", "name": "Harry Reid Intl", "pos_lat": 36.08, "pos_long": -115.15},
            "navlog": {"fix": [
                {"ident": "PEACH", "pos_lat": 36.2, "pos_long": -113.15},
                {"ident": "GUNTR", "pos_lat": 36.25, "pos_long": -114.45},
                {"ident": "BLD", "pos_lat": 35.99, "pos_long": -114.86},
            ]},
        })
        integrations._plan = plan
        integrations._set("simbrief", integrations._status("connected", "Synthetic route"))
        settings = app.extensions["overlay_settings"]
        demo_settings = settings.get()
        demo_settings["appearance"]["showCoordinates"] = False
        settings.save(demo_settings)

        def set_position(lat, lon, state="demo"):
            telemetry._set(Telemetry(
                airspeed=286, ground_speed=301, altitude=18420, agl=17500,
                vertical_speed=1650, heading=273, latitude=lat, longitude=lon,
                distance=0, gps_ete=4120, gps_eta=78360, on_ground=False,
                engines_running=True,
            ), ConnectionHealth(state=state, label="Synthetic demo"))

        set_position(36.23, -113.85)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=args.chromium, headless=True,
                                            args=["--no-sandbox"])
                page = browser.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(url + "/preview")
                page.locator(".waypoint-chip.current", has_text="GUNTR").wait_for()
                assert "GUNTR" in page.locator('[data-metric="distance"] .metric-label').inner_text()
                page.wait_for_timeout(1200)
                page.locator("#flightOverlay").screenshot(path=args.output / "v2.1.0-waypoints.png")
                page.goto(url + "/settings")
                iframe = page.frame_locator("#previewFrame")
                iframe.locator(".waypoint-chip.current", has_text="GUNTR").wait_for()
                page.wait_for_timeout(1000)
                page.screenshot(path=args.output / "v2.1.0-settings.png")

                page.goto(url + "/overlay")
                page.locator(".waypoint-chip.current", has_text="GUNTR").wait_for()
                set_position(36.25, -114.45)
                page.locator(".waypoint-chip.current", has_text="BLD").wait_for()
                set_position(None, None, "disconnected")
                page.locator(".waypoint-chip.current").wait_for(state="detached")
                assert page.locator('[data-value="distance"]').inner_text() == "INOP"
                integrations._plan = None
                page.locator("#waypointStrip").wait_for(state="hidden")
                assert not errors, errors
                browser.close()
            print("Browser smoke passed; captured two real screenshots with synthetic flight data.")
        finally:
            server.shutdown()
            thread.join(timeout=3)


if __name__ == "__main__":
    main()
