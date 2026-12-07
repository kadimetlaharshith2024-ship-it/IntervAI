import psycopg2
conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/intervai')
cur = conn.cursor()
cur.execute('SELECT version_num FROM alembic_version')
print('Current alembic version:', cur.fetchone())
cur.execute("""
    SELECT column_name FROM information_schema.columns 
    WHERE table_name = 'question_bank_questions' 
    AND column_name IN ('usage_count', 'last_used_at', 'usage_by_session', 'quality_score', 'coverage_skill', 'coverage_topic', 'coverage_difficulty')
    ORDER BY column_name;
""")
cols = cur.fetchall()
print('New columns in question_bank_questions:')
for c in cols:
    print(f'  {c[0]}')

cur.execute("""
    SELECT table_name FROM information_schema.tables 
    WHERE table_name IN ('question_usage_history', 'skill_coverage_history', 'skill_coverage')
""")
tables = cur.fetchall()
print('Tables:')
for t in tables:
    print(f'  {t[0]}')
conn.close()