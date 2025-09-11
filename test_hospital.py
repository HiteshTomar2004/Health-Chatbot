from app import get_nearby_hospitals_mock
from datetime import datetime
import json

# Test for Delhi
result_delhi = get_nearby_hospitals_mock("Delhi")

# Test for Mumbai
result_mumbai = get_nearby_hospitals_mock("Mumbai")

# Test for a city not in the mock (e.g., Pune)
result_pune = get_nearby_hospitals_mock("Pune")

output = {
    "timestamp": datetime.now().isoformat(),
    "Delhi": result_delhi,
    "Mumbai": result_mumbai,
    "Pune": result_pune
}

print(json.dumps(output, indent=2, ensure_ascii=False))
