import re

with open('app/services/question_bank_service.py', 'rb') as f:
    data = f.read()

for m in re.finditer(rb'"""', data):
    pos = m.start()
    context = data[max(0,pos-20):pos+40]
    print(f'Pos {m.start()}: {context!r}')
