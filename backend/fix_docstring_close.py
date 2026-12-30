with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

# The issue: select_questions_for_candidate docstring starts at line 257 but the closing """
# at line 263 might be misparsed. Let's add an explicit closing before the method body.
# Find the line with "# Normalize candidate skills (preserving resume order)"
for i, line in enumerate(lines):
    if 'Normalize candidate skills (preserving resume order)' in line:
        print(f'Found at line {i+1}: {repr(lines[i])}')
        # Insert closing """ before this line
        lines.insert(i, '        """\n')
        break

with open('app/services/question_bank_service.py', 'w', encoding='utf-8', newline='\n') as f:
    f.writelines(lines)

print('Fixed')