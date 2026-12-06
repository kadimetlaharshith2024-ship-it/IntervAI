with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if 'Soft delete a question' in line:
        print(f'Line {i+1}: {repr(line)}')
        if not line.rstrip().endswith('"""'):
            print('  MISSING CLOSING QUOTES!')
        break