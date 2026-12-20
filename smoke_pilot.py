"""Offline smoke check using a fresh in-memory database, without camera threads."""
import os
from unittest.mock import patch

os.environ["XVR_DATABASE_URI"] = "sqlite://"
os.environ["XVR_SECURE_COOKIE"] = "1"
with patch("engine.recorder.EngineManager._cleanup_loop", return_value=None):
    from app import app, db, User, Camera, engine_manager

app.config["TESTING"] = True
password = os.urandom(24).hex()
result = app.test_cli_runner().invoke(args=["init-admin", "--username", "pilot"],
                                     input=f"{password}\n{password}\n")
assert result.exit_code == 0, result.output
with app.app_context():
    assert User.query.one().password != password

client = app.test_client()
base = "https://localhost"
assert client.get("/", base_url=base).status_code == 302
assert client.get("/login", base_url=base).status_code == 200
assert "api_auth_google" not in app.view_functions
form = dict(username="pilot", password=password)
assert client.post("/login", base_url=base, data=form,
                   headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
response = client.post("/login", base_url=base, data=form)
assert response.status_code == 302 and "Secure" in response.headers["Set-Cookie"]
for path in ["/", "/cameras", "/camera-groups", "/cctv-viewer", "/api/camera_statuses"]:
    response = client.get(path, base_url=base)
    assert response.status_code == 200 and response.cache_control.no_store, path
# Register sample channels without opening a stream or connecting to any device.
with patch.object(engine_manager, "start_camera") as start:
    response = client.post("/api/nvr/adopt", base_url=base, data={
        "name": "Test NVR", "ip": "192.0.2.10", "channel_count": 4, "user": "viewer",
        "code": os.urandom(12).hex(),
    })
    assert response.status_code == 302
    start.assert_not_called()
with app.app_context():
    assert Camera.query.count() == 4 and not Camera.query.filter_by(is_recording=True).count()
assert len(client.get("/api/camera_statuses", base_url=base).get_json()) == 4
assert client.get("/", base_url=base).status_code == 200
print("Pilot smoke check passed")
