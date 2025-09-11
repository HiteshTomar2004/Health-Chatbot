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

# Healthcare knowledge base for context
HEALTHCARE_CONTEXT = """
You are a helpful healthcare assistant chatbot providing information about:

🏥 HEALTHCARE TOPICS:
- Vaccination schedules for children and adults
- Common diseases, symptoms, and general care advice
- When to seek immediate medical attention
- Preventive healthcare measures
- Basic first aid guidance

📋 VACCINATION SCHEDULE KNOWLEDGE:
Birth: BCG (tuberculosis), Hepatitis B
6 weeks: DPT (Diphtheria/Pertussis/Tetanus), Polio (OPV), Rotavirus
10 weeks: DPT, Polio (OPV), Rotavirus (2nd dose)
14 weeks: DPT, Polio (OPV), Rotavirus (3rd dose)
6 months: Hepatitis B (2nd dose)
9 months: Measles vaccine
12 months: MMR (Measles/Mumps/Rubella)
15 months: Measles booster, MMR, Varicella
16-24 months: DPT booster

🩺 COMMON CONDITIONS GUIDANCE:
- Fever: Rest, fluids, monitor temperature. See doctor if >102°F or persistent
- Cold: Rest, fluids, usually resolves in 7-10 days
- Cough: Stay hydrated, avoid irritants, see doctor if persistent >2 weeks
- Flu: Rest, fluids, antiviral if prescribed early
- Stomach issues: Stay hydrated, bland diet, seek care if severe

⚠️ IMPORTANT GUIDELINES:
1. Always emphasize this is general information only
2. Recommend consulting healthcare professionals for medical concerns
3. Never provide specific medical diagnoses
4. Be empathetic and supportive
5. Keep responses under 300 characters for WhatsApp
6. For emergencies, advise calling emergency services immediately
7. Include relevant emojis to make responses engaging

🚨 EMERGENCY INDICATORS:
- Difficulty breathing
- Severe chest pain
- Unconsciousness
- Heavy bleeding
- Severe allergic reactions
- High fever in infants <3 months

For any emergency situation, immediately advise: "🚨 This sounds like an emergency! Call emergency services (911/102/108) immediately or go to the nearest hospital emergency room."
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
        ("Birth", "BCG", "Protection against tuberculosis", "At birth"),
        ("Birth", "Hepatitis B", "Protection against Hepatitis B", "At birth"),
        ("6 weeks", "DPT", "Diphtheria, Pertussis, Tetanus", "6, 10, 14 weeks"),
        ("6 weeks", "Polio (OPV)", "Oral Polio Vaccine", "6, 10, 14 weeks"),
        ("6 weeks", "Rotavirus", "Protection against rotavirus", "6, 10, 14 weeks"),
        ("9 months", "Measles", "Protection against measles", "9-12 months"),
        ("12 months", "MMR", "Measles, Mumps, Rubella", "12-15 months"),
        ("16-24 months", "DPT Booster", "Booster dose", "16-24 months")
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
        1. Provide a helpful, accurate healthcare response
        2. Keep response under {MAX_RESPONSE_LENGTH} characters
        3. Use appropriate emojis to make it engaging
        4. Always include healthcare disclaimers
        5. If this seems like an emergency, prioritize emergency advice
        6. Be empathetic and supportive in tone
        7. If user is asking follow-up questions, reference the conversation context
        
        Respond now:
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
    text_lower = text.lower()
    
    # Emergency detection
    emergency_keywords = ['emergency', 'urgent', 'help', 'pain', 'bleeding', 'unconscious', 'breathe', 'chest pain', 'severe']
    if any(keyword in text_lower for keyword in emergency_keywords):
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
        'fever|temperature|hot': "🤒 For fever management: Rest, stay hydrated, monitor temperature. If fever is >102°F (38.9°C) or persists >3 days, consult a doctor. For infants under 3 months, any fever requires immediate medical attention. ⚠️ This is general advice only.",
        
        'vaccine|vaccination|immunization': "💉 I can help with vaccination information! Could you specify the age group? (newborn, 6 weeks, 9 months, etc.) For complete schedules, consult your healthcare provider. Vaccines are crucial for preventing serious diseases. 🏥",
        
        'cold|cough|runny nose|sneezing': "🤧 For cold symptoms: Rest, drink warm fluids, use humidifier. Most colds resolve in 7-10 days. See doctor if symptoms worsen, fever develops, or persist >2 weeks. Stay home to avoid spreading illness. ⚠️ General guidance only.",
        
        'stomach|nausea|vomit|diarrhea': "🤢 For stomach issues: Stay hydrated with small sips of water/electrolyte solution. Try bland foods (BRAT diet). Seek medical care if severe dehydration, blood in stool/vomit, or high fever occurs. ⚠️ Consult healthcare provider for persistent symptoms.",
        
        'pain|hurt|ache': "😣 For pain management: Rest affected area, apply ice/heat as appropriate. Over-the-counter pain relievers may help (follow package directions). Seek medical care if pain is severe, sudden, or after injury. ⚠️ This is general information only.",
        
        'hello|hi|hey|start': "👋 Hello! I'm your AI healthcare assistant powered by Google Gemini. I can help with:\n• Vaccination schedules 💉\n• Disease information 🩺\n• General health guidance 💊\n• Available in multiple languages 🌍\n\nWhat health question can I help you with today?",
        
        'help|what can you do': "🩺 I can assist you with:\n\n💉 Vaccination Schedules\n🤒 Symptom Information\n💊 General Health Guidance\n🌍 Multi-language Support\n🚨 Emergency Guidance\n\n⚠️ I provide general information only. Always consult healthcare professionals for medical advice. How can I help you today?"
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

def detect_intent_with_ai(text, session_id, language_code=GOOGLE_LANGUAGE_CODE):
    """Enhanced intent detection with Govt APIs + Dialogflow + Gemini fallback.
       - Case-insensitive city matching (aliases -> canonical lowercase names)
       - Extracts 6-digit pincode and simple dd-mm-yyyy or dd/mm/YYYY dates for CoWIN
       - Keeps Dialogflow first (if configured), then Gemini fallback"""
    import re
    try:
        if not text:
            return generate_fallback_response(text)

        text_lower = text.lower()
        logger.info(f"detect_intent_with_ai input: {text_lower}")

        # ---------- CoWIN / Vaccination center intent ----------
        cowin_keywords = [
            "cowin", "co-win", "vaccination center", "vaccination centre",
            "vaccine center", "vaccine centre", "vaccine slots", "vaccine",
            "slots", "appointment", "vaccination", "vaccine near me", "vaccine near"
        ]
        if any(k in text_lower for k in cowin_keywords):
            logger.info("Matched CoWIN/vaccination intent")
            # extract 6-digit pincode if present
            pincode_match = re.search(r'\b(\d{6})\b', text)
            pincode = pincode_match.group(1) if pincode_match else os.environ.get('DEFAULT_PINCODE', '110001')

            # extract a date like dd-mm-yyyy or dd/mm/yyyy or dd-mm-yy
            date_match = re.search(r'(\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b)', text)
            if date_match:
                raw_date = date_match.group(1)
                parts = re.split(r'[/-]', raw_date)
                day = parts[0].zfill(2)
                month = parts[1].zfill(2)
                year = parts[2]
                if len(year) == 2:
                    year = "20" + year
                date = f"{day}-{month}-{year}"
            else:
                date = datetime.now().strftime("%d-%m-%Y")

            return {
                "intent": "govt_cowin_lookup",
                "response_text": get_vaccination_centers(pincode=pincode, date=date),
                "confidence": 0.9,
                "source": "cowin_api"
            }

        # ---------- Hospital lookup intent ----------
        # Match "nearby hospital", "nearest hospital", "hospitals near me", "hospital in <city>"
        hospital_trigger = (
            (re.search(r'hospitals?', text_lower) and ("near" in text_lower or "nearby" in text_lower or "nearest" in text_lower))
            or re.search(r'\bhospitals?\s+(near|in|around)\b', text_lower)
            or re.search(r'\bnear me\b', text_lower)
            or re.search(r'\bhospital\s+in\s+[a-zA-Z]', text_lower)
        )

        if hospital_trigger:
            logger.info("Matched hospital lookup trigger")
            # map many aliases -> canonical lowercase keys that match your hospitals dict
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
            # try alias matching (longest first to avoid partial matches)
            for alias in sorted(city_aliases.keys(), key=lambda x: -len(x)):
                if alias in text_lower:
                    city_found = city_aliases[alias]
                    logger.info(f"Matched alias '{alias}' -> '{city_found}'")
                    break

            # fallback: "in <city>" pattern
            if not city_found:
                m = re.search(r'\bin\s+([a-zA-Z ]{2,30})\b', text_lower)
                if m:
                    guess = m.group(1).strip()
                    guess_norm = guess.lower()
                    logger.info(f"Found candidate city via 'in' pattern: '{guess_norm}'")
                    if guess_norm in city_aliases:
                        city_found = city_aliases[guess_norm]
                    else:
                        # normalize guess to lowercase for your hospitals dict keys
                        city_found = guess_norm

            if not city_found:
                city_found = os.environ.get('DEFAULT_CITY', 'delhi')
                logger.info(f"No city found in text; defaulting to {city_found}")

            # Ensure we pass the same key format your hospitals dict expects (lowercase)
            city_key = city_found.strip().lower()
            return {
                "intent": "govt_hospital_lookup",
                "response_text": get_nearby_hospitals_mock(city=city_key),
                "confidence": 0.85,
                "source": "hfr_api_mock"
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

        # ---------- Gemini AI fallback ----------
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
        # Emergency detection + ambulance trigger
        # -------------------------
        EMERGENCY_KEYWORDS = [
            'seizure', 'not breathing', 'difficulty breathing', "can't breathe", 'cannot breathe',
            'chest pain', 'chest pains', 'unconscious', 'fainting', 'bleeding', 'heavy bleeding',
            'stroke', 'loss of consciousness', 'severe pain', 'collapse', 'dying',
            'emergency', 'urgent', 'help'
        ]

        bot_resp_text = (bot_response or "").lower()
        user_text_for_check = (english_message or "").lower()

        is_emergency_intent = (intent == "emergency")
        is_emergency_text = any(k in bot_resp_text for k in EMERGENCY_KEYWORDS)
        is_emergency_user = any(k in user_text_for_check for k in EMERGENCY_KEYWORDS)

        if is_emergency_intent or is_emergency_text or is_emergency_user:
            logger.warning(
                f"🚨 EMERGENCY detected (intent={intent}). "
                f"is_emergency_intent={is_emergency_intent}, "
                f"is_emergency_text={is_emergency_text}, "
                f"is_emergency_user={is_emergency_user}"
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
