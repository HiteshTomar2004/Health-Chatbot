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

# Initialize Flask app
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'your-secret-key-here')

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Twilio Configuration
TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID')
TWILIO_AUTH_TOKEN = os.environ.get('TWILIO_AUTH_TOKEN')
TWILIO_PHONE_NUMBER = os.environ.get('TWILIO_PHONE_NUMBER')

# Dialogflow Configuration
GOOGLE_PROJECT_ID = os.environ.get('GOOGLE_PROJECT_ID')
GOOGLE_LANGUAGE_CODE = 'en-US'

# Initialize clients
twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN) if TWILIO_ACCOUNT_SID else None
translator = Translator()

# Database initialization
def init_db():
    """Initialize SQLite database"""
    conn = sqlite3.connect('healthcare_bot.db')
    cursor = conn.cursor()
    
    # Create tables
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone_number TEXT NOT NULL,
            user_message TEXT NOT NULL,
            bot_response TEXT NOT NULL,
            intent TEXT,
            language TEXT DEFAULT 'en',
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
    
    # Insert sample vaccination data
    sample_vaccines = [
        ("Birth", "BCG", "Protection against tuberculosis", "At birth"),
        ("Birth", "Hepatitis B", "Protection against Hepatitis B", "At birth"),
        ("6 weeks", "DPT", "Diphtheria, Pertussis, Tetanus", "6, 10, 14 weeks"),
        ("6 weeks", "Polio (OPV)", "Oral Polio Vaccine", "6, 10, 14 weeks"),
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

# Initialize database on startup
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

def detect_intent_dialogflow(text, session_id, language_code=GOOGLE_LANGUAGE_CODE):
    """Detect intent using Dialogflow"""
    try:
        if not GOOGLE_PROJECT_ID:
            return fallback_intent_detection(text)
        
        session_client = dialogflow.SessionsClient()
        session = session_client.session_path(GOOGLE_PROJECT_ID, session_id)
        
        text_input = dialogflow.TextInput(text=text, language_code=language_code)
        query_input = dialogflow.QueryInput(text=text_input)
        
        response = session_client.detect_intent(
            request={"session": session, "query_input": query_input}
        )
        
        return {
            'intent': response.query_result.intent.display_name,
            'response_text': response.query_result.fulfillment_text,
            'confidence': response.query_result.intent_detection_confidence
        }
    except Exception as e:
        logger.error(f"Dialogflow error: {e}")
        return fallback_intent_detection(text)

def fallback_intent_detection(text):
    """Fallback intent detection when Dialogflow is not available"""
    text_lower = text.lower()
    
    # Define keyword-based intents
    intent_keywords = {
        'vaccination.schedule': ['vaccine', 'vaccination', 'immunization', 'shot', 'schedule'],
        'disease.info': ['disease', 'symptoms', 'fever', 'cough', 'cold', 'flu'],
        'health.general': ['health', 'doctor', 'medicine', 'treatment'],
        'greeting': ['hi', 'hello', 'hey', 'start', 'good morning', 'good evening'],
        'help': ['help', 'assist', 'support', 'what can you do']
    }
    
    for intent, keywords in intent_keywords.items():
        if any(keyword in text_lower for keyword in keywords):
            return {
                'intent': intent,
                'response_text': generate_response(intent, text),
                'confidence': 0.8
            }
    
    return {
        'intent': 'default.fallback',
        'response_text': "I'm sorry, I didn't understand that. Can you please rephrase your question about health, vaccines, or diseases?",
        'confidence': 0.5
    }

def generate_response(intent, user_message):
    """Generate response based on detected intent"""
    if intent == 'vaccination.schedule':
        return get_vaccination_info(user_message)
    elif intent == 'disease.info':
        return get_disease_info(user_message)
    elif intent == 'greeting':
        return "Hello! I'm your healthcare assistant. I can help you with vaccination schedules, disease information, and general health queries. How can I assist you today?"
    elif intent == 'help':
        return "I can help you with:\n• Vaccination schedules for different age groups\n• Disease information and symptoms\n• General health guidance\n• Available in multiple languages\n\nJust ask me your question!"
    else:
        return "I'm here to help with health-related questions. You can ask about vaccines, diseases, or general health information."

def get_vaccination_info(query):
    """Retrieve vaccination schedule from database"""
    conn = sqlite3.connect('healthcare_bot.db')
    cursor = conn.cursor()
    
    # Extract age or vaccine name from query
    query_lower = query.lower()
    
    if any(word in query_lower for word in ['birth', 'newborn', 'baby']):
        cursor.execute("SELECT * FROM vaccination_schedule WHERE age_group LIKE '%birth%'")
    elif any(word in query_lower for word in ['6 week', 'six week', '6week']):
        cursor.execute("SELECT * FROM vaccination_schedule WHERE age_group LIKE '%6 week%'")
    elif any(word in query_lower for word in ['9 month', 'nine month']):
        cursor.execute("SELECT * FROM vaccination_schedule WHERE age_group LIKE '%9 month%'")
    elif any(word in query_lower for word in ['12 month', 'one year', '1 year']):
        cursor.execute("SELECT * FROM vaccination_schedule WHERE age_group LIKE '%12 month%'")
    else:
        cursor.execute("SELECT * FROM vaccination_schedule LIMIT 5")
    
    results = cursor.fetchall()
    conn.close()
    
    if results:
        response = "📋 *Vaccination Schedule:*\n\n"
        for row in results:
            age_group, vaccine_name, description, schedule = row[1], row[2], row[3], row[4]
            response += f"🔸 *{vaccine_name}*\n"
            response += f"   Age: {age_group}\n"
            response += f"   Schedule: {schedule}\n"
            response += f"   Info: {description}\n\n"
        
        response += "⚠️ Please consult with your healthcare provider for personalized advice."
        return response
    else:
        return "I couldn't find specific vaccination information for your query. Please contact your healthcare provider for detailed vaccination schedules."

def get_disease_info(query):
    """Provide basic disease information"""
    query_lower = query.lower()
    
    disease_info = {
        'fever': {
            'symptoms': 'High body temperature, chills, sweating, headache, muscle aches',
            'advice': 'Rest, stay hydrated, take fever-reducing medication if needed. Consult doctor if fever persists or is very high.'
        },
        'cold': {
            'symptoms': 'Runny nose, sneezing, cough, sore throat, mild headache',
            'advice': 'Rest, drink fluids, use saline nasal drops. Usually resolves in 7-10 days.'
        },
        'flu': {
            'symptoms': 'Fever, body aches, fatigue, cough, sore throat, runny nose',
            'advice': 'Rest, stay hydrated, antiviral medication may help if taken early. Get annual flu vaccine.'
        },
        'cough': {
            'symptoms': 'Persistent coughing, may be dry or with phlegm',
            'advice': 'Stay hydrated, use honey for soothing, avoid irritants. See doctor if persistent or severe.'
        }
    }
    
    for disease, info in disease_info.items():
        if disease in query_lower:
            response = f"🏥 *{disease.title()} Information:*\n\n"
            response += f"💊 *Symptoms:* {info['symptoms']}\n\n"
            response += f"🔬 *General Advice:* {info['advice']}\n\n"
            response += "⚠️ *Important:* This is general information only. Please consult a healthcare professional for proper diagnosis and treatment."
            return response
    
    return "🏥 For specific disease information, please mention the disease name (fever, cold, flu, cough, etc.) or consult with a healthcare professional for accurate diagnosis and treatment."

def log_conversation(phone_number, user_message, bot_response, intent, language='en'):
    """Log conversation to database"""
    try:
        conn = sqlite3.connect('healthcare_bot.db')
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO conversations 
            (phone_number, user_message, bot_response, intent, language) 
            VALUES (?, ?, ?, ?, ?)
        ''', (phone_number, user_message, bot_response, intent, language))
        
        conn.commit()
        conn.close()
        logger.info(f"Logged conversation for {phone_number}")
    except Exception as e:
        logger.error(f"Database logging error: {e}")

@app.route('/')
def home():
    """Health check endpoint"""
    return jsonify({
        'status': 'Healthcare WhatsApp Bot is running!',
        'endpoints': {
            'webhook': '/webhook',
            'health': '/health',
            'stats': '/stats'
        }
    })

@app.route('/health')
def health_check():
    """Health check for deployment"""
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

@app.route('/webhook', methods=['POST'])
def webhook():
    """Main webhook for handling WhatsApp messages"""
    try:
        # Get message data
        from_number = request.form.get('From', '').replace('whatsapp:', '')
        message_body = request.form.get('Body', '')
        
        logger.info(f"Received message from {from_number}: {message_body}")
        
        if not message_body:
            return str(MessagingResponse())
        
        # Detect language
        detected_lang = detect_language(message_body)
        
        # Translate to English if needed for processing
        english_message = translate_text(message_body, 'en', detected_lang) if detected_lang != 'en' else message_body
        
        # Process with Dialogflow or fallback
        session_id = from_number.replace('+', '')  # Use phone number as session ID
        intent_result = detect_intent_dialogflow(english_message, session_id)
        
        # Get response
        bot_response = intent_result['response_text']
        intent = intent_result['intent']
        
        # Translate response back to user's language if needed
        if detected_lang != 'en':
            bot_response = translate_text(bot_response, detected_lang, 'en')
        
        # Log conversation
        log_conversation(from_number, message_body, bot_response, intent, detected_lang)
        
        # Create Twilio response
        response = MessagingResponse()
        response.message(bot_response)
        
        return str(response)
        
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        response = MessagingResponse()
        response.message("Sorry, I encountered an error. Please try again later.")
        return str(response)

@app.route('/stats')
def get_stats():
    """Get basic statistics about bot usage"""
    try:
        conn = sqlite3.connect('healthcare_bot.db')
        cursor = conn.cursor()
        
        # Get total conversations
        cursor.execute("SELECT COUNT(*) FROM conversations")
        total_conversations = cursor.fetchone()[0]
        
        # Get unique users
        cursor.execute("SELECT COUNT(DISTINCT phone_number) FROM conversations")
        unique_users = cursor.fetchone()[0]
        
        # Get top intents
        cursor.execute("""
            SELECT intent, COUNT(*) as count 
            FROM conversations 
            WHERE intent IS NOT NULL 
            GROUP BY intent 
            ORDER BY count DESC 
            LIMIT 5
        """)
        top_intents = cursor.fetchall()
        
        # Get language distribution
        cursor.execute("""
            SELECT language, COUNT(*) as count 
            FROM conversations 
            GROUP BY language 
            ORDER BY count DESC
        """)
        languages = cursor.fetchall()
        
        conn.close()
        
        return jsonify({
            'total_conversations': total_conversations,
            'unique_users': unique_users,
            'top_intents': [{'intent': row[0], 'count': row[1]} for row in top_intents],
            'languages': [{'language': row[0], 'count': row[1]} for row in languages]
        })
        
    except Exception as e:
        logger.error(f"Stats error: {e}")
        return jsonify({'error': 'Unable to fetch statistics'}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)