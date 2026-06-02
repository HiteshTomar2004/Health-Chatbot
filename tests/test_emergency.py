from services.emergency import emergency_guidance_response, is_emergency_message


def test_emergency_red_flags_are_detected():
    messages = [
        "severe chest pain",
        "he is not breathing",
        "need help urgently",
        "call an ambulance",
        "possible stroke",
    ]

    for message in messages:
        assert is_emergency_message(message) is True


def test_non_emergency_messages_do_not_trigger():
    messages = [
        "hello",
        "hi there",
        "help me understand fever symptoms",
        "mild headache",
        "random message about school",
    ]

    for message in messages:
        assert is_emergency_message(message) is False


def test_emergency_guidance_prioritizes_external_emergency_services():
    response = emergency_guidance_response()

    assert "call emergency services" in response.lower()
    assert "102/108/911" in response
