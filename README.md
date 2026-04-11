# 🏥 AI Healthcare Chatbot

An intelligent healthcare chatbot built using **Python and NLP** that analyzes user symptoms and provides basic medical guidance.  
It also integrates **API-based responses** and includes an **emergency alert system** for critical situations.

---

## 🚀 Features

- 🧠 Symptom-based disease prediction  
- ⚡ Fast and lightweight (CLI-based)  
- 🔗 API integration for enhanced responses  
- 🚨 Emergency detection & automated alert system  
- 📊 Rule-based / ML-based logic  

---

## 🛠️ Tech Stack

- **Language:** Python  
- **Libraries:** NumPy, Pandas  
- **Concepts:** NLP, Machine Learning  
- **API Handling:** External APIs  
- **Interface:** Command Line (CLI)  

---

## 🧩 How It Works

1. User inputs symptoms  
2. NLP processes the input  
3. Symptoms are matched with dataset / model  
4. API fetches additional data (if required)  
5. Chatbot returns:
   - Possible condition  
   - Basic advice  

6. 🚨 If critical symptoms are detected:
   - Emergency alert is triggered  
   - Automated response/call is initiated  

---

## 🚨 Emergency System

The chatbot detects high-risk symptoms such as:

- Chest pain  
- Shortness of breath  
- Severe bleeding  

When detected:

```bash
EMERGENCY DETECTED
Triggering alert..
```
---
# 📂 Project Structure
.
├── dataset/
├── model/
├── chatbot.py
├── api_handler.py
├── utils.py
└── README.md

---
# Run Locally
git clone https://github.com/your-username/healthcare-chatbot.git
cd healthcare-chatbot
pip install -r requirements.txt
python chatbot.py

---
User: I have fever and headache  
Bot: Possible condition: Viral Infection  
Advice: Stay hydrated and take rest  

---
Disclaimer
his project is for educational purposes only and is not a substitute for professional medical advice.
