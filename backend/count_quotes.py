with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

import re
positions = [m.start() for m in re.finditer(r'"""', content)]
print(f'Total triple quotes: {len(positions)}')
for i, pos in enumerate(positions):
    line_num = content[:pos].count('\n') + 1
    print(f'  {i+1}. Pos {pos}, Line {line_num}')