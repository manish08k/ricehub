"""Offline geography for India: city/state coordinates, distance, delivery time and *indicative* freight.

Coordinates are approximate (good to a few km). Distances are straight-line x 1.3 as a road estimate.
"""
import math

# name: (lat, lng, state)
CITIES = {
    "Bengaluru": (12.97, 77.59, "Karnataka"), "Mysuru": (12.30, 76.64, "Karnataka"), "Mandya": (12.52, 76.90, "Karnataka"),
    "Hubballi": (15.36, 75.12, "Karnataka"), "Belagavi": (15.85, 74.50, "Karnataka"), "Mangaluru": (12.91, 74.86, "Karnataka"),
    "Davangere": (14.47, 75.92, "Karnataka"), "Ballari": (15.14, 76.92, "Karnataka"), "Raichur": (16.21, 77.36, "Karnataka"),
    "Shivamogga": (13.93, 75.57, "Karnataka"), "Gangavathi": (15.43, 76.53, "Karnataka"), "Sindhanur": (15.77, 76.76, "Karnataka"),
    "Kalaburagi": (17.33, 76.83, "Karnataka"), "Hassan": (13.00, 76.10, "Karnataka"),
    "Chennai": (13.08, 80.27, "Tamil Nadu"), "Coimbatore": (11.02, 76.96, "Tamil Nadu"), "Madurai": (9.93, 78.12, "Tamil Nadu"),
    "Thanjavur": (10.79, 79.14, "Tamil Nadu"), "Tiruchirappalli": (10.79, 78.70, "Tamil Nadu"), "Salem": (11.66, 78.15, "Tamil Nadu"),
    "Erode": (11.34, 77.72, "Tamil Nadu"), "Tirunelveli": (8.73, 77.70, "Tamil Nadu"), "Vellore": (12.92, 79.13, "Tamil Nadu"),
    "Kumbakonam": (10.96, 79.38, "Tamil Nadu"), "Nagapattinam": (10.77, 79.84, "Tamil Nadu"), "Tiruvarur": (10.77, 79.64, "Tamil Nadu"),
    "Hyderabad": (17.39, 78.49, "Telangana"), "Warangal": (17.97, 79.59, "Telangana"), "Nizamabad": (18.67, 78.09, "Telangana"),
    "Karimnagar": (18.44, 79.13, "Telangana"),
    "Visakhapatnam": (17.69, 83.22, "Andhra Pradesh"), "Vijayawada": (16.51, 80.65, "Andhra Pradesh"), "Guntur": (16.31, 80.44, "Andhra Pradesh"),
    "Rajahmundry": (17.00, 81.80, "Andhra Pradesh"), "Kakinada": (16.99, 82.25, "Andhra Pradesh"), "Nellore": (14.44, 79.99, "Andhra Pradesh"),
    "Tirupati": (13.63, 79.42, "Andhra Pradesh"), "Kurnool": (15.83, 78.04, "Andhra Pradesh"), "Eluru": (16.71, 81.10, "Andhra Pradesh"),
    "Bhimavaram": (16.54, 81.52, "Andhra Pradesh"),
    "Kochi": (9.93, 76.27, "Kerala"), "Thiruvananthapuram": (8.52, 76.94, "Kerala"), "Kozhikode": (11.26, 75.78, "Kerala"),
    "Thrissur": (10.53, 76.21, "Kerala"), "Palakkad": (10.78, 76.65, "Kerala"), "Alappuzha": (9.49, 76.34, "Kerala"),
    "Mumbai": (19.08, 72.88, "Maharashtra"), "Pune": (18.52, 73.86, "Maharashtra"), "Nagpur": (21.15, 79.09, "Maharashtra"),
    "Nashik": (20.00, 73.79, "Maharashtra"), "Kolhapur": (16.70, 74.24, "Maharashtra"), "Bhandara": (21.17, 79.65, "Maharashtra"),
    "Gondia": (21.46, 80.19, "Maharashtra"),
    "Ahmedabad": (23.02, 72.57, "Gujarat"), "Surat": (21.17, 72.83, "Gujarat"), "Vadodara": (22.31, 73.18, "Gujarat"), "Rajkot": (22.30, 70.80, "Gujarat"),
    "Jaipur": (26.91, 75.79, "Rajasthan"), "Jodhpur": (26.24, 73.02, "Rajasthan"),
    "Delhi": (28.61, 77.21, "Delhi"),
    "Lucknow": (26.85, 80.95, "Uttar Pradesh"), "Kanpur": (26.45, 80.35, "Uttar Pradesh"), "Varanasi": (25.32, 82.97, "Uttar Pradesh"),
    "Agra": (27.18, 78.02, "Uttar Pradesh"), "Gorakhpur": (26.76, 83.37, "Uttar Pradesh"), "Bareilly": (28.37, 79.43, "Uttar Pradesh"),
    "Meerut": (28.98, 77.71, "Uttar Pradesh"),
    "Ludhiana": (30.90, 75.86, "Punjab"), "Amritsar": (31.63, 74.87, "Punjab"), "Patiala": (30.34, 76.39, "Punjab"),
    "Khanna": (30.70, 76.22, "Punjab"), "Jalandhar": (31.33, 75.58, "Punjab"), "Chandigarh": (30.73, 76.78, "Chandigarh"),
    "Karnal": (29.69, 76.99, "Haryana"), "Kurukshetra": (29.97, 76.88, "Haryana"), "Kaithal": (29.80, 76.40, "Haryana"),
    "Panipat": (29.39, 76.97, "Haryana"), "Gurugram": (28.46, 77.03, "Haryana"), "Ambala": (30.38, 76.78, "Haryana"),
    "Sonipat": (28.99, 77.02, "Haryana"), "Hisar": (29.15, 75.72, "Haryana"),
    "Bhopal": (23.26, 77.41, "Madhya Pradesh"), "Indore": (22.72, 75.86, "Madhya Pradesh"), "Jabalpur": (23.18, 79.99, "Madhya Pradesh"),
    "Raipur": (21.25, 81.63, "Chhattisgarh"), "Bilaspur": (22.08, 82.14, "Chhattisgarh"), "Durg": (21.19, 81.28, "Chhattisgarh"),
    "Bhubaneswar": (20.30, 85.82, "Odisha"), "Cuttack": (20.46, 85.88, "Odisha"), "Sambalpur": (21.47, 83.97, "Odisha"),
    "Kolkata": (22.57, 88.36, "West Bengal"), "Bardhaman": (23.23, 87.86, "West Bengal"), "Siliguri": (26.73, 88.40, "West Bengal"),
    "Patna": (25.59, 85.14, "Bihar"), "Gaya": (24.80, 85.00, "Bihar"), "Muzaffarpur": (26.12, 85.39, "Bihar"),
    "Ranchi": (23.34, 85.31, "Jharkhand"), "Guwahati": (26.14, 91.74, "Assam"),
    "Dehradun": (30.32, 78.03, "Uttarakhand"), "Rudrapur": (28.98, 79.40, "Uttarakhand"),
    "Jammu": (32.73, 74.86, "Jammu and Kashmir"), "Srinagar": (34.08, 74.80, "Jammu and Kashmir"),
    "Panaji": (15.50, 73.83, "Goa"), "Puducherry": (11.93, 79.83, "Puducherry"), "Shimla": (31.10, 77.17, "Himachal Pradesh"),
}
STATES = {
    "Karnataka": (15.3, 75.7), "Tamil Nadu": (11.1, 78.7), "Andhra Pradesh": (15.9, 79.7), "Telangana": (17.9, 79.0),
    "Kerala": (10.5, 76.3), "Maharashtra": (19.7, 75.7), "Gujarat": (22.7, 71.6), "Rajasthan": (27.0, 74.2), "Delhi": (28.6, 77.2),
    "Uttar Pradesh": (26.8, 80.9), "Punjab": (31.0, 75.3), "Haryana": (29.1, 76.1), "Madhya Pradesh": (23.5, 78.0),
    "Chhattisgarh": (21.3, 81.7), "Odisha": (20.5, 84.4), "West Bengal": (23.0, 87.9), "Bihar": (25.6, 85.6),
    "Jharkhand": (23.6, 85.3), "Assam": (26.4, 92.9), "Uttarakhand": (30.1, 79.3), "Jammu and Kashmir": (33.8, 76.6),
    "Himachal Pradesh": (31.9, 77.2), "Goa": (15.4, 74.0), "Chandigarh": (30.7, 76.8), "Puducherry": (11.9, 79.8),
}
ALIASES = {"bangalore": "bengaluru", "mysore": "mysuru", "madras": "chennai", "bombay": "mumbai", "calcutta": "kolkata",
           "trichy": "tiruchirappalli", "vizag": "visakhapatnam", "trivandrum": "thiruvananthapuram", "cochin": "kochi",
           "gurgaon": "gurugram", "pondicherry": "puducherry", "new delhi": "delhi", "belgaum": "belagavi", "hubli": "hubballi",
           "bellary": "ballari", "mangalore": "mangaluru", "shimoga": "shivamogga", "tanjore": "thanjavur", "calicut": "kozhikode",
           "alleppey": "alappuzha", "benares": "varanasi", "poona": "pune", "baroda": "vadodara"}

_CITY_LOWER = {k.lower(): v for k, v in CITIES.items()}
_STATE_LOWER = {k.lower(): v for k, v in STATES.items()}
CITY_NAMES = sorted(CITIES)
STATE_NAMES = sorted(STATES)


def lookup(city="", state=""):
    """(lat, lng) for a city if known, else the state's centre, else None."""
    c = (city or "").strip().lower()
    c = ALIASES.get(c, c)
    if c in _CITY_LOWER:
        return _CITY_LOWER[c][:2]
    s = (state or "").strip().lower()
    if s in _STATE_LOWER:
        return _STATE_LOWER[s]
    return None


def distance_km(a, b):
    """Estimated road distance between two (lat,lng) points, in km (None if either is unknown)."""
    if not a or not b:
        return None
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(h)) * 1.3))


FREIGHT = {"small_base": 3.0, "small_per_km": 0.006, "small_min": 150, "big_per_tonne_km": 3.2, "big_min": 1500, "km_per_day": 450}   # changed from the admin Settings page


def eta_days(km):
    return None if km is None else max(1, math.ceil(km / FREIGHT["km_per_day"])) + 1   # 1 day to dispatch + the daily distance


def freight_estimate(km, qty_kg):
    """INDICATIVE freight in rupees. Real cost is quoted by the transporter."""
    if km is None:
        return None
    F = FREIGHT
    if qty_kg < 1000:
        return max(F["small_min"], round(qty_kg * (F["small_base"] + km * F["small_per_km"]) / 10) * 10)
    return max(F["big_min"], round((qty_kg / 1000) * km * F["big_per_tonne_km"] / 10) * 10)
