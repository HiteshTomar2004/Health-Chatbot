from services.health_tools import get_vaccination_centers


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_cowin_lookup_formats_available_sessions(monkeypatch):
    payload = {
        "sessions": [
            {
                "name": "Clinic One",
                "address": "Main Road",
                "vaccine": "COVISHIELD",
                "available_capacity": 12,
            },
            {
                "name": "Clinic Two",
                "address": "Market Street",
                "vaccine": "COVAXIN",
                "available_capacity": 5,
            },
        ]
    }

    def fake_get(url, headers, timeout):
        return FakeResponse(200, payload)

    monkeypatch.setattr("services.health_tools.requests.get", fake_get)

    result = get_vaccination_centers("110001", "11-09-2025")

    assert "Clinic One (Main Road) - COVISHIELD (12 slots)" in result
    assert "Clinic Two (Market Street) - COVAXIN (5 slots)" in result


def test_cowin_lookup_handles_empty_sessions(monkeypatch):
    def fake_get(url, headers, timeout):
        return FakeResponse(200, {"sessions": []})

    monkeypatch.setattr("services.health_tools.requests.get", fake_get)

    result = get_vaccination_centers("110001", "11-09-2025")

    assert result == "No vaccination centers found for that pincode/date."


def test_cowin_lookup_uses_demo_data_when_api_fails(monkeypatch):
    def fake_get(url, headers, timeout):
        return FakeResponse(500)

    monkeypatch.setattr("services.health_tools.requests.get", fake_get)

    result = get_vaccination_centers("110001", "11-09-2025")

    assert "Using demo data" in result
    assert "Apollo Hospital" in result
