with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Replace the problematic docstring with a simple comment
new_content = content.replace(
    '        """Soft delete a question."""',
    '        # Soft delete a question'
)

with open('app/services/question_bank_service.py', 'w', encoding='utf-8', newline='\n') as f:
    f.write(new_content)

print('Fixed')