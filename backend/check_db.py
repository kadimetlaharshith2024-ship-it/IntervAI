import psycopg2
conn = psycopg2.connect('postgresql://postgres:postgres@localhost:5432/intervai')
cur = conn.cursor()
cur.execute('SELECT version_num FROM alembic_version')
version = cur.fetchone()
print(f'Current alembic version: {version}')
cur.execute('SELECT column_name FROM information_schema.columns WHERE table_name = \'question_bank_questions\' ORDER BY column_name')
cols = cur.fetchall()
print('All columns in question_bank_questions:')
for c in cols:
    print(f'  {c[0]}')
conn.close()