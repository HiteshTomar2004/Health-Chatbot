from datetime import datetime

from flask import Blueprint, jsonify


def create_public_blueprint(gemini_api_key):
    public_bp = Blueprint("public", __name__)

    @public_bp.route("/")
    def home():
        gemini_status = "configured" if gemini_api_key else "not_configured"

        return jsonify({
            "status": "AI-Enhanced Healthcare WhatsApp Bot",
            "ai_provider": "Google Gemini",
            "gemini_status": gemini_status,
            "features": [
                "AI responses",
                "Conversation context memory",
                "Multi-language support",
                "Healthcare guidance",
                "Emergency red-flag guidance",
            ],
            "endpoints": {
                "webhook": "/webhook",
                "health": "/health",
            },
        })

    @public_bp.route("/health")
    def health_check():
        return jsonify({
            "status": "healthy",
            "ai_provider": "gemini",
            "gemini_configured": bool(gemini_api_key),
            "timestamp": datetime.now().isoformat(),
        })

    return public_bp
