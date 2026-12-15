import subprocess
import os
import sys

env = os.environ.copy()
env['DATABASE_URL'] = 'postgresql+psycopg2://postgres:postgres@localhost:5432/intervai_alembic_test'

result = subprocess.run(
    [sys.executable, '-c', 'import os; print(os.environ.get("DATABASE_URL"))'],
    capture_output=True,
    text=True,
    env=env
)
print('stdout:', result.stdout)
print('stderr:', result.stderr)
