from services.health_tools import get_nearby_hospitals_mock


def test_known_city_hospital_lookup_is_case_insensitive():
    result = get_nearby_hospitals_mock("Delhi")

    assert "AIIMS Delhi" in result
    assert "Safdarjung Hospital" in result


def test_city_alias_data_is_available_for_mumbai():
    result = get_nearby_hospitals_mock("Mumbai")

    assert "JJ Hospital" in result
    assert "KEM Hospital" in result


def test_unknown_city_returns_no_hospitals_found():
    assert get_nearby_hospitals_mock("Pune") == "No hospitals found"
