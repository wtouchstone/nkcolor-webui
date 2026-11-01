import nkcolor_webui.models as models
from nkcolor_webui.models.route_registry import ROUTES, ROUTES_BY_KEY
from nkcolor_webui.routes.dispatcher import route_keys


ALLOWED_KINDS = {"json", "image", "binary", "text", "html", "static"}


def test_registry_covers_every_current_get_and_post_route():
    branches = route_keys()
    source_keys = set(branches)
    registry_keys = {route.key for route in ROUTES}

    assert registry_keys == source_keys
    assert len(branches) == len(ROUTES)


def test_registry_route_keys_are_unique():
    keys = [route.key for route in ROUTES]
    assert len(keys) == len(set(keys))
    assert len(ROUTES_BY_KEY) == len(ROUTES)
    assert all(ROUTES_BY_KEY[key].key == key for key in keys)


def test_registry_models_and_kinds_are_named():
    for route in ROUTES:
        assert route.method in ("GET", "POST")
        assert route.path.startswith("/")
        assert route.request_model.strip()
        assert route.response_model.strip()
        assert route.kind in ALLOWED_KINDS


def test_registry_model_names_resolve_to_concrete_types():
    for route in ROUTES:
        for name in (*route.request_model.split(" | "), *route.response_model.split(" | ")):
            assert hasattr(models, name), f"{route.method} {route.path} uses missing {name}"


def test_registry_marks_all_byte_response_routes():
    kinds = {route.key: route.kind for route in ROUTES}
    assert kinds[("GET", "/")] == "html"
    assert kinds[("GET", "/static/{name}")] == "static"
    assert kinds[("GET", "/api/debug-log.txt")] == "text"
    for route in ROUTES:
        if route.path.endswith(".jpg") or route.path == "/api/render":
            assert route.kind == "image"
        if route.path.endswith(".bin"):
            assert route.kind == "binary"
