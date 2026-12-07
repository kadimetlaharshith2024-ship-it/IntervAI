import psycopg2
conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/intervai')
cur = conn.cursor()
cur.execute("SELECT version_num FROM alembic_version")
print('Current alembic version:', cur.fetchone())
cur.execute("""
    SELECT table_name FROM information_schema.tables 
    WHERE table_name IN ('skill_coverage', 'skill_coverage_history', 'question_usage_history')
""")
tables = cur.fetchall()
print('Tables:')
for t in tables:
    print(f'  {t[0]}')
conn.close()