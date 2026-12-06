with open('app/services/question_bank_service.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Replace all problematic docstrings with comments
replacements = {
    '        """Manages the centralized Technical Skills Question Bank."""': '        # Manages the centralized Technical Skills Question Bank',
    '        """Load skill aliases from YAML data file."""': '        # Load skill aliases from YAML data file',
    '        """Normalize a skill name to its canonical form."""': '        # Normalize a skill name to its canonical form',
    '        """Create a new question bank entry."""': '        # Create a new question bank entry',
    '        """Import questions from a JSON file."""': '        # Import questions from a JSON file',
    '        """Generate completeness report for the question bank."""': '        # Generate completeness report for the question bank',
    '        """Deterministically select 3 questions for the Skills phase."""': '        # Deterministically select 3 questions for the Skills phase',
    '        """Select questions for the Skills phase with per-slot status reporting."""': '        # Select questions for the Skills phase with per-slot status reporting',
    '        """Fill a single slot with the best available question."""': '        # Fill a single slot with the best available question',
    '        """Get a single question by ID."""': '        # Get a single question by ID',
    '        """List questions with filters."""': '        # List questions with filters',
    '        """Update a question bank entry."""': '        # Update a question bank entry',
    '        """Soft delete a question."""': '# Soft delete a question',
]

new_content = content
for old, new in replacements.items():
    new_content = new_content.replace(old, new)

with open('app/services/question_bank_service.py', 'w', encoding='utf-8', newline='\n') as f:
    f.write(new_content)

print('Fixed all docstrings')