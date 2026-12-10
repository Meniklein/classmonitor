"""Создать первого владельца. Пароль — только из окружения или интерактивного ввода."""

from __future__ import annotations

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from argon2 import PasswordHasher  # noqa: E402

from app.db import get_session_factory  # noqa: E402
from app.models import User, UserRole  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Создать первого владельца ClassMonitor.")
    parser.add_argument("--email", default=os.environ.get("RADAR_OWNER_EMAIL"), required=False)
    parser.add_argument("--name", default=os.environ.get("RADAR_OWNER_NAME", "Владелец"))
    args = parser.parse_args()
    if not args.email:
        print("Укажите email: --email или RADAR_OWNER_EMAIL.")
        return 2
    password = os.environ.get("RADAR_OWNER_PASSWORD") or getpass.getpass("Пароль владельца: ")
    if not password:
        print("Пароль не задан.")
        return 2
    session = get_session_factory()()
    try:
        existing = session.query(User).filter_by(email=args.email).one_or_none()
        if existing is not None:
            print(f"Пользователь {args.email} уже существует.")
            return 1
        user = User(
            username="owner",

            email=args.email,
            full_name=args.name,
            password_hash=PasswordHasher().hash(password),
            role=UserRole.OWNER,
        )
        session.add(user)
        session.commit()
        print(f"Владелец {args.email} создан (логин: owner).")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())