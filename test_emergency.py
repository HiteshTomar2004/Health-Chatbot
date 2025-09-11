from app import is_emergency_message   # we will define this helper in main.py

tests = [
    "hello",
    "hi there",
    "need help urgently",
    "severe chest pain",
    "fainting",
    "random message about school",
    "he is not breathing",
    "mild headache"
]

for msg in tests:
    print(f"{msg!r} -> {is_emergency_message(msg)}")