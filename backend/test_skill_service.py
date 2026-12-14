from app.services.question_bank_service import question_bank_service

# Test normalize_skill
print('Testing normalize_skill:')
test_skills = ["JavaScript", "JAVASCRIPT", "javascript", "JAvaScript", "js", "react.js", "reactjs", "react js", "Python", "python3"]
for skill in test_skills:
    result = question_bank_service.normalize_skill(skill)
    print(f'  {skill} -> {result}')

# Test resolve_skill
print('\nTesting resolve_skill:')
test_resolve = ["JavaScript", "javascript", "js", "React", "react.js", "Python", "UnknownSkill"]
for skill in test_resolve:
    result = question_bank_service.resolve_skill(skill)
    print(f'  {skill} -> {result}')