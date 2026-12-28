from flight_overlay.route_progress import RouteProgressTracker, haversine_nm


def test_haversine_known_distance():
    assert 59 < haversine_nm((0, 0), (0, 1)) < 61


def test_progress_projects_live_position_onto_route():
    tracker = RouteProgressTracker()
    tracker.set_plan(
        {
            "id": "test-route",
            "distanceNm": 600,
            "routePoints": [
                {"lat": 0, "lon": 0},
                {"lat": 0, "lon": 5},
                {"lat": 0, "lon": 10},
            ],
        }
    )
    assert 49 < tracker.update(0.01, 5) < 51


def test_progress_does_not_move_backward():
    tracker = RouteProgressTracker()
    tracker.set_plan(
        {
            "id": "route",
            "routePoints": [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 10}],
        }
    )
    first = tracker.update(0, 7)
    second = tracker.update(0, 4)
    assert second >= first


def test_new_plan_resets_progress():
    tracker = RouteProgressTracker()
    tracker.set_plan(
        {"id": "one", "routePoints": [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 1}]}
    )
    tracker.update(0, 0.8)
    tracker.set_plan(
        {"id": "two", "routePoints": [{"lat": 1, "lon": 0}, {"lat": 1, "lon": 1}]}
    )
    assert tracker.progress is None


def named_plan():
    return {
        "id": "named",
        "routePoints": [
            {"lat": 0, "lon": 0, "ident": "DEP"},
            {"lat": 0, "lon": 1, "ident": "ALPHA"},
            {"lat": 0, "lon": 2, "ident": "BRAVO"},
            {"lat": 0, "lon": 3, "ident": "ARR"},
        ],
    }


def test_named_waypoint_sequence_and_distance():
    tracker = RouteProgressTracker()
    tracker.set_plan(named_plan())
    tracker.update(0, 0.5)
    assert tracker.next_waypoint_name == "ALPHA"
    assert tracker.next_waypoint_index == 1
    assert 29 < tracker.next_waypoint_distance < 31
    tracker.update(0, 1)
    assert tracker.next_waypoint_name == "BRAVO"
    tracker.update(0, 2.3)
    assert tracker.next_waypoint_name == "ARR"
    tracker.update(0, 3)
    assert tracker.progress == 100
    assert tracker.arrived and tracker.next_waypoint_distance is None
    assert tracker.next_waypoint_name is None


def test_clear_plan_and_invalid_position_do_not_leave_stale_waypoint():
    tracker = RouteProgressTracker()
    tracker.set_plan(named_plan())
    tracker.update(0, 0.5)
    progress = tracker.progress
    assert tracker.update(None, 0) == progress
    assert tracker.next_waypoint_name is None
    assert tracker.next_waypoint_index is None
    assert tracker.next_waypoint_distance is None
    tracker.set_plan(None)
    assert tracker.update(0, 0.5) is None
    assert tracker.points == []
    assert tracker.identifiers == []


def test_same_id_changed_geometry_resets_route():
    tracker = RouteProgressTracker()
    plan = named_plan()
    tracker.set_plan(plan)
    tracker.update(0, 2)
    assert tracker.set_plan(plan) is False
    plan["routePoints"][1]["ident"] = "NEW"
    assert tracker.set_plan(plan) is True
    assert tracker.progress is None
    tracker.update(0, 0.5)
    assert tracker.next_waypoint_name == "NEW"


def test_invalid_fixes_skipped_and_duplicate_identifier_retained():
    tracker = RouteProgressTracker()
    tracker.set_plan({"id": "invalid", "routePoints": [
        None, "bad", {"lat": "nan", "lon": 4}, {"lat": 100, "lon": 0},
        {"lat": 0, "lon": 0}, {"lat": 0, "lon": 0, "ident": "DEP"},
        {"lat": 0, "lon": 1, "ident": "ARR"},
    ]})
    assert tracker.identifiers == ["DEP", "ARR"]
    tracker.update(0, 0.5)
    assert tracker.next_waypoint_name == "ARR"


def test_crossing_route_keeps_continuous_waypoint():
    tracker = RouteProgressTracker()
    tracker.set_plan({"id": "crossing", "routePoints": [
        {"lat": -1, "lon": -1, "ident": "DEP"},
        {"lat": 1, "lon": 1, "ident": "ALPHA"},
        {"lat": 1, "lon": -1, "ident": "BRAVO"},
        {"lat": -1, "lon": 1, "ident": "ARR"},
    ]})
    tracker.update(-0.5, -0.5)
    p1 = tracker.update(0, 0)
    assert tracker.next_waypoint_name == "ALPHA"
    tracker.update(1, 1)
    tracker.update(1, 0)
    assert tracker.next_waypoint_name == "BRAVO"
    assert tracker.update(0, 0) >= p1
    assert tracker.next_waypoint_name == "ARR"


def test_loop_near_destination_is_not_premature_arrival():
    tracker = RouteProgressTracker()
    tracker.set_plan({"id": "loop", "routePoints": [
        {"lat": 0, "lon": 0, "ident": "DEP"},
        {"lat": 0, "lon": 1, "ident": "ALPHA"},
        {"lat": 1, "lon": 1, "ident": "BRAVO"},
        {"lat": 0, "lon": 0, "ident": "ARR"},
    ]})
    assert tracker.update(0, 0) == 0
    assert not tracker.arrived
    assert tracker.next_waypoint_name == "ALPHA"
