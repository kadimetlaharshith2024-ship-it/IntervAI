with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

import re
for m in re.finditer(r'"""', content):
    pos = m.start()
    context = content[max(0,pos-30):pos+30]
    print(f'Pos {pos}: {repr(context[:60])}')

print(f'Total triple quotes: {content.count(chr(34)*3)}')