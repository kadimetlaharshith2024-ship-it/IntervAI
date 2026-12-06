with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

import re
positions = [m.start() for m in re.finditer(r'"""', content)]
print(f'Total triple quotes: {len(positions)}')
print(f'Positions: {positions}')

if len(positions) % 2 == 1:
    print('UNBALANCED! Last triple quote at position:', positions[-1])
    print('Context:', repr(content[max(0,positions[-1]-50):positions[-1]+50]))