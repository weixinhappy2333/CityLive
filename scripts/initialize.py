from alembic import command
from alembic.config import Config
from scripts.seed import seed

if __name__ == '__main__':
    command.upgrade(Config('alembic.ini'), 'head')
    seed()
