with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Find the position of the unclosed docstring
import re
positions = [m.start() for m in re.finditer(r'"""', content)]
print(f'Total triple quotes: {len(positions)}')

# The issue is at position 10902 - need to add closing """ after the docstring
# Find the context around position 10902
idx = 10902
context = content[max(0,10902-100):10902+200]
print('Context around issue:')
print(repr(context))

# Find the line number
lines = content[:10902].split('\n')
print(f'Line number: {len(lines)}')
print('Line content:', repr(lines[-1]))