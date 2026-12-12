"""Explicit first-admin bootstrap. Password comes from a prompt or process env, never argv."""
import argparse
import getpass
import hashlib
import os
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.db import engine
from app.models import User
from app.schemas import Register
from app.security import hash_password


def create_first_admin(username, password):
    validated = Register(username=username, password=password)
    lock_name = 'citylive-admin-' + hashlib.sha256(engine.url.database.encode()).hexdigest()[:32]
    with engine.connect() as connection:
        if connection.scalar(text('SELECT GET_LOCK(:name, 5)'), {'name': lock_name}) != 1:
            raise RuntimeError('Administrator initialization is already running')
        connection.commit()
        try:
            with Session(bind=connection) as db:
                if db.scalar(select(User).where(User.role == 'admin')):
                    raise RuntimeError('An administrator already exists; this command never resets credentials')
                if db.scalar(select(User).where(User.username == validated.username)):
                    raise RuntimeError('Username already belongs to an existing user')
                user = User(username=validated.username, password_hash=hash_password(validated.password), role='admin')
                db.add(user)
                db.commit()
                return user.id
        finally:
            connection.execute(text('SELECT RELEASE_LOCK(:name)'), {'name': lock_name})
            connection.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--username', required=True)
    args = parser.parse_args()
    password = os.environ.get('BOOTSTRAP_ADMIN_PASSWORD')
    if password is None:
        password = getpass.getpass('Administrator password (at least 10 characters): ')
        if password != getpass.getpass('Confirm password: '):
            raise SystemExit('Passwords do not match')
    try:
        user_id = create_first_admin(args.username, password)
    except Exception as exc:
        # Validation exceptions may contain input/password: never print the raw exception.
        raise SystemExit('Administrator initialization refused (' + type(exc).__name__ + '); check username, password length, existing admin and migrated database.')
    print(f'First administrator created, user ID {user_id}. No credentials were printed.')


if __name__ == '__main__':
    main()
