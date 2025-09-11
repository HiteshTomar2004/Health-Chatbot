from flask import Flask, request, jsonify
import sqlite3
import os
from datetime import datetime
from twilio.twiml.messaging_response import MessagingResponse
from twilio.twiml.voice_response import VoiceResponse
from twilio.rest import Client
from google.cloud import dialogflow
from googletrans import Translator
import json
import logging
import re
import time
import google.generativeai as genai
import requests   # <-- added for Govt APIs

# Initialize Flask app
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'your-secret-key-here')

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# API Configuration
TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID')
TWILIO_AUTH_TOKEN = os.environ.get('TWILIO_AUTH_TOKEN')
TWILIO_PHONE_NUMBER = os.environ.get('TWILIO_PHONE_NUMBER')

# Dialogflow Configuration
GOOGLE_PROJECT_ID = os.environ.get('GOOGLE_PROJECT_ID')
GOOGLE_LANGUAGE_CODE = 'en-US'

# --- START: Write Dialogflow service account JSON from env into a temp file ---
if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS_JSON"):
    try:
        creds_path = "/tmp/gcp_creds.json"
        with open(creds_path, "w") as f:
            f.write(os.environ["GOOGLE_APPLICATION_CREDENTIALS_JSON"])
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = creds_path
        logger.info("Wrote GOOGLE_APPLICATION_CREDENTIALS_JSON to /tmp/gcp_creds.json")
    except Exception as e:
        logger.error(f"Failed to write Google credentials to file: {e}")
# --- END credentials block ---

# Gemini AI Configuration
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-1.5-flash')
MAX_RESPONSE_LENGTH = int(os.environ.get('MAX_RESPONSE_LENGTH', '300'))
AI_TEMPERATURE = float(os.environ.get('AI_TEMPERATURE', '0.7'))

# Initialize clients
twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN) if TWILIO_ACCOUNT_SID else None
translator = Translator()

# Configure Gemini
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    gemini_model = genai.GenerativeModel(GEMINI_MODEL)
else:
    gemini_model = None
    logger.warning("Gemini API key not configured")

# --- Emergency keyword detection (safe version) ---
EMERGENCY_PATTERNS = [
    r"\bseizure\b",
    r"\bnot breathing\b",
    r"\bdifficulty breathing\b",
    r"\bcan't breathe\b",
    r"\bcannot breathe\b",
    r"\bchest pain(s)?\b",
    r"\bunconscious\b",
    r"\bfaint(ing)?\b",
    r"\bheavy bleeding\b",
    r"\bstroke\b",
    r"\bloss of consciousness\b",
    r"\bsevere pain\b",
    r"\bcollapse\b",
    r"\bdying\b",
    r"\bemergency\b",
    r"\burgent\b",
    r"\bneed help\b"  # safer than matching plain "help"
]

def is_emergency_message(text: str) -> bool:
    """Check if the message contains emergency phrases (regex-based)."""
    if not text:
        return False
    text = text.lower()
    for p in EMERGENCY_PATTERNS:
        try:
            if re.search(p, text):
                return True
        except re.error:
            # fallback: skip invalid pattern
            continue
    return False

# --- Government of India API Integrations (CoWIN, HFR mock) ---
def get_vaccination_centers(pincode, date):
    """Fetch vaccination centers from CoWIN API (with mock fallback)"""
    url = f"https://cdn-api.co-vin.in/api/v2/appointment/sessions/public/findByPin?pincode={pincode}&date={date}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0 Safari/537.36",
        "Accept-Language": "en_US",
        "Accept": "application/json"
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
            else:
                return "No vaccination centers found for that pincode/date."
        else:
            logger.warning(f"CoWIN API error {res.status_code}, using mock fallback")
    except Exception as e:
        logger.error(f"CoWIN exception: {e}, using mock fallback")

    # Mock fallback
    mock_centers = [
        "Apollo Hospital (Delhi) - COVISHIELD (25 slots)",
        "AIIMS Delhi - COVAXIN (40 slots)",
        "Fortis Healthcare - Sputnik V (15 slots)"
    ]
    return "⚠️ Using demo data:\n" + "\n".join(mock_centers)

def get_nearby_hospitals_mock(city="Delhi"):
    """Mock Health Facility Registry (HFR) search with state capitals"""
    hospitals = {
        "delhi": ["AIIMS Delhi 🏥", "Safdarjung Hospital 🏥", "Lok Nayak Hospital 🏥"],
        "mumbai": ["JJ Hospital 🏥", "KEM Hospital 🏥", "Sion Hospital 🏥"],
        "bengaluru": ["NIMHANS 🏥", "Manipal Hospital 🏥", "St. John's Medical College 🏥"],
        "chennai": ["Apollo Hospital 🏥", "Stanley Medical College 🏥", "Fortis Malar Hospital 🏥"],
        "kolkata": ["SSKM Hospital 🏥", "Apollo Gleneagles 🏥", "Peerless Hospital 🏥"],
        "hyderabad": ["Osmania General Hospital 🏥", "Apollo Hospital 🏥", "KIMS Hospital 🏥"],
        "thiruvananthapuram": ["Medical College Hospital 🏥", "KIMSHEALTH 🏥", "Ananthapuri Hospital 🏥"],
        "bhopal": ["AIIMS Bhopal 🏥", "Hamidia Hospital 🏥", "Bansal Hospital 🏥"],
        "lucknow": ["KGMU 🏥", "SGPGIMS 🏥", "Ram Manohar Lohia Hospital 🏥"],
        "jaipur": ["SMS Hospital 🏥", "Fortis Jaipur 🏥", "CK Birla Hospital 🏥"],
        "patna": ["AIIMS Patna 🏥", "PMCH 🏥", "Ruban Memorial Hospital 🏥"],
        "ranchi": ["RIMS Ranchi 🏥", "Santevita Hospital 🏥", "Medanta Ranchi 🏥"],
        "raipur": ["AIIMS Raipur 🏥", "Ramkrishna CARE Hospital 🏥", "Dr. Bhimrao Ambedkar Hospital 🏥"],
        "gandhinagar": ["Civil Hospital Ahmedabad 🏥", "Apollo Ahmedabad 🏥", "Zydus Hospital 🏥"],
        "bhubaneswar": ["AIIMS Bhubaneswar 🏥", "KIMS Bhubaneswar 🏥", "SUM Hospital 🏥"],
        "shimla": ["IGMC Shimla 🏥", "Deen Dayal Upadhyay Hospital 🏥", "Fortis Hospital Mohali 🏥"],
        "dehradun": ["AIIMS Rishikesh 🏥", "Max Hospital Dehradun 🏥", "Himalayan Hospital 🏥"],
        "panaji": ["Goa Medical College 🏥", "Manipal Hospital Goa 🏥", "Apollo Victor Hospital 🏥"],
        "shillong": ["NEIGRIHMS 🏥", "Civil Hospital Shillong 🏥", "Nazareth Hospital 🏥"],
        "imphal": ["JNIMS 🏥", "RIMS Imphal 🏥", "Shija Hospitals 🏥"],
        "aizawl": ["Civil Hospital Aizawl 🏥", "Zoram Medical College 🏥"],
        "agartala": ["IGM Hospital 🏥", "Tripura Medical College 🏥", "Agartala Govt. Medical College 🏥"],
        "kohima": ["Naga Hospital 🏥", "Christian Institute of Health Sciences 🏥"],
        "itanagar": ["TRIHMS 🏥", "Heema Hospital 🏥"],
        "gangtok": ["CRH Sikkim Manipal 🏥", "STNM Hospital 🏥"],
        "dispur": ["GMCH Guwahati 🏥", "Apollo Guwahati 🏥", "GNRC Hospital 🏥"],
        "srinagar": ["SKIMS 🏥", "SMHS Hospital 🏥", "Bone & Joint Hospital 🏥"],
        "chandigarh": ["PGIMER Chandigarh 🏥", "GMCH Sector-32 🏥", "Fortis Mohali 🏥"],
        "puducherry": ["JIPMER 🏥", "Mahatma Gandhi Medical College 🏥", "Indira Gandhi Govt. Hospital 🏥"]
    }

    city_key = city.strip().lower()
    if city_key in hospitals:
        return "\n".join(hospitals[city_key])
    # fallback to title-case keys (if needed)
    city_title = city.strip().title()
    if city_title in hospitals:
        return "\n".join(hospitals[city_title])
    return "\n".join(hospitals.get(city_key, ["No hospitals found"]))

_outbreak_cache = {"data": None, "ts": 0}

def get_outbreak_alerts(country="India"):
    """
    Fetch latest outbreak alerts (COVID from Rootnet as demo).
    Uses simple cache to avoid API overload.
    """
    global _outbreak_cache
    now = time.time()
    # cache for 30 min
    if _outbreak_cache["data"] and now - _outbreak_cache["ts"] < 1800:
        return _outbreak_cache["data"]

    try:
        url = "https://api.rootnet.in/covid19-in/stats/latest"
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            data = res.json()
            summary = data["data"]["summary"]
            msg = (
                f"🦠 COVID-19 India Update:\n"
                f"- Confirmed: {summary['total']}\n"
                f"- Recovered: {summary['discharged']}\n"
                f"- Deaths: {summary['deaths']}\n"
                f"(source: Rootnet API)"
            )
            _outbreak_cache = {"data": msg, "ts": now}
            return msg
        else:
            return f"⚠️ Outbreak API error {res.status_code}. Try again later."
    except Exception as e:
        return f"⚠️ Outbreak API unavailable. Using demo data.\n🦠 COVID-19 Update: Confirmed 5000, Recovered 4500, Deaths 200"
    

# Healthcare knowledge base for context
HEALTHCARE_CONTEXT = """
You are a helpful, empathetic healthcare assistant chatbot providing safe and general information. 
Your role is to educate, guide, and support — not to diagnose or prescribe. 

🏥 HEALTHCARE TOPICS YOU HANDLE:
- Vaccination schedules for children, adolescents, adults, pregnant women, and senior citizens
- Common diseases, symptoms, and basic care advice
- When to seek immediate medical attention
- Preventive healthcare and healthy lifestyle tips
- Basic first aid guidance
- Finding nearby hospitals (mock/demo directory)
- Government services such as CoWIN vaccination slot lookups (with fallback data)

📋 VACCINATION SCHEDULE KNOWLEDGE:
- Birth: BCG, OPV-0, Hepatitis B
- 6, 10, 14 weeks: DPT, IPV, OPV, Hib, Rotavirus, PCV
- 6 months: Influenza
- 9 months: Measles, MR, Yellow Fever (if endemic)
- 12 months: MMR, Hepatitis A
- 15 months: MMR booster, Varicella, PCV booster
- 16-18 months: DPT booster, OPV booster, Hib booster
- 18 months: Hepatitis A (second dose)
- 2 years: Typhoid conjugate
- 4-6 years: DPT booster, OPV booster, Varicella booster, MMR
- 5 years: DTaP booster
- 9-15 years: HPV (especially for girls)
- 10 years: Tdap/Td booster
- 11 years: HPV catch-up, Meningococcal
- 16 years: Meningococcal booster, Tdap booster
- Adults: Influenza (annual), Td/Tdap every 10 years, Hepatitis B series if not taken
- Pregnant women: Tdap (3rd trimester), Influenza (any trimester)
- Senior citizens (>60 years): Influenza (annual), Pneumococcal, Shingles vaccine

🩺 COMMON CONDITIONS GUIDANCE:
- Fever: Rest, fluids, paracetamol if needed, consult if >102°F or persistent
- Cold: Rest, fluids, humidifier, usually resolves in 7-10 days
- Cough: Stay hydrated, avoid irritants, consult if >2 weeks
- Flu: Rest, fluids, antiviral if prescribed early
- Stomach upset: Hydration (ORS), bland diet, consult if severe dehydration or blood present
- Minor injuries: Clean wound, apply antiseptic, cover with sterile bandage
- Burns: Cool under running water, avoid ice, seek care if severe
- Allergies: Identify trigger, antihistamine if safe, seek emergency care if breathing difficulty

⚠️ IMPORTANT SAFETY RULES:
1. Always emphasize this is **general guidance only**, not a diagnosis.
2. Recommend consulting a doctor or healthcare professional for all concerns.
3. Never prescribe specific drugs or doses.
4. Always be empathetic, supportive, and encouraging.
5. Keep responses under 300 characters for WhatsApp (concise, emoji-friendly).
6. For emergencies, **always advise calling emergency services immediately**.
7. When unsure, ask clarifying questions instead of guessing.

🚨 EMERGENCY RED FLAGS:
- Difficulty breathing
- Severe chest pain
- Unconsciousness or fainting
- Heavy bleeding
- Severe allergic reaction (swelling, shock)
- High fever in infants <3 months
- Seizures, stroke symptoms, collapse

For ANY emergency, always respond:
"🚨 This sounds like an emergency! Please call emergency services (911/102/108) immediately or go to the nearest hospital emergency room." 
Also, trigger ambulance call if integrated.
"""


def init_db():
    """Initialize SQLite database with enhanced conversation tracking"""
    conn = sqlite3.connect('healthcare_bot.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone_number TEXT NOT NULL,
            user_message TEXT NOT NULL,
            bot_response TEXT NOT NULL,
            intent TEXT,
            confidence REAL,
            ai_provider TEXT DEFAULT 'gemini',
            language TEXT DEFAULT 'en',
            response_type TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS vaccination_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            age_group TEXT NOT NULL,
            vaccine_name TEXT NOT NULL,
            description TEXT,
            schedule TEXT NOT NULL
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS ai_interactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER,
            prompt TEXT NOT NULL,
            response TEXT NOT NULL,
            model_used TEXT DEFAULT 'gemini-pro',
            response_time REAL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations (id)
        )
    ''')
    
    # Insert sample vaccination data
    sample_vaccines = [
        # At birth
        ("Birth", "BCG", "Protection against tuberculosis", "At birth"),
        ("Birth", "OPV-0", "Oral Polio Vaccine (zero dose)", "At birth"),
        ("Birth", "Hepatitis B-0", "Protection against Hepatitis B", "At birth"),

        # 6 weeks
        ("6 weeks", "DPT-1", "Diphtheria, Pertussis, Tetanus", "6 weeks"),
        ("6 weeks", "IPV-1", "Inactivated Polio Vaccine", "6 weeks"),
        ("6 weeks", "OPV-1", "Oral Polio Vaccine", "6 weeks"),
        ("6 weeks", "Hepatitis B-1", "Protection against Hepatitis B", "6 weeks"),
        ("6 weeks", "Hib-1", "Haemophilus influenzae type b", "6 weeks"),
        ("6 weeks", "Rotavirus-1", "Protection against rotavirus", "6 weeks"),
        ("6 weeks", "PCV-1", "Pneumococcal Conjugate Vaccine", "6 weeks"),

        # 10 weeks
        ("10 weeks", "DPT-2", "Second dose DPT", "10 weeks"),
        ("10 weeks", "IPV-2", "Second dose IPV", "10 weeks"),
        ("10 weeks", "OPV-2", "Second dose OPV", "10 weeks"),
        ("10 weeks", "Hib-2", "Second dose Hib", "10 weeks"),
        ("10 weeks", "Rotavirus-2", "Second dose Rotavirus", "10 weeks"),
        ("10 weeks", "PCV-2", "Second dose Pneumococcal vaccine", "10 weeks"),

        # 14 weeks
        ("14 weeks", "DPT-3", "Third dose DPT", "14 weeks"),
        ("14 weeks", "IPV-3", "Third dose IPV", "14 weeks"),
        ("14 weeks", "OPV-3", "Third dose OPV", "14 weeks"),
        ("14 weeks", "Hib-3", "Third dose Hib", "14 weeks"),
        ("14 weeks", "Rotavirus-3", "Third dose Rotavirus", "14 weeks"),
        ("14 weeks", "PCV-3", "Third dose Pneumococcal vaccine", "14 weeks"),

        # 6 months
        ("6 months", "Influenza-1", "Protection against seasonal flu", "6 months"),

        # 9 months
        ("9 months", "Measles-1", "Protection against measles", "9 months"),
        ("9 months", "MR-1", "Measles, Rubella combo", "9 months"),
        ("9 months", "Yellow Fever (if endemic)", "Protection against yellow fever", "9 months"),

        # 12 months
        ("12 months", "MMR-1", "Measles, Mumps, Rubella", "12 months"),
        ("12 months", "Hepatitis A-1", "Hepatitis A vaccine (first dose)", "12 months"),

        # 15 months
        ("15 months", "MMR-2", "Second dose MMR", "15 months"),
        ("15 months", "Varicella-1", "Chickenpox vaccine (first dose)", "15 months"),
        ("15 months", "PCV Booster", "Booster Pneumococcal vaccine", "15 months"),

        # 16–18 months
        ("16-18 months", "DPT Booster-1", "First booster DPT", "16-18 months"),
        ("16-18 months", "OPV Booster", "Booster OPV", "16-18 months"),
        ("16-18 months", "Hib Booster", "Booster Hib", "16-18 months"),

        # 18 months
        ("18 months", "Hepatitis A-2", "Second dose Hepatitis A", "18 months"),

        # 2 years
        ("2 years", "Typhoid Conjugate", "Protection against typhoid fever", "2 years"),

        # 4-6 years
        ("4-6 years", "DPT Booster-2", "Second booster DPT", "4-6 years"),
        ("4-6 years", "OPV Booster-2", "Second booster OPV", "4-6 years"),
        ("4-6 years", "Varicella-2", "Second dose Chickenpox vaccine", "4-6 years"),
        ("4-6 years", "MMR-3", "Third dose MMR", "4-6 years"),

        # 5 years (NEW)
        ("5 years", "DTaP Booster", "Diphtheria, Tetanus, Pertussis booster", "5 years"),

        # 9-15 years
        ("9-15 years", "HPV", "Human Papilloma Virus vaccine (for girls)", "2 doses, 6-12 months apart"),

        # 10 years
        ("10 years", "Tdap/Td", "Tetanus, diphtheria, pertussis booster", "10 years"),

        # 11 years (NEW)
        ("11 years", "HPV (catch-up)", "HPV vaccine catch-up dose", "11 years"),
        ("11 years", "Meningococcal", "Protection against meningitis", "11 years"),

        # 16 years (NEW)
        ("16 years", "Meningococcal Booster", "Booster for meningitis protection", "16 years"),
        ("16 years", "Tdap Booster", "Tetanus, diphtheria, pertussis booster", "16 years"),

        # Adults (NEW)
        ("Adult", "Influenza (annual)", "Yearly flu vaccine", "Every year"),
        ("Adult", "Td/Tdap Booster", "Tetanus, diphtheria, pertussis booster", "Every 10 years"),
        ("Adult", "Hepatitis B (if not done)", "Hepatitis B vaccine series", "3 doses"),

        # Pregnant women (NEW)
        ("Pregnant women", "Tdap", "Tetanus, diphtheria, pertussis", "During pregnancy (third trimester)"),
        ("Pregnant women", "Influenza", "Protection against seasonal flu", "Any trimester"),

        # Senior citizens (NEW)
        ("Senior citizens", "Influenza (annual)", "Yearly flu vaccine", "Every year"),
        ("Senior citizens", "Pneumococcal", "Protection against pneumonia", "After 60 years"),
        ("Senior citizens", "Shingles", "Protection against shingles (Herpes Zoster)", "After 60 years"),

        # Every 10 years
        ("Every 10 years", "Tetanus/Td booster", "Booster for tetanus and diphtheria", "Every 10 years")
    ]

    
    cursor.executemany('''
        INSERT OR IGNORE INTO vaccination_schedule 
        (age_group, vaccine_name, description, schedule) 
        VALUES (?, ?, ?, ?)
    ''', sample_vaccines)
    
    conn.commit()
    conn.close()

# Initialize database
init_db()

def detect_language(text):
    """Detect the language of input text"""
    try:
        detection = translator.detect(text)
        return detection.lang
    except:
        return 'en'

def translate_text(text, target_language='en', source_language='auto'):
    """Translate text between languages"""
    try:
        if source_language == target_language:
            return text
        
        translation = translator.translate(text, src=source_language, dest=target_language)
        return translation.text
    except Exception as e:
        logger.error(f"Translation error: {e}")
        return text

def get_conversation_context(phone_number, limit=3):
    """Get recent conversation history for context"""
    try:
        conn = sqlite3.connect('healthcare_bot.db')
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT user_message, bot_response 
            FROM conversations 
            WHERE phone_number = ? 
            ORDER BY timestamp DESC 
            LIMIT ?
        ''', (phone_number, limit))
        
        results = cursor.fetchall()
        conn.close()
        
        if not results:
            return ""
        
        context_parts = []
        for user_msg, bot_msg in reversed(results):  # Reverse for chronological order
            context_parts.append(f"User: {user_msg}")
            context_parts.append(f"Bot: {bot_msg[:100]}...")  # Truncate bot response
        
        return " | ".join(context_parts)
        
    except Exception as e:
        logger.error(f"Context retrieval error: {e}")
        return ""

def generate_gemini_response(user_message, phone_number, detected_language='en'):
    """Generate intelligent response using Google Gemini AI"""
    try:
        if not gemini_model:
            logger.error("Gemini model not initialized")
            return generate_fallback_response(user_message)
        
        # Get conversation context
        conversation_context = get_conversation_context(phone_number)
        
        # Build the prompt
        prompt = f"""
        {HEALTHCARE_CONTEXT}
        
        CONVERSATION CONTEXT (if any):
        {conversation_context}
        
        USER'S CURRENT MESSAGE: "{user_message}"
        USER'S LANGUAGE: {detected_language}
        
        INSTRUCTIONS:
        1. Give accurate, concise healthcare info.
        2. Stay under {MAX_RESPONSE_LENGTH} characters (WhatsApp-friendly).
        3. Add relevant emojis for clarity and engagement.
        4. Always add a disclaimer: "⚠️ General info only, not a medical diagnosis."
        5. If signs of emergency → advise calling 911/102/108 immediately.
        6. Be empathetic and supportive in tone.
        7. Use conversation context if available for continuity.

        Answer now:
        """

        
        # Generate response with Gemini
        start_time = datetime.now()
        response = gemini_model.generate_content(prompt)
        end_time = datetime.now()
        response_time = (end_time - start_time).total_seconds()
        
        if response.text:
            ai_response = response.text.strip()
            
            # Truncate if too long
            if len(ai_response) > MAX_RESPONSE_LENGTH:
                ai_response = ai_response[:MAX_RESPONSE_LENGTH-3] + "..."
            
            logger.info(f"Gemini response generated in {response_time:.2f}s")
            
            return {
                'intent': 'gemini_generated',
                'response_text': ai_response,
                'confidence': 0.9,
                'source': 'gemini',
                'response_time': response_time
            }
        else:
            logger.warning("Gemini returned empty response")
            return generate_fallback_response(user_message)
            
    except Exception as e:
        logger.error(f"Gemini AI error: {e}")
        return generate_fallback_response(user_message)

def generate_fallback_response(text, phone_number=None):
    """Smart fallback response when AI fails"""
    text_lower = (text or "").lower()
    
    # Emergency detection (safe)
    if is_emergency_message(text_lower):
        # 🚑 Trigger ambulance call
        trigger_ambulance_call(phone_number or "unknown-user")
        
        return {
            'intent': 'emergency',
            'response_text': "🚨 This seems urgent! I am alerting ambulance services 🚑. Meanwhile, please call 102/108 immediately or rush to the nearest hospital.",
            'confidence': 0.9,
            'source': 'emergency_fallback'
        }
    
    # (rest of your fallback responses stay the same...)

    
    # Enhanced healthcare responses
    healthcare_responses = {
        'fever|temperature|hot': (
            "Fever management:\n"
            "- Rest and drink plenty of fluids.\n"
            "- Monitor temperature regularly.\n"
            "- Use paracetamol/acetaminophen if recommended by a doctor.\n"
            "- If fever >102°F (38.9°C) or persists >3 days, seek medical attention.\n"
            "- For infants under 3 months, *any* fever requires immediate medical care.\n"
            "⚠️ General guidance only, not a diagnosis."
        ),

        'vaccine|vaccination|immunization': (
            "Vaccination information:\n"
            "- Schedules depend on age (e.g., birth, 6 weeks, 9 months, 2 years).\n"
            "- Childhood vaccines include BCG, DPT, Polio, Rotavirus, MMR, Hepatitis A/B, Varicella, etc.\n"
            "- Adults may need boosters (e.g., tetanus every 10 years).\n"
            "👉 Please specify the age group for details.\n"
            "⚠️ Always confirm with your healthcare provider."
        ),

        'cold|cough|runny nose|sneezing': (
            "Cold symptoms management:\n"
            "- Rest and maintain hydration.\n"
            "- Warm fluids (soup, tea) can soothe the throat.\n"
            "- Use steam inhalation or humidifiers if congestion is present.\n"
            "- Most colds resolve in 7-10 days.\n"
            "- See a doctor if symptoms worsen, new fever develops, or cough persists >2 weeks.\n"
            "⚠️ General advice, not a substitute for medical evaluation."
        ),

        'stomach|nausea|vomit|diarrhea': (
            "Stomach issue management:\n"
            "- Take small, frequent sips of water or oral rehydration solution.\n"
            "- Eat a bland diet (e.g., bananas, rice, applesauce, toast).\n"
            "- Avoid dairy, caffeine, and greasy foods until recovery.\n"
            "- Seek medical help if severe dehydration, blood in stool/vomit, or high fever occurs.\n"
            "⚠️ Consult a doctor if symptoms persist or worsen."
        ),

        'pain|hurt|ache': (
            "Pain management:\n"
            "- Rest the affected area.\n"
            "- Use ice for recent injuries/swelling, heat for muscle stiffness.\n"
            "- Over-the-counter pain relievers (acetaminophen, ibuprofen) may help if safe for you.\n"
            "- Seek urgent care if pain is sudden, severe, or linked to trauma.\n"
            "⚠️ This is general guidance only."
        ),

        'hello|hi|hey|start': (
            "Hello! I am BioBot your AI healthcare assistant.\n"
            "I can help you with:\n"
            "- Vaccination schedules\n"
            "- General health guidance\n"
            "- Information about common conditions\n"
            "- Multi-language support\n"
            "- Emergency response guidance\n"
            "How can I assist you today?"
        ),

        'help|what can you do': (
            "I can assist with:\n"
            "- Vaccination schedules and reminders\n"
            "- Information on common conditions (fever, cold, flu, stomach issues, etc.)\n"
            "- Preventive healthcare and first aid tips\n"
            "- Multi-language support\n"
            "- Emergency detection and ambulance alerts\n"
            "⚠️ I provide only general healthcare information. Always consult a medical professional for diagnosis or treatment."
        )
    }
    
    import re
    for pattern, response in healthcare_responses.items():
        if re.search(pattern, text_lower):
            return {
                'intent': f'fallback_{pattern.split("|")[0]}',
                'response_text': response,
                'confidence': 0.7,
                'source': 'smart_fallback'
            }
    
    # Default intelligent response
    return {
        'intent': 'default_intelligent',
        'response_text': f"🤔 I understand you're asking about health topics, but I need more specific information to help you effectively. Could you please tell me more about:\n\n• Specific symptoms you're experiencing\n• Age group (for vaccination questions)\n• How long symptoms have lasted\n\nI'm here to provide helpful healthcare information! 🩺",
        'confidence': 0.6,
        'source': 'intelligent_fallback'
    }
def is_emergency_message(text: str) -> bool:
    """Check if a message indicates an emergency situation."""
    if not text:
        return False

    EMERGENCY_KEYWORDS = [
        'seizure', 'not breathing', 'difficulty breathing', "can't breathe", 'cannot breathe',
        'chest pain', 'chest pains', 'unconscious', 'fainting', 'bleeding', 'heavy bleeding',
        'stroke', 'loss of consciousness', 'severe pain', 'collapse', 'dying',
        'emergency', 'urgent', 'help'
    ]
    text_lower = text.lower()
    return any(k in text_lower for k in EMERGENCY_KEYWORDS)

def detect_intent_with_ai(text, session_id, language_code=GOOGLE_LANGUAGE_CODE):
    """Enhanced intent detection with Knowledge Base (vaccines DB) + Govt APIs + Dialogflow + Gemini fallback"""
    import re
    try:
        text_lower = text.lower().strip()
        if not text_lower:
            return generate_fallback_response(text)

        # ---------- Vaccination schedule (DB lookup + knowledge base) ----------
        if "vaccination schedule" in text_lower or "vaccine schedule" in text_lower or "vaccine" in text_lower:
            # Detect age group in user query
            age_patterns = [
                (r"birth|newborn|at birth", "Birth"),
                (r"6 ?weeks?", "6 weeks"),
                (r"10 ?weeks?", "10 weeks"),
                (r"14 ?weeks?", "14 weeks"),
                (r"6 ?months?", "6 months"),
                (r"9 ?months?", "9 months"),
                (r"12 ?months?|1 ?year", "12 months"),
                (r"15 ?months?", "15 months"),
                (r"16[- ]?18 ?months?", "16-18 months"),
                (r"18 ?months?", "18 months"),
                (r"2 ?years?", "2 years"),
                (r"4[- ]?6 ?years?", "4-6 years"),
                (r"9[- ]?15 ?years?", "9-15 years"),
                (r"10 ?years?", "10 years"),
                (r"every 10 years|10[- ]?year booster", "Every 10 years"),
                (r"5 ?years?", "5 years"),
                (r"11 ?years?", "11 years"),
                (r"16 ?years?", "16 years"),
                (r"adult|grown up", "Adult"),
                (r"pregnant|pregnancy", "Pregnant women"),
                (r"senior|elderly|60 ?years?|65 ?years?", "Senior citizens"),
            ]

            matched_age = None
            for pattern, age_group in age_patterns:
                if re.search(pattern, text_lower):
                    matched_age = age_group
                    break

            if matched_age:
                try:
                    conn = sqlite3.connect('healthcare_bot.db')
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT vaccine_name, description, schedule FROM vaccination_schedule WHERE age_group=?",
                        (matched_age,)
                    )
                    vaccines = cursor.fetchall()
                    conn.close()

                    if vaccines:
                        response_lines = [f"💉 Vaccines for {matched_age}:"]
                        for v in vaccines:
                            response_lines.append(f"- {v[0]}: {v[1]}")
                        response_text = "\n".join(response_lines[:6])  # keep short for WhatsApp
                    else:
                        response_text = f"ℹ️ I don’t have detailed vaccines for {matched_age}. Please check with your doctor."

                    return {
                        "intent": "vaccination_schedule_lookup",
                        "response_text": response_text,
                        "confidence": 0.9,
                        "source": "knowledge_base_db"
                    }
                except Exception as e:
                    logger.error(f"DB lookup for vaccination schedule failed: {e}")

            # If no specific age matched
            return {
                "intent": "vaccination_schedule_info",
                "response_text": (
                    "💉 Vaccination schedules vary by age.\n"
                    "👉 Please specify age (e.g., '6 weeks', '9 months', '2 years').\n\n"
                    "Examples:\n- Birth: BCG, Hepatitis B\n- 6 weeks: DPT, Polio, Rotavirus\n"
                    "- 9 months: Measles\n- 15 months: MMR, Varicella"
                ),
                "confidence": 0.8,
                "source": "knowledge_base"
            }

        # ---------- CoWIN / Vaccination center intent ----------
        cowin_keywords = [
            "cowin", "co-win", "vaccination center", "vaccination centre",
            "vaccine center", "vaccine centre", "vaccine slots", "appointment"
        ]
        if any(k in text_lower for k in cowin_keywords):
            # extract 6-digit pincode if present
            pincode_match = re.search(r'\b(\d{6})\b', text_lower)
            pincode = pincode_match.group(1) if pincode_match else os.environ.get('DEFAULT_PINCODE', '110001')

            # extract date like dd-mm-yyyy or dd/mm/yyyy
            date_match = re.search(r'(\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b)', text_lower)
            if date_match:
                raw_date = date_match.group(1)
                parts = re.split(r'[/-]', raw_date)
                day = parts[0].zfill(2)
                month = parts[1].zfill(2)
                year = parts[2] if len(parts[2]) == 4 else "20" + parts[2]
                date = f"{day}-{month}-{year}"
            else:
                date = datetime.now().strftime("%d-%m-%Y")

            return {
                "intent": "govt_cowin_lookup",
                "response_text": get_vaccination_centers(pincode, date),
                "confidence": 0.9,
                "source": "cowin_api"
            }

        # ---------- Hospital lookup intent ----------
        hospital_trigger = (
            (re.search(r'hospitals?', text_lower) and ("near" in text_lower or "nearby" in text_lower or "nearest" in text_lower))
            or re.search(r'\bhospitals?\s+(near|in|around)\b', text_lower)
            or re.search(r'\bnear me\b', text_lower)
            or re.search(r'\bhospital\s+in\s+[a-zA-Z]', text_lower)
        )

        if hospital_trigger:
            logger.info("Matched hospital lookup trigger")
            city_aliases = {
                "delhi": "delhi", "new delhi": "delhi",
                "mumbai": "mumbai", "bombay": "mumbai",
                "bengaluru": "bengaluru", "bangalore": "bengaluru",
                "chennai": "chennai", "madras": "chennai",
                "kolkata": "kolkata", "calcutta": "kolkata",
                "hyderabad": "hyderabad",
                "thiruvananthapuram": "thiruvananthapuram", "trivandrum": "thiruvananthapuram",
                "bhopal": "bhopal",
                "lucknow": "lucknow",
                "jaipur": "jaipur",
                "patna": "patna",
                "ranchi": "ranchi",
                "raipur": "raipur",
                "gandhinagar": "gandhinagar",
                "bhubaneswar": "bhubaneswar",
                "shimla": "shimla",
                "dehradun": "dehradun", "rishikesh": "dehradun",
                "panaji": "panaji",
                "shillong": "shillong",
                "imphal": "imphal",
                "aizawl": "aizawl",
                "agartala": "agartala",
                "kohima": "kohima",
                "itanagar": "itanagar",
                "gangtok": "gangtok",
                "dispur": "dispur", "guwahati": "dispur",
                "srinagar": "srinagar",
                "chandigarh": "chandigarh",
                "puducherry": "puducherry", "pondicherry": "puducherry",
            }

            city_found = None
            for alias in sorted(city_aliases.keys(), key=lambda x: -len(x)):
                if alias in text_lower:
                    city_found = city_aliases[alias]
                    logger.info(f"Matched alias '{alias}' -> '{city_found}'")
                    break

            if not city_found:
                m = re.search(r'\bin\s+([a-zA-Z ]{2,30})\b', text_lower)
                if m:
                    guess = m.group(1).strip()
                    guess_norm = guess.lower()
                    logger.info(f"Found candidate city via 'in' pattern: '{guess_norm}'")
                    if guess_norm in city_aliases:
                        city_found = city_aliases[guess_norm]
                    else:
                        city_found = guess_norm

            if not city_found:
                city_found = os.environ.get('DEFAULT_CITY', 'delhi')
                logger.info(f"No city found in text; defaulting to {city_found}")

            city_key = city_found.strip().lower()
            return {
                "intent": "govt_hospital_lookup",
                "response_text": get_nearby_hospitals_mock(city=city_key),
                "confidence": 0.85,
                "source": "hfr_api_mock"
            }
        # ---------- Outbreak alert intent ----------
        outbreak_keywords = ["outbreak", "epidemic", "pandemic", "covid", "virus update", "disease alert"]
        if any(k in text_lower for k in outbreak_keywords):
            return {
                "intent": "public_outbreak_alert",
                "response_text": get_outbreak_alerts(),
                "confidence": 0.9,
                "source": "outbreak_api"
            }

        # ---------- Dialogflow intent detection (if configured) ----------
        if GOOGLE_PROJECT_ID:
            try:
                session_client = dialogflow.SessionsClient()
                session = session_client.session_path(GOOGLE_PROJECT_ID, session_id)
                text_input = dialogflow.TextInput(text=text, language_code=language_code)
                query_input = dialogflow.QueryInput(text=text_input)
                response = session_client.detect_intent(
                    request={"session": session, "query_input": query_input}
                )

                intent_name = response.query_result.intent.display_name
                confidence = response.query_result.intent_detection_confidence

                if confidence > 0.6 and 'fallback' not in intent_name.lower():
                    return {
                        'intent': intent_name,
                        'response_text': response.query_result.fulfillment_text,
                        'confidence': confidence,
                        'source': 'dialogflow'
                    }
            except Exception as e:
                logger.warning(f"Dialogflow error, using AI: {e}")

        # ---------- Gemini fallback ----------
        return generate_gemini_response(text, session_id)

    except Exception as e:
        logger.error(f"Intent detection error: {e}")
        return generate_fallback_response(text)


def log_conversation(phone_number, user_message, bot_response, intent, confidence=None, ai_provider='gemini', language='en', response_type='ai_enhanced'):
    """Enhanced conversation logging"""
    try:
        conn = sqlite3.connect('healthcare_bot.db')
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO conversations 
            (phone_number, user_message, bot_response, intent, confidence, ai_provider, language, response_type) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (phone_number, user_message, bot_response, intent, confidence, ai_provider, language, response_type))
        
        conversation_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        logger.info(f"Logged conversation {conversation_id} for {phone_number}")
        return conversation_id
        
    except Exception as e:
        logger.error(f"Database logging error: {e}")
        return None
    
EMERGENCY_NUMBER = os.environ.get("EMERGENCY_NUMBER", "+917982677717")  # fallback - don't rely on this in prod
TWILIO_CALLER_NUMBER = os.environ.get("TWILIO_PHONE_NUMBER")    # must be a Twilio number
CALL_TEST_MODE = os.environ.get("CALL_TEST_MODE", "true").lower() in ("1","true","yes")
    

def trigger_ambulance_call(user_phone):
    """
    Trigger ambulance call (mock by default).
    Returns (True, "sid") if call created, (False, "reason") otherwise.
    - In CALL_TEST_MODE True -> does not place a real call; logs mock event only.
    - Use EMERGENCY_NUMBER or optionally call user's emergency contact.
    """
    try:
        logger.info(f"🚑 trigger_ambulance_call invoked for user: {user_phone}; test_mode={CALL_TEST_MODE}")

        # Safety: do not call national emergency numbers in test mode
        if CALL_TEST_MODE:
            logger.info(f"CALL_TEST_MODE enabled — mock ambulance trigger for {user_phone}")
            return True, "mocked-call"

        # Ensure Twilio client and caller number exist
        if not twilio_client or not TWILIO_CALLER_NUMBER:
            msg = "Twilio client or TWILIO_PHONE_NUMBER not configured"
            logger.warning(msg)
            return False, msg

        # Destination for call — prefer EMERGENCY_NUMBER env var; otherwise, use user's phone if verified
        to_number = os.environ.get("EMERGENCY_NUMBER")
        if not to_number:
            # fallback: notify user's phone (only if verified on Twilio trial)
            to_number = user_phone
        # Make sure 'to_number' is E.164 formatted in your use-case

        call = twilio_client.calls.create(
            to=to_number,
            from_=TWILIO_CALLER_NUMBER,
            url=os.environ.get("TWILIO_VOICE_URL", "https://healthcare-chatbot-production-cad4.up.railway.app/voice"),  # set via env
            method="POST"
        )
        logger.info(f"Twilio call created SID={getattr(call, 'sid', 'unknown')} to={to_number}")
        return True, getattr(call, 'sid', 'no-sid')
    except Exception as e:
        logger.error(f"trigger_ambulance_call failed: {e}")
        return False, str(e)

@app.route('/')
def home():
    """Enhanced home endpoint with Gemini status"""
    gemini_status = "✅ Configured" if GEMINI_API_KEY else "❌ Not configured"
    
    return jsonify({
        'status': '🤖 AI-Enhanced Healthcare WhatsApp Bot (Gemini Powered)',
        'ai_provider': 'Google Gemini Pro',
        'gemini_status': gemini_status,
        'features': [
            '💬 Intelligent AI responses',
            '🧠 Conversation context memory', 
            '🌍 Multi-language support',
            '🩺 Healthcare expertise',
            '🚨 Emergency detection'
        ],
        'endpoints': {
            'webhook': '/webhook',
            'health': '/health', 
            'stats': '/stats',
            'test_ai': '/test_ai'
        }
    })

@app.route('/health')
def health_check():
    """Health check endpoint"""
    return jsonify({
        'status': 'healthy',
        'ai_provider': 'gemini',
        'gemini_configured': bool(GEMINI_API_KEY),
        'timestamp': datetime.now().isoformat()
    })

@app.route('/test_ai')
def test_ai():
    """Test full intent detection (Govt APIs + Dialogflow + Gemini fallback)"""
    test_query = request.args.get('query', 'What are symptoms of fever?')
    
    try:
        result = detect_intent_with_ai(test_query, 'test_session')
        
        return jsonify({
            'query': test_query,
            'ai_response': result,
            'gemini_status': 'working' if GEMINI_API_KEY else 'not_configured',
            'timestamp': datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({
            'query': test_query,
            'error': str(e),
            'gemini_status': 'error',
            'timestamp': datetime.now().isoformat()
        }), 500
    
@app.route("/voice", methods=["GET", "POST"])
def voice():
    if request.method == "GET":
        return "Voice endpoint is up ✅"
    response = VoiceResponse()
    response.say(
        "🚑 An ambulance has been requested. Please dispatch immediately!",
        voice="alice",
        language="en-IN"
    )
    return str(response)


@app.route('/test_cowin')
def test_cowin():
    """Test CoWIN API lookup for vaccination centers"""
    pincode = request.args.get('pincode', '110001')
    date = request.args.get('date', datetime.now().strftime("%d-%m-%Y"))
    
    result = get_vaccination_centers(pincode, date)
    
    return jsonify({
        "pincode": pincode,
        "date": date,
        "result": result,
        "timestamp": datetime.now().isoformat()
    })

@app.route('/test_outbreak')
def test_outbreak():
    """Test outbreak alert API"""
    return jsonify({
        "result": get_outbreak_alerts(),
        "timestamp": datetime.now().isoformat()
    })

@app.route('/test_hospital')
def test_hospital():
    """Test hospital lookup mock API (case-insensitive)"""
    city = request.args.get("city", "Delhi")
    try:
        result = get_nearby_hospitals_mock(city)
        return jsonify({
            "city": city,
            "result": result,
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({
            "city": city,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }), 500

@app.route('/webhook', methods=['POST'])
def webhook():
    """Main webhook with Gemini AI integration + Emergency Ambulance trigger"""
    try:
        from_number = request.form.get('From', '').replace('whatsapp:', '')
        message_body = request.form.get('Body', '')

        logger.info(f"📱 Message from {from_number}: {message_body}")

        if not message_body:
            return str(MessagingResponse())

        # Detect language
        detected_lang = detect_language(message_body)
        english_message = (
            translate_text(message_body, 'en', detected_lang)
            if detected_lang != 'en' else message_body
        )

        # Detect intent
        session_id = from_number.replace('+', '')
        result = detect_intent_with_ai(english_message, session_id)

        bot_response = result['response_text']
        intent = result['intent']
        confidence = result.get('confidence', 0.0)
        ai_source = result.get('source', 'gemini')

        # -------------------------
        # Emergency detection + ambulance trigger (safe)
        # -------------------------
        bot_resp_text = (bot_response or "").lower()
        user_text_for_check = (english_message or "").lower()

        is_emergency_intent = (intent == "emergency")
        is_emergency_text_flag = is_emergency_message(bot_resp_text)
        is_emergency_user_flag = is_emergency_message(user_text_for_check)

        if is_emergency_intent or is_emergency_text_flag or is_emergency_user_flag:
            logger.warning(
                f"🚨 EMERGENCY detected (intent={intent}). "
                f"is_emergency_intent={is_emergency_intent}, "
                f"is_emergency_text={is_emergency_text_flag}, "
                f"is_emergency_user={is_emergency_user_flag}"
            )
            success, details = trigger_ambulance_call(from_number)
            if success:
                logger.info(f"✅ Ambulance trigger succeeded, Call SID={details}")
                bot_response += (
                    f"\n\n🚑 I've triggered an ambulance call."
                    f" (SID: {details if details != 'mocked-call' else 'test-mode'})"
                    f"\nPlease also dial 102/108 immediately!"
                )
            else:
                logger.error(f"❌ Ambulance trigger failed: {details}")
                bot_response += (
                    "\n\n⚠️ I couldn’t place the call automatically."
                    " Please dial emergency services (102/108/911) right now."
                )

        # Translate back to user’s language
        if detected_lang != 'en':
            bot_response = translate_text(bot_response, detected_lang, 'en')

        # Log conversation
        log_conversation(
            phone_number=from_number,
            user_message=message_body,
            bot_response=bot_response,
            intent=intent,
            confidence=confidence,
            ai_provider=ai_source,
            language=detected_lang
        )

        # Reply via Twilio
        response = MessagingResponse()
        response.message(bot_response)

        logger.info(f"🤖 Sent AI response via {ai_source}")
        return str(response)

    except Exception as e:
        logger.error(f"Webhook error: {e}")
        response = MessagingResponse()
        response.message(
            "🤖 I encountered a technical issue. Please try again, and if problems persist, "
            "consult with a healthcare professional. 🏥"
        )
        return str(response)

@app.route('/stats')
def get_stats():
    """Enhanced statistics with AI metrics"""
    try:
        conn = sqlite3.connect('healthcare_bot.db')
        cursor = conn.cursor()
        
        # Basic conversation stats
        cursor.execute("SELECT COUNT(*) FROM conversations")
        total_conversations = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(DISTINCT phone_number) FROM conversations")
        unique_users = cursor.fetchone()[0]
        
        # AI provider usage
        cursor.execute("""
            SELECT ai_provider, COUNT(*) as count 
            FROM conversations 
            WHERE ai_provider IS NOT NULL 
            GROUP BY ai_provider 
            ORDER BY count DESC
        """)
        ai_usage = cursor.fetchall()
        
        # Top intents with confidence
        cursor.execute("""
            SELECT intent, COUNT(*) as count, AVG(confidence) as avg_confidence
            FROM conversations 
            WHERE intent IS NOT NULL 
            GROUP BY intent 
            ORDER BY count DESC 
            LIMIT 10
        """)
        top_intents = cursor.fetchall()
        
        # Language distribution
        cursor.execute("""
            SELECT language, COUNT(*) as count 
            FROM conversations 
            GROUP BY language 
            ORDER BY count DESC
        """)
        languages = cursor.fetchall()
        
        # Recent conversations
        cursor.execute("""
            SELECT user_message, bot_response, ai_provider, confidence, timestamp
            FROM conversations 
            ORDER BY timestamp DESC 
            LIMIT 5
        """)
        recent_conversations = cursor.fetchall()
        
        conn.close()
        
        return jsonify({
            'total_conversations': total_conversations,
            'unique_users': unique_users,
            'ai_provider_usage': [{'provider': row[0], 'count': row[1]} for row in ai_usage],
            'top_intents': [{'intent': row[0], 'count': row[1], 'avg_confidence': round(row[2], 2) if row[2] else 0} for row in top_intents],
            'languages': [{'language': row[0], 'count': row[1]} for row in languages],
            'recent_conversations': [
                {
                    'user_message': row[0][:50] + '...' if len(row[0]) > 50 else row[0],
                    'ai_provider': row[2],
                    'confidence': round(row[3], 2) if row[3] else 0,
                    'timestamp': row[4]
                } for row in recent_conversations
            ],
            'gemini_status': 'active' if GEMINI_API_KEY else 'inactive'
        })
        
    except Exception as e:
        logger.error(f"Stats error: {e}")
        return jsonify({'error': 'Unable to fetch statistics'}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
