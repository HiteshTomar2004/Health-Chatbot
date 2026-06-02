import logging
import time

import requests


logger = logging.getLogger(__name__)

_outbreak_cache = {"data": None, "ts": 0}


def get_vaccination_centers(pincode, date):
    """Fetch vaccination centers from CoWIN API with a demo fallback."""
    url = (
        "https://cdn-api.co-vin.in/api/v2/appointment/sessions/public/findByPin"
        f"?pincode={pincode}&date={date}"
    )
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/115.0 Safari/537.36"
        ),
        "Accept-Language": "en_US",
        "Accept": "application/json",
    }

    try:
        res = requests.get(url, headers=headers, timeout=10)
        if res.status_code == 200:
            data = res.json()
            if "sessions" in data and data["sessions"]:
                centers = [
                    f"{s['name']} ({s['address']}) - {s['vaccine']} ({s['available_capacity']} slots)"
                    for s in data["sessions"][:3]
                ]
                return "\n".join(centers)
            return "No vaccination centers found for that pincode/date."

        logger.warning("CoWIN API error %s, using mock fallback", res.status_code)
    except Exception as e:
        logger.error("CoWIN exception: %s, using mock fallback", e)

    mock_centers = [
        "Apollo Hospital (Delhi) - COVISHIELD (25 slots)",
        "AIIMS Delhi - COVAXIN (40 slots)",
        "Fortis Healthcare - Sputnik V (15 slots)",
    ]
    return "Using demo data:\n" + "\n".join(mock_centers)


def get_nearby_hospitals_mock(city="Delhi"):
    """Mock Health Facility Registry search with Indian state capital examples."""
    hospitals = {
        "delhi": ["AIIMS Delhi", "Safdarjung Hospital", "Lok Nayak Hospital"],
        "mumbai": ["JJ Hospital", "KEM Hospital", "Sion Hospital"],
        "bengaluru": ["NIMHANS", "Manipal Hospital", "St. John's Medical College"],
        "chennai": ["Apollo Hospital", "Stanley Medical College", "Fortis Malar Hospital"],
        "kolkata": ["SSKM Hospital", "Apollo Gleneagles", "Peerless Hospital"],
        "hyderabad": ["Osmania General Hospital", "Apollo Hospital", "KIMS Hospital"],
        "thiruvananthapuram": ["Medical College Hospital", "KIMSHEALTH", "Ananthapuri Hospital"],
        "bhopal": ["AIIMS Bhopal", "Hamidia Hospital", "Bansal Hospital"],
        "lucknow": ["KGMU", "SGPGIMS", "Ram Manohar Lohia Hospital"],
        "jaipur": ["SMS Hospital", "Fortis Jaipur", "CK Birla Hospital"],
        "patna": ["AIIMS Patna", "PMCH", "Ruban Memorial Hospital"],
        "ranchi": ["RIMS Ranchi", "Santevita Hospital", "Medanta Ranchi"],
        "raipur": ["AIIMS Raipur", "Ramkrishna CARE Hospital", "Dr. Bhimrao Ambedkar Hospital"],
        "gandhinagar": ["Civil Hospital Ahmedabad", "Apollo Ahmedabad", "Zydus Hospital"],
        "bhubaneswar": ["AIIMS Bhubaneswar", "KIMS Bhubaneswar", "SUM Hospital"],
        "shimla": ["IGMC Shimla", "Deen Dayal Upadhyay Hospital", "Fortis Hospital Mohali"],
        "dehradun": ["AIIMS Rishikesh", "Max Hospital Dehradun", "Himalayan Hospital"],
        "panaji": ["Goa Medical College", "Manipal Hospital Goa", "Apollo Victor Hospital"],
        "shillong": ["NEIGRIHMS", "Civil Hospital Shillong", "Nazareth Hospital"],
        "imphal": ["JNIMS", "RIMS Imphal", "Shija Hospitals"],
        "aizawl": ["Civil Hospital Aizawl", "Zoram Medical College"],
        "agartala": ["IGM Hospital", "Tripura Medical College", "Agartala Govt. Medical College"],
        "kohima": ["Naga Hospital", "Christian Institute of Health Sciences"],
        "itanagar": ["TRIHMS", "Heema Hospital"],
        "gangtok": ["CRH Sikkim Manipal", "STNM Hospital"],
        "dispur": ["GMCH Guwahati", "Apollo Guwahati", "GNRC Hospital"],
        "srinagar": ["SKIMS", "SMHS Hospital", "Bone & Joint Hospital"],
        "chandigarh": ["PGIMER Chandigarh", "GMCH Sector-32", "Fortis Mohali"],
        "puducherry": ["JIPMER", "Mahatma Gandhi Medical College", "Indira Gandhi Govt. Hospital"],
    }

    city_key = city.strip().lower()
    return "\n".join(hospitals.get(city_key, ["No hospitals found"]))


def get_outbreak_alerts(country="India"):
    """Fetch latest outbreak alerts from Rootnet COVID stats with a simple cache."""
    global _outbreak_cache
    now = time.time()

    if _outbreak_cache["data"] and now - _outbreak_cache["ts"] < 1800:
        return _outbreak_cache["data"]

    try:
        res = requests.get("https://api.rootnet.in/covid19-in/stats/latest", timeout=10)
        if res.status_code == 200:
            data = res.json()
            summary = data["data"]["summary"]
            msg = (
                "COVID-19 India Update:\n"
                f"- Confirmed: {summary['total']}\n"
                f"- Recovered: {summary['discharged']}\n"
                f"- Deaths: {summary['deaths']}\n"
                "(source: Rootnet API)"
            )
            _outbreak_cache = {"data": msg, "ts": now}
            return msg
        return f"Outbreak API error {res.status_code}. Try again later."
    except Exception:
        return (
            "Outbreak API unavailable. Using demo data.\n"
            "COVID-19 Update: Confirmed 5000, Recovered 4500, Deaths 200"
        )
