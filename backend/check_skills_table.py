from app.core.database import SessionLocal
from sqlalchemy import text

db = SessionLocal()
try:
    # Check if skills table exists and its structure
    result = db.execute(text("""
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = 'skills'
        ORDER BY ordinal_position
    """)).fetchall()
    print('Skills table columns:')
    for row in result:
        print(f'  {row}')
    
    # Check data in skills table
    result = db.execute(text('SELECT * FROM skills')).fetchall()
    print(f'\nSkills table data ({len(result)} rows):')
    for row in result:
        print(f'  {row}')
        
    # Check skill_aliases table
    result = db.execute(text("""
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = 'skill_aliases'
        ORDER BY ordinal_position
    """)).fetchall()
    print('\nSkill_aliases table columns:')
    for row in result:
        print(f'  {row}')
    
    result = db.execute(text('SELECT * FROM skill_aliases')).fetchall()
    print(f'\nSkill_aliases table data ({len(result)} rows):')
    for row in result:
        print(f'  {row}')
        
finally:
    db.close()