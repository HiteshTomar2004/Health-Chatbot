from flask import Flask, request, jsonify
import sqlite3
import os
from datetime import datetime
from twilio.twiml.messaging_response import MessagingResponse
from twilio.rest import Client
from google.cloud import dialogflow
from googletrans import Translator
import json
import logging
import google.generativeai as genai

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
# This allows Dialogflow client libraries to authenticate on Railway (or other platforms)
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
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-pro')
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

def generate_fallback_response(text):
    """Smart fallback response when AI fails"""
    text_lower = text.lower()
    
    # Emergency detection
    emergency_keywords = ['emergency', 'urgent', 'help', 'pain', 'bleeding', 'unconscious', 'breathe', 'chest pain', 'severe']
    if any(keyword in text_lower for keyword in emergency_keywords):
        return {
            'intent': 'emergency',
            'response_text': "🚨 If this is a medical emergency, please call emergency services immediately (911/102/108) or go to the nearest hospital emergency room. For non-emergencies, I'm here to help with health information.",
            'confidence': 0.8,
            'source': 'emergency_fallback'
        }
    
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
    """Enhanced intent detection with AI fallback"""
    try:
        # Try Dialogflow first if configured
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
                
                # If high confidence and not fallback, use Dialogflow
                if confidence > 0.6 and 'fallback' not in intent_name.lower():
                    return {
                        'intent': intent_name,
                        'response_text': response.query_result.fulfillment_text,
                        'confidence': confidence,
                        'source': 'dialogflow'
                    }
            except Exception as e:
                logger.warning(f"Dialogflow error, using AI: {e}")
        
        # Use Gemini AI for intelligent responses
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
    """Test Gemini AI response generation"""
    test_query = request.args.get('query', 'What are symptoms of fever?')
    
    try:
        result = generate_gemini_response(test_query, 'test_session')
        
        return jsonify({
            'query': test_query,
            'ai_response': result,
            'gemini_status': 'working',
            'timestamp': datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({
            'query': test_query,
            'error': str(e),
            'gemini_status': 'error',
            'timestamp': datetime.now().isoformat()
        }), 500

@app.route('/webhook', methods=['POST'])
def webhook():
    """Main webhook with Gemini AI integration"""
    try:
        from_number = request.form.get('From', '').replace('whatsapp:', '')
        message_body = request.form.get('Body', '')
        
        logger.info(f"📱 Message from {from_number}: {message_body}")
        
        if not message_body:
            return str(MessagingResponse())
        
        # Detect language
        detected_lang = detect_language(message_body)
        
        # Translate to English for processing if needed
        english_message = translate_text(message_body, 'en', detected_lang) if detected_lang != 'en' else message_body
        
        # Get AI-enhanced response
        session_id = from_number.replace('+', '')
        result = detect_intent_with_ai(english_message, session_id)
        
        bot_response = result['response_text']
        intent = result['intent']
        confidence = result.get('confidence', 0.0)
        ai_source = result.get('source', 'gemini')
        
        # Translate response back to user's language if needed
        if detected_lang != 'en':
            bot_response = translate_text(bot_response, detected_lang, 'en')
        
        # Log conversation with AI details
        log_conversation(
            phone_number=from_number,
            user_message=message_body,
            bot_response=bot_response,
            intent=intent,
            confidence=confidence,
            ai_provider=ai_source,
            language=detected_lang
        )
        
        # Send response via Twilio
        response = MessagingResponse()
        response.message(bot_response)
        
        logger.info(f"🤖 Sent AI response via {ai_source}")
        return str(response)
        
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        response = MessagingResponse()
        response.message("🤖 I encountered a technical issue. Please try again, and if problems persist, consult with a healthcare professional. 🏥")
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
